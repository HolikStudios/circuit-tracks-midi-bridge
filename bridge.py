#!/usr/bin/env python3
# Copyright (c) 2026 HolikStudios.com - Dorothy Simons. All rights reserved.
# Course material: "AI-augmented music creation"
# https://all4music.taplic.com/tutorials/ai/
# Personal / educational use only - no commercial or competing use.
# Contact: dorothy@holikstudios.com  |  See LICENSE.md
"""Circuit Tracks MIDI bridge - course material.

Published for the tutorial series "AI-augmented music creation"
https://all4music.taplic.com/tutorials/ai/

HTTP -> MIDI bridge for the Novation Circuit Tracks. The code is meant to be read
alongside the article: every endpoint maps to one step of the workflow described
there (load a song, tweak a sound, listen back, keep the result).

Requirements: python -m pip install mido python-rtmidi
Run: python bridge.py    (HTTP on 127.0.0.1:54323)
"""


import json, os, sys, threading, time, heapq
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import mido

PORT_HTTP = int(os.environ.get("MIDI_BRIDGE_PORT", "54323"))
DEFAULT_DEVICE = os.environ.get("MIDI_BRIDGE_DEVICE", "Circuit Tracks")
PREFER = os.environ.get("MIDI_BRIDGE_PREFER", "").strip()

_lock = threading.Lock()
_ports = {}          # device -> {"out": Port, "in": Port}
_state = {
    "ok": True, "device": DEFAULT_DEVICE, "available": [], "playing": False, "bpm": 0,
    "loops_total": 0, "loops_done": 0, "sent": 0, "last_error": None, "started_at": None,
    "version": 2,
}
_stop_flag = threading.Event()
_player = None
_play_lock = threading.Lock()
_capture_buf = []
_capture_until = 0.0
_capture_path = None
_capture_dev = None
_late = []            # diagnostyka: zdarzenia wyslane z opoznieniem
_stalls = []          # diagnostyka: pauzy procesu (resync)

# porty pomocnicze, ktore nie sa glownym portem instrumentu
_SKIP = ("daw ctrl", "midi out", "midi in", "wavetable", "microsoft", "focusrite")


def _names():
    return {"out": mido.get_output_names(), "in": mido.get_input_names()}


def _match(names, dev):
    d = dev.lower()
    cands = [n for n in names if d in n.lower() and not any(s in n.lower() for s in _SKIP)]
    if not cands:  # fallback: bez filtra (np. nazwa portu zawiera "MIDI OUT")
        cands = [n for n in names if d in n.lower()]
    if PREFER:
        pref = [n for n in cands if PREFER.lower() in n.lower()]
        cands = pref or cands
    return cands


def _devices_guess():
    seen = {}
    for kind in ("out", "in"):
        for n in _names()[kind]:
            if any(s in n.lower() for s in _SKIP):
                continue
            base = n
            for suf in (" ", "  "):
                parts = base.rsplit(suf, 1)
                if len(parts) == 2 and parts[1].isdigit():
                    base = parts[0]
            seen.setdefault(base, 0)
            seen[base] += 1
    return sorted(seen)


def _on_in(msg, dev=None):
    now = time.time()
    if now >= _capture_until:
        return
    if _capture_dev and dev and _capture_dev.lower() not in (dev or "").lower():
        return
    if msg.type == "sysex":
        rec = {"t": round(now, 3), "type": "sysex", "len": len(msg.data),
               "hex": bytes(msg.data).hex()}
    else:
        rec = {"t": round(now, 3), "type": msg.type,
               "ch": getattr(msg, "channel", None), "note": getattr(msg, "note", None),
               "vel": getattr(msg, "velocity", None), "control": getattr(msg, "control", None),
               "value": getattr(msg, "value", None), "program": getattr(msg, "program", None)}
    rec["dev"] = dev
    _capture_buf.append(rec)
    if _capture_path and len(_capture_buf) % 200 == 0:
        try:
            with open(_capture_path, "w") as f:
                json.dump(_capture_buf, f)
        except Exception:
            pass


