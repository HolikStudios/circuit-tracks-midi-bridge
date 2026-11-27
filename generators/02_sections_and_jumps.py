#!/usr/bin/env python3
# Copyright (c) 2026 HolikStudios.com - Dorothy Simons. All rights reserved.
# Course material: "AI-augmented music creation"
# https://all4music.taplic.com/tutorials/ai/
# Personal / educational use only - no commercial or competing use.
# Contact: dorothy@holikstudios.com  |  See LICENSE.md
"""Modern Full 01 - caly utwor, transpozycja klucza, arp przeliczony.

Progresja wyjsciowa: Am - F - C - G. Transpozycja: +2 poltony -> Bm - G - D - A.
Sekcje (48 taktow, 120 BPM):
  A (1-16)  : arp 16-tkami z sus (jak dotad), akord co 4 takty
  B (17-32) : S2 "odjezdza" - skoki oktawowe, akord co 2 takty
  C (33-48) : kulminacja - skoki +24 na akcentach, akord co 2 takty, crescendo
Bas: wpisany (rownne osemki, oktawa nizej) ale wyciszony w miksie - mozna wrocic CC12.
"""
import json

BPM = 120
TRANSPOSE = 2          # +2 poltony: Am->Bm, F->G, C->D, G->A

# (nazwa, pryma w rejestrze arpu, tercja, kwinta) - tercja wzgledem prymy
BASE = [
    ("Am", 57, 3, 7),
    ("F",  53, 4, 7),
    ("C",  60, 4, 7),
    ("G",  55, 4, 7),
]

ARP = [0, 1, 2, 3, 2, 1, 2, 3, 3, 2, 1, 0, 1, 2, 3, 2]
events = []


def add(s, ch, note, vel, length):
    if 0 <= note <= 127:
        events.append({"s": s, "ch": ch, "note": int(note),
                       "vel": int(max(1, min(127, vel))), "len": round(length, 3)})


def chord_tones(root, third, fifth, trans=TRANSPOSE):
    r = root + trans
    return [r, r + third, r + fifth, r + 12]


def sus_tones(root, third, fifth, mode, trans=TRANSPOSE):
    r = root + trans
    if mode == "sus4":
        return [r, r + 5, r + fifth, r + 12]
    if mode == "sus2":
        return [r, r + 2, r + fifth, r + 12]
    return chord_tones(root, third, fifth, trans)


def add_bass(bar, bass_root):
    """Rownne osemki, oktawa nizej od prymy arpu - wzory jak w arp-10."""
    pats = [
        [0, 0, 12, 0, 0, 12, 0, 12],
        [0, 7, 12, 7, 0, 7, 12, 7],
        [0, 12, 7, 12, 0, 12, 7, 12],
        [0, 0, 7, 12, 7, 0, 12, 0],
    ]
    pat = pats[(bar // 4 * 2 + bar % 4) % len(pats)]
    for i, off in enumerate(pat):
        vel = 108 if i in (0, 4) else 94
        add(bar * 16 + i * 2, 0, bass_root + off, vel, 1.6)


# ---------------- sekcja A: 16 taktow, akord co 4 ----------------
for bar in range(16):
    name, root, third, fifth = BASE[(bar // 4) % 4]
    pos = bar % 4
    mode = "sus4" if pos == 1 else ("sus2" if pos == 2 else "plain")
    t = sus_tones(root, third, fifth, mode)
    for i, step in enumerate(ARP):
        vel = 118 if i % 4 == 0 else (92 if i % 2 == 0 else 74)
        add(bar * 16 + i, 1, t[step] + 12, vel, 0.9)
    add_bass(bar, root + TRANSPOSE - 12)

# ---------------- sekcja B: 16 taktow, akord co 2, skoki oktawowe ----------------
for bar in range(16, 32):
    name, root, third, fifth = BASE[((bar - 16) // 2) % 4]
    t = chord_tones(root, third, fifth)
    for i, step in enumerate(ARP):
        n = t[step] + 12
        if i % 4 == 2:          # co czwarta nuta NIZEJ o oktawę
            n -= 12
        vel = 120 if i % 4 == 0 else (98 if i % 2 == 0 else 78)
        add(bar * 16 + i, 1, n, vel, 0.9)
    add_bass(bar, root + TRANSPOSE - 12)

# ---------------- sekcja C: kulminacja, skoki +24, crescendo ----------------
for bar in range(32, 48):
    name, root, third, fifth = BASE[((bar - 32) // 2) % 4]
    t = chord_tones(root, third, fifth)
    grow = (bar - 32) / 16            # 0..1
    for i, step in enumerate(ARP):
        n = t[step] + 12
        if i % 4 == 0:
            n += (24 if (i // 4) % 2 == 0 else -24)   # akcenty na zmiane w gore i w dol
        elif i % 4 == 2:
            n += (12 if (i // 8) % 2 == 0 else -12)
        vel = int(112 + 15 * grow) if i % 4 == 0 else int(88 + 10 * grow)
        add(bar * 16 + i, 1, n, vel, 0.9)
    add_bass(bar, root + TRANSPOSE - 12)

# zamkniecie: ostatni takt - dlugi ton na gorze
last = 47
name, root, third, fifth = BASE[((last - 32) // 2) % 4]
t = chord_tones(root, third, fifth)
for i in range(0, 16, 4):
    add(last * 16 + i, 1, t[3] - 12, 108, 3.5)

d = {
    "format": "circuit-tracks-song/1",
    "name": "ct-modern-full-02",
    "title": "Modern Full 02 - skoki arpu w dol i w gore (B: w dol, C: naprzemiennie)",
    "bpm": BPM,
    "bars": 48,
    "loop": True,
    "loops": 2,
    "instrument_set": "MODERN v1",
    "transpose": TRANSPOSE,
    "sounds": {
        "synth1": {"name": "Random Decay", "file": "patches/synth1_random_decay.syx",
                   "hex": open("../patches/synth1_random_decay.syx").read().strip()},
        "synth2": {"name": "Tablewaver Uni", "file": "patches/synth2_tablewaver_uni.syx",
                   "hex": open("../patches/synth2_tablewaver_uni.syx").read().strip()},
    },
    "mix": {"synth1_level": 0, "synth2_level": 127,
            "drum_levels": {"1": 0, "2": 0, "3": 0, "4": 0}},
    "cc_init": [
        {"ch": 1, "cc": 73, "val": 8},
        {"ch": 1, "cc": 75, "val": 60},
        {"ch": 1, "cc": 70, "val": 70},
        {"ch": 1, "cc": 72, "val": 40},
        {"ch": 1, "cc": 51, "val": 127},
        {"ch": 1, "cc": 52, "val": 127},
    ],
    "drum_map": {},
    "arrangement": [
        {"bars": 16, "name": "A", "note": "arp z sus, akord co 4 takty, bas wyciszony"},
        {"bars": 16, "name": "B", "note": "arp odjezdza w dol: skoki -12 na akcentach, akord co 2 takty"},
        {"bars": 16, "name": "C", "note": "kulminacja: akcenty +24/-24 naprzemiennie, crescendo, dlugi ton nisko"},
    ],
    "events": sorted(events, key=lambda e: (e["s"], e["ch"], e["note"])),
}

with open("ct-modern-full-02.json", "w") as f:
    json.dump(d, f, indent=1)

print("bars: 48 | events:", len(events),
      "| arp:", sum(1 for e in events if e["ch"] == 1),
      "| bas:", sum(1 for e in events if e["ch"] == 0))
