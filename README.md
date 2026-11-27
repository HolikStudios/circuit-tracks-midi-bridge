# Circuit Tracks MIDI bridge

Python HTTP-to-MIDI bridge for the **Novation Circuit Tracks**, plus the song files
and generators used to build the piece **MAGIC ARP v1.2**.

> **This repository is course material** for the tutorial series
> **AI-augmented music creation** at
> <https://all4music.taplic.com/tutorials/ai/>
> It is published as a working reference, not as a general-purpose product.

## What it does

The bridge runs next to the hardware and turns JSON into MIDI, so an agent (or a
script) can compose, tweak sounds and listen back:

| Endpoint | Purpose |
|---|---|
| `POST /song` | load patches, set mixer levels, apply `cc_init`, then play an event list |
| `POST /note`, `POST /cc`, `POST /pc` | live performance |
| `POST /play`, `POST /stop`, `POST /panic` | transport control (always send stop then panic) |
| `POST /capture_start`, `POST /capture_result` | listen to incoming MIDI (notes, CC, SysEx, clock) |
| `POST /request_patch` | SysEx patch dump request (348-byte answer, name in first 16 bytes) |
| `GET /status`, `GET /devices` | state and port discovery |

## Install

```bash
python -m pip install mido python-rtmidi
python bridge.py            # HTTP on 127.0.0.1:54323
```

No vendor driver is required: the Circuit Tracks is USB class-compliant, so two
ports appear, for example `Circuit Tracks 0` (input) and `Circuit Tracks 1` (output).

## Play the reference song

```bash
curl -X POST http://127.0.0.1:54323/song \
     -H "Content-Type: application/json" \
     --data-binary @songs/ct-magic-arp-v1.2.json
curl -X POST http://127.0.0.1:54323/stop
curl -X POST http://127.0.0.1:54323/panic
```

## Song format (short)

```json
{
  "format": "circuit-tracks-song/1",
  "bpm": 120, "bars": 32, "loops": 2,
  "sounds": { "synth1": {"name": "BassOSC", "hex": "F0..."},
              "synth2": {"name": "Tablewaver Uni", "hex": "F0..."} },
  "mix": { "synth1_level": 112, "synth2_level": 127,
           "drum_levels": {"1": 0, "2": 0, "3": 0, "4": 0} },
  "cc_init": [ {"ch": 0, "cc": 73, "val": 45} ],
  "events": [ {"s": 0, "ch": 1, "note": 83, "vel": 118, "len": 0.9} ]
}
```

* `s` — absolute step on a 16-step-per-bar grid (step 0 is the downbeat)
* `ch` — 0 = Synth 1, 1 = Synth 2, 9 = drums
* `len` — duration in steps
* `cc_init` — control changes sent *after* the patch, so the sound is reproducible

## Contents

```
bridge.py                  the bridge (HTTP server + scheduler)
songs/ct-magic-arp-v1.2.json   the finished reference piece
songs/ct-magic-arp-1.json      the frozen intermediate version
generators/                scripts that build songs from rules, not from typing
patches/                   patch dumps captured from the hardware (.syx as hex)
```

## Notes that cost time

1. Send each note immediately. Batching 32 messages makes the device play one hit.
2. Note-off must precede the next note-on (1 ms earlier), otherwise phrases click.
3. Circuit Tracks must be in **chromatic** scale, or incoming notes get snapped.
4. Drum pads are notes 60/62/64/65, not General MIDI numbers.
5. Program change counts from zero: the tone shown on screen is PC + 1.
6. Patch dumps only answer when the device is idle enough; retry the request.

## License

**Copyright (c) 2026 HolikStudios.com - Dorothy Simons. All rights reserved.**
Contact: **dorothy@holikstudios.com**

Free for personal, educational and non-commercial use. Commercial use and use in
a competing product or service require written permission. Full terms:
[LICENSE.md](LICENSE.md).

Course material for the series *AI-augmented music creation*:
<https://all4music.taplic.com/tutorials/ai/> — the article is the worked example
of how this code is used.

No third-party musical compositions are included. Song files in `songs/` are
original works; patch dumps in `patches/` were captured from the author's own
hardware. Novation and Circuit Tracks are trademarks of Focusrite Audio
Engineering Ltd.; this project is not affiliated with or endorsed by them.