def open_device(dev=None):
    dev = dev or _state["device"]
    if dev in _ports:
        return _ports[dev]
    o = _match(_names()["out"], dev)
    i = _match(_names()["in"], dev)
    if not o:
        raise RuntimeError("brak portu wyjsciowego dla %r, widac: %s" % (dev, _names()["out"]))
    out = mido.open_output(o[0])
    inp = mido.open_input(i[0], callback=lambda m, d=dev: _on_in(m, d)) if i else None
    _ports[dev] = {"out": out, "in": inp, "out_name": o[0], "in_name": i[0] if i else None}
    return _ports[dev]


def close_device(dev):
    p = _ports.pop(dev, None)
    if not p:
        return
    for k in ("out", "in"):
        try:
            if p.get(k):
                p[k].close()
        except Exception:
            pass


def set_device(dev, force=False):
    if not force and dev == _state["device"] and dev in _ports:
        return _ports[dev]
    p = open_device(dev)          # otwieramy najpierw, zeby nie stracic starego przy bledzie
    old = _state["device"]
    _state["device"] = dev
    _state["available"] = _devices_guess()
    if old and old != dev:
        close_device(old)
    return p


def send(msg, dev=None):
    dev = dev or _state["device"]
    p = open_device(dev)
    if isinstance(msg, mido.Message) and msg.type != "sysex":
        pass
    with _lock:
        p["out"].send(msg)
        _state["sent"] += 1


def _capture_summary(buf):
    from collections import Counter
    kinds = Counter(m["type"] for m in buf)
    notes = Counter()
    ccs = Counter()
    sysex = []
    for m in buf:
        if m["type"] == "note_on" and m.get("vel"):
            notes["ch%d:%d" % (m["ch"], m["note"])] += 1
        elif m["type"] == "control_change":
            ccs["ch%d:cc%d" % (m["ch"], m["control"])] += 1
        elif m["type"] == "sysex":
            sysex.append(m)
    return {"kinds": dict(kinds), "notes": dict(notes.most_common(64)),
            "ccs": dict(ccs.most_common(40)), "sysex_count": len(sysex),
            "sysex": sysex[:4] if len(sysex) <= 8 else sysex[:8]}


# ---------------------------------------------------------------- sequencer
def _build_events(spec):
    bpm = float(spec.get("bpm", 120))
    events = spec.get("events", [])
    step_dur = 60.0 / bpm / 4.0  # 16th grid
    swing = float(spec.get("swing", 0)) / 100.0
    queued = []
    for ev in events:
        s = float(ev.get("s", 0))
        ch = int(ev.get("ch", 0))
        if "cc" in ev:
            t0 = s * step_dur
            if swing and int(s) % 2 == 1:
                t0 += step_dur * swing * 0.5
            queued.append((t0, 3, ch, int(ev["cc"]), int(ev.get("val", 0))))
            continue
        note = int(ev["note"])
        vel = int(ev.get("vel", 100))
        ln = float(ev.get("len", 1))
        t0 = s * step_dur
        if swing and int(s) % 2 == 1:
            t0 += step_dur * swing * 0.5
        queued.append((t0, 0, ch, note, vel))
        # note_off 1 ms przed koncem nuty i PRZED note_on w tym samym ticku
        queued.append((max(0.0, t0 + max(ln, 0.05) * step_dur - 0.001), 1, ch, note, 0))
    # klucz sortowania: czas, potem note_off (1) przed note_on (0)
    queued.sort(key=lambda e: (e[0], -e[1], e[2], e[3]))
    # zdarzenia w tym samym ticku rozsuwamy o 1 ms, zeby nie trafialy w jeden pakiet
    spread = []
    prev_t = None
    n_same = 0
    for t, kind, ch, note, vel in queued:
        if prev_t is not None and abs(t - prev_t) < 1e-9:
            n_same += 1
            t = t + 0.001 * n_same
        else:
            n_same = 0
            prev_t = t
        spread.append((t, kind, ch, note, vel))
    spread.sort(key=lambda e: (e[0], -e[1], e[2], e[3]))
    return bpm, spread, step_dur


def _run_sequence(spec, dev=None):
    """Odtwarzanie z twardym harmonogramem: absolutne czasy, bez dryfu na petli.

    Lekcje 2026-11-23 (projekt music MIDI bridge):
    - dlugosc petli liczona z taktów (bars), nie z ostatniego eventu, inaczej granica
      frazy przesuwa sie wzgledem siatki,
    - GC wylaczony na czas grania i podniesiony priorytet watku na Windows,
      bo pojedyncze pauzy Pythona objawialy sie jako "ble ble" po dluzszym graniu,
    - przed startem all-notes-off na uzywanych kanalach (czysci zawieszone nuty).
    """
    import gc
    dev = dev or _state["device"]
    bpm, evs, step_dur = _build_events(spec)
    loops = int(spec.get("loops", 1))
    use_clock = bool(spec.get("clock", False))
    bars = spec.get("bars")
    if spec.get("loop_len"):
        loop_len = float(spec["loop_len"])
    elif bars:
        loop_len = float(bars) * 16.0 * step_dur
    else:
        loop_len = (max([e[0] for e in evs], default=0) + 1) * step_dur
    chans = sorted({e[2] for e in evs})
    _late.clear()
    _stalls.clear()
    _state.update({"playing": True, "bpm": bpm, "loops_total": loops, "loops_done": 0,
                   "started_at": time.time(), "last_error": None, "device": dev})
    gc_was = gc.isenabled()
    try:
        try:  # Windows: wysoki priorytet watku i ziarnisty timer (1 ms)
            import ctypes
            ctypes.windll.kernel32.SetThreadPriority(
                ctypes.windll.kernel32.GetCurrentThread(), 15)  # TIME_CRITICAL
            ctypes.windll.winmm.timeBeginPeriod(1)
            # blokada usypiania systemu na czas grania (MSI to laptop)
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000001 | 0x00000002)
        except Exception:
            pass
        gc.disable()
        for ch in chans:
            try:
                send(mido.Message("control_change", control=123, value=0, channel=ch), dev)
            except Exception:
                pass
        if use_clock:
            send(mido.Message("start"), dev)
        base = time.perf_counter() + 0.12
        for loop_i in range(loops):
            if _stop_flag.is_set():
                break
            offset = loop_i * loop_len
            idx = 0
            n_ev = len(evs)
            next_clk = 0
            clk_per_step = step_dur / 6.0
            while idx < n_ev or (use_clock and next_clk * clk_per_step < loop_len):
                if _stop_flag.is_set():
                    break
                due_ev = evs[idx][0] + offset if idx < n_ev else float("inf")
                due_clk = (next_clk * clk_per_step + offset) if use_clock else float("inf")
                due = min(due_ev, due_clk)
                wait = due - (time.perf_counter() - base)
                if wait > 0.0008:
                    if wait > 0.004:
                        time.sleep(wait - 0.003)
                    continue
                if due_clk <= due_ev:
                    send(mido.Message("clock"), dev)
                    next_clk += 1
                    continue
                if idx < n_ev:
                    late = (time.perf_counter() - base) - due
                    if late > 0.1:
                        # proces byl wywlaszczony (Windows/Defender/inne apki):
                        # przesuwamy punkt odniesienia i POMIJAMY zaleglosc,
                        # zeby nie dogrywac burstu (to slychac jako "rypniecie")
                        base += late
                        _stalls.append({"loop": loop_i, "s": round(evs[idx][0] / step_dur, 2),
                                        "stall_ms": round(late * 1000, 1),
                                        "ch": int(evs[idx][2]), "note": int(evs[idx][3])})
                        del _stalls[:-20]
                        idx += 1
                        continue
                    if late > 0.006:
                        _late.append({"loop": loop_i, "s": round(evs[idx][0] / step_dur, 2),
                                      "kind": int(evs[idx][1]), "ch": int(evs[idx][2]),
                                      "note": int(evs[idx][3]), "late_ms": round(late * 1000, 1)})
                        del _late[:-40]
                    _, kind, ch, note, vel = evs[idx]
                    if kind == 0:
                        send(mido.Message("note_on", note=note, velocity=vel, channel=ch), dev)
                    elif kind == 1:
                        send(mido.Message("note_off", note=note, velocity=0, channel=ch), dev)
                    elif kind == 3:
                        send(mido.Message("control_change", control=note, value=vel, channel=ch), dev)
                    idx += 1
            _state["loops_done"] = loop_i + 1
    except Exception as e:  # noqa
        _state["last_error"] = repr(e)
    finally:
        try:
            import ctypes
            ctypes.windll.winmm.timeEndPeriod(1)
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)  # koniec blokady
        except Exception:
            pass
        if gc_was:
            gc.enable()
        if use_clock:
            try:
                send(mido.Message("stop"), dev)
            except Exception:
                pass
        _state["playing"] = False


def start_play(spec, dev=None):
    global _player
    with _play_lock:
        stop_play(quiet=True)
        _stop_flag.clear()
        _player = threading.Thread(target=_run_sequence, args=(spec, dev), daemon=True)
        _player.start()


def stop_play(quiet=False, dev=None):
    _stop_flag.set()
    if _player and _player.is_alive():
        _player.join(timeout=2)
    all_off(dev)


def all_off(dev=None):
    for ch in range(16):
        try:
            send(mido.Message("control_change", control=123, value=0, channel=ch), dev)
        except Exception:
            pass


# ---------------------------------------------------------------- song / sounds
_BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def _patch_bytes(spec):
    """Patch payload from inline hex or a .syx file (F0 .. F7 or raw body)."""
    if spec.get("hex"):
        raw = bytes.fromhex(spec["hex"].replace(" ", ""))
    elif spec.get("file"):
        path = spec["file"]
        if not os.path.isabs(path):
            path = os.path.join(_BASE_DIR, path)
        raw = bytes.fromhex(open(path).read().strip().replace(" ", ""))
    else:
        return None
    if raw[:1] == b"\xf0" and raw[-1:] == b"\xf7":
        raw = raw[1:-1]
    return list(raw)


def apply_parts(spec, dev):
    """v2: ustawia bank select + program change + level/pan per kanal (FANTOM itd.)."""
    parts = spec.get("parts") or []
    applied = []
    for p in parts:
        ch = int(p.get("ch", 0)) & 15
        if "bank_msb" in p:
            send(mido.Message("control_change", control=0, value=int(p["bank_msb"]), channel=ch), dev)
            time.sleep(0.005)
        if "bank_lsb" in p:
            send(mido.Message("control_change", control=32, value=int(p["bank_lsb"]), channel=ch), dev)
            time.sleep(0.005)
        if "pc" in p:
            send(mido.Message("program_change", program=int(p["pc"]), channel=ch), dev)
            time.sleep(0.005)
        if "level" in p:
            send(mido.Message("control_change", control=7, value=int(p["level"]), channel=ch), dev)
            time.sleep(0.005)
        if "pan" in p:
            send(mido.Message("control_change", control=10, value=int(p["pan"]), channel=ch), dev)
            time.sleep(0.005)
        applied.append("ch%d" % (ch + 1))
    return applied


def apply_sounds(spec, dev):
    """v1: patche SysEx + miks dla Circuit Tracks."""
    sounds = spec.get("sounds") or {}
    applied = []
    for key in ("synth1", "synth2"):
        s = sounds.get(key)
        if not s:
            continue
        data = _patch_bytes(s)
        if data:
            send(mido.Message("sysex", data=data), dev)
            applied.append(key)
            time.sleep(0.05)
    mix = spec.get("mix") or {}
    ch = 15  # MIDI channel 16 = project control
    respect = bool(mix.get("respect_mixer"))
    for name, cc in (("synth1_level", 12), ("synth2_level", 14),
                     ("synth1_pan", 117), ("synth2_pan", 118)):
        if respect:
            break
        if name in mix:
            send(mido.Message("control_change", channel=ch, control=cc, value=int(mix[name])), dev)
    drums = mix.get("drum_levels") or {}
    for idx, cc in ((1, 12), (2, 23), (3, 45), (4, 53)):
        if str(idx) in drums or idx in drums:
            v = drums.get(str(idx), drums.get(idx))
            send(mido.Message("control_change", channel=9, control=cc, value=int(v)), dev)
    patches = mix.get("drum_patches") or {}
    for idx, cc in ((1, 8), (2, 18), (3, 44), (4, 50)):
        if str(idx) in patches or idx in patches:
            v = patches.get(str(idx), patches.get(idx))
            send(mido.Message("control_change", channel=9, control=cc, value=int(v)), dev)
            applied.append("drum%d_patch=%s" % (idx, v))
    mf = mix.get("master_filter") or {}
    if "cutoff" in mf:
        send(mido.Message("control_change", channel=ch, control=74, value=int(mf["cutoff"])), dev)
    if "resonance" in mf:
        send(mido.Message("control_change", channel=ch, control=71, value=int(mf["resonance"])), dev)
    return applied


def apply_cc_init(spec, dev):
    """cc_init: lista {ch, cc, val} wysylana po parts (np. CC74 cutoff offset).

    UWAGA: CC74 na FANTOMIE jest wzgledny (64 = bez zmiany). Dlatego przed
    podbiciem warto podac val=0 (dobicie do minimum), zeby wynik byl powtarzalny.
    """
    applied = []
    for item in spec.get("cc_init") or []:
        ch = int(item.get("ch", 0)) & 15
        send(mido.Message("control_change", control=int(item["cc"]),
                          value=int(item["val"]), channel=ch), dev)
        applied.append("ch%d:cc%d=%s" % (ch + 1, int(item["cc"]), item["val"]))
        time.sleep(0.01)
    return applied


def apply_setup(spec, dev):
    """v2 parts maja priorytet; inaczej stary format (patche Circuit)."""
    if spec.get("parts"):
        applied = apply_parts(spec, dev)
        applied += apply_cc_init(spec, dev)
        return applied
    applied = apply_sounds(spec, dev)
    applied += apply_cc_init(spec, dev)
    return applied


def song_to_play(spec):
    """Flatten sections/events from a song file into a /play payload."""
    events = [dict(e) for e in spec.get("events", [])]
    offset = 0.0
    for sec in spec.get("sections", []):
        off = float(sec.get("start", offset))
        for e in sec.get("events", []):
            ev = dict(e)
            ev["s"] = float(e.get("s", 0)) + off
            events.append(ev)
        offset = off + float(sec.get("bars", 0)) * 16
    return {"bpm": spec.get("bpm", 120), "loops": spec.get("loops", 1),
            "swing": spec.get("swing", 0), "clock": spec.get("clock", False),
            "loop_len": spec.get("loop_len"),
            "events": sorted(events, key=lambda x: (float(x.get("s", 0)), x.get("ch", 0)))}


def note(ch, n, vel=100, dur=0.3, dev=None):
    send(mido.Message("note_on", note=n, velocity=vel, channel=ch), dev)

    def _off():
        time.sleep(dur)
        send(mido.Message("note_off", note=n, velocity=0, channel=ch), dev)

    threading.Thread(target=_off, daemon=True).start()


# ---------------------------------------------------------------- HTTP
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path.startswith("/status"):
            _state["available"] = _devices_guess()
            st = dict(_state)
            st["late"] = _late[-20:]
            st["stalls"] = _stalls[-10:]
            try:
                p = _ports.get(_state["device"])
                st["port_out"] = p["out_name"] if p else None
                st["port_in"] = p["in_name"] if p else None
            except Exception:
                pass
            return self._json(st)
        if self.path.startswith("/ports"):
            return self._json(_names())
        if self.path.startswith("/devices"):
            return self._json({"devices": _devices_guess(), "ports": _names(),
                               "active": _state["device"]})
        self._json({"error": "not found"}, 404)

    def do_POST(self):
        global _capture_until, _capture_buf, _capture_path, _capture_dev
        n = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(n) if n else b"{}"
        try:
            d = json.loads(raw or b"{}")
        except Exception:
            return self._json({"error": "bad json"}, 400)
        try:
            dev = d.get("device") or _state["device"]
            if self.path.startswith("/device"):
                name = d.get("name") or d.get("device")
                if not name:
                    return self._json({"error": "name required"}, 400)
                p = set_device(name)
                return self._json({"ok": True, "device": _state["device"],
                                   "port_out": p["out_name"], "port_in": p["in_name"]})
            if d.get("device"):
                set_device(d["device"])
                dev = d["device"]
            if self.path.startswith("/note"):
                note(int(d.get("ch", 0)), int(d["note"]), int(d.get("vel", 100)),
                     float(d.get("dur", 0.3)), dev)
                return self._json({"ok": True, "device": dev})
            if self.path.startswith("/cc"):
                send(mido.Message("control_change", control=int(d["cc"]),
                                  value=int(d["val"]), channel=int(d.get("ch", 0))), dev)
                return self._json({"ok": True, "device": dev})
            if self.path.startswith("/pc"):
                send(mido.Message("program_change", program=int(d["prog"]),
                                  channel=int(d.get("ch", 15))), dev)
                return self._json({"ok": True, "device": dev})
            if self.path.startswith("/play"):
                if d.get("parts") or d.get("sounds"):
                    apply_setup(d, dev)
                start_play(d, dev)
                return self._json({"ok": True, "device": dev, "bpm": d.get("bpm"),
                                   "loops": d.get("loops", 1)})
            if self.path.startswith("/song"):
                applied = apply_setup(d, dev)
                play_spec = song_to_play(d)
                start_play(play_spec, dev)
                return self._json({"ok": True, "name": d.get("name"), "device": dev,
                                   "bpm": play_spec["bpm"], "events": len(play_spec["events"]),
                                   "patches_applied": applied})
            if self.path.startswith("/patch/save"):
                loc = int(d.get("synth", 0)) & 1
                send(mido.Message("sysex", data=[0x00, 0x20, 0x29, 0x01, 0x64, 0x40, loc]), dev)
                return self._json({"ok": True, "requested": loc})
            if self.path.startswith("/stop"):
                stop_play(dev=dev)
                return self._json({"ok": True})
            if self.path.startswith("/panic"):
                stop_play(quiet=True, dev=dev)
                all_off(dev)
                return self._json({"ok": True})
            if self.path.startswith("/capture") and not self.path.startswith("/capture_"):
                secs = float(d.get("seconds", 3))
                _capture_buf = []
                _capture_dev = d.get("capture_device") or dev
                _capture_path = None
                if d.get("save"):
                    _capture_path = os.path.join(_BASE_DIR, "capture_%d.json" % int(time.time()))
                _capture_until = time.time() + secs
                time.sleep(secs)
                _capture_until = 0
                summary = _capture_summary(_capture_buf)
                summary.update({"ok": True, "count": len(_capture_buf), "saved": _capture_path})
                if _capture_path:
                    try:
                        with open(_capture_path, "w") as f:
                            json.dump(_capture_buf, f)
                    except Exception as e:  # noqa
                        summary["save_error"] = repr(e)
                return self._json(summary)
            if self.path.startswith("/capture_start"):
                secs = float(d.get("seconds", 60))
                _capture_buf = []
                _capture_dev = d.get("capture_device") or dev
                _capture_until = time.time() + secs
                return self._json({"ok": True, "seconds": secs, "device": _capture_dev})
            if self.path.startswith("/capture_result"):
                summary = _capture_summary(_capture_buf)
                summary.update({"ok": True, "count": len(_capture_buf),
                                "active": time.time() < _capture_until,
                                "messages": _capture_buf[-120:]})
                return self._json(summary)
            if self.path.startswith("/request_patch"):
                loc = int(d.get("synth", 0)) & 1
                data = [0x00, 0x20, 0x29, 0x01, 0x64, 0x40, loc]
                send(mido.Message("sysex", data=data), dev)
                return self._json({"ok": True, "sent": "F0 00 20 29 01 64 40 %02X F7" % loc})
            if self.path.startswith("/sysex"):
                data = bytes.fromhex(d["hex"].replace(" ", ""))
                send(mido.Message("sysex", data=list(data[1:-1]) if data[0] == 0xF0 else list(data)), dev)
                return self._json({"ok": True, "device": dev})
            return self._json({"error": "not found"}, 404)
        except Exception as e:  # noqa
            _state["last_error"] = repr(e)
            return self._json({"error": repr(e)}, 500)


def main():
    try:
        p = open_device(DEFAULT_DEVICE)
        print("MIDI bridge v2 on 127.0.0.1:%d -> %s (out=%s in=%s)" %
              (PORT_HTTP, DEFAULT_DEVICE, p["out_name"], p["in_name"]), flush=True)
    except Exception as e:
        print("MIDI bridge v2 na 127.0.0.1:%d BEZ urzadzenia (%r), czekam na /device" %
              (PORT_HTTP, e), flush=True)
    _state["available"] = _devices_guess()
    srv = ThreadingHTTPServer(("127.0.0.1", PORT_HTTP), Handler)
    srv.serve_forever()


if __name__ == "__main__":
    main()
