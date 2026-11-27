#!/usr/bin/env python3
# Copyright (c) 2026 HolikStudios.com - Dorothy Simons. All rights reserved.
# Course material: "AI-augmented music creation"
# https://all4music.taplic.com/tutorials/ai/
# Personal / educational use only - no commercial or competing use.
# Contact: dorothy@holikstudios.com  |  See LICENSE.md
"""Modern Arp 08 - przejscia sus w obrebie jednego akordu.

Kazdy akord trwa 4 takty:
  takt 1: czysty trojskladnik
  takt 2: sus4 (tercja -> kwarta)
  takt 3: sus2 (tercja -> sekunda)
  takt 4: powrot do trojskladnika + walk w basie do nastepnego akordu
Arp gra oktawę wyżej (separacja rejestrow), akcenty 118/92/74.
"""
import json

BPM = 120
BARS_PER_CHORD = 4
ROUNDS = 2
ARP = [0, 1, 2, 3, 2, 1, 2, 3, 3, 2, 1, 0, 1, 2, 3, 2]

# (nazwa, [pryma, tercja, kwinta, oktawa], tercja_w_poltonach, bas)
CHORDS = [
    ("Am", [57, 60, 64, 69], 3, 45),
    ("F",  [53, 57, 60, 65], 4, 41),
    ("C",  [60, 64, 67, 72], 4, 48),
    ("G",  [55, 59, 62, 67], 4, 43),
]
BARS = len(CHORDS) * BARS_PER_CHORD * ROUNDS

BASS_VARIANTS = {
    0: [0, 0, 12, 0, 0, 12, 0, 12],
    1: [0, 0, 12, 0, 0, 7, 10, 7],
    2: [0, 7, 12, 10, 0, 12, 7, 12],
}

events = []


def add(s, ch, note, vel, length):
    if 0 <= note <= 127:
        events.append({"s": s, "ch": ch, "note": int(note),
                       "vel": int(vel), "len": round(length, 3)})


def tones_for(pos, root, third, fifth, octv):
    """Zwraca liste [pryma, X, kwinta, oktawa] dla danego taktu frazy."""
    if pos == 1:      # sus4: tercja -> kwarta (5 poltonow)
        return [root, root + 5, fifth, octv]
    if pos == 2:      # sus2: tercja -> sekunda (2 poltony)
        return [root, root + 2, fifth, octv]
    return [root, third, fifth, octv]   # czysty / rozwiazanie


for bar in range(BARS):
    idx = (bar // BARS_PER_CHORD) % len(CHORDS)
    name, tones, third, bass_root = CHORDS[idx]
    base = bar * 16
    pos = bar % BARS_PER_CHORD

    # S2: arp oktawę wyżej, z sus w srodku frazy
    t = tones_for(pos, tones[0], tones[1], tones[2], tones[3])
    for i, step in enumerate(ARP):
        vel = 118 if i % 4 == 0 else (92 if i % 2 == 0 else 74)
        add(base + i, 1, t[step] + 12, vel, 0.9)

    # S1: bas - warianty + walk w ostatnim takcie frazy
    if pos == BARS_PER_CHORD - 1:
        next_root = CHORDS[(idx + 1) % len(CHORDS)][3]
        approach = next_root - 2 - bass_root
        walk = [0, 12, 10, 7, 0, 7, 10, approach]
        for i, off in enumerate(walk):
            vel = 108 if i in (0, 4) else (96 if off in (12, approach) else 88)
            add(base + i * 2, 0, bass_root + off, vel, 1.6)
    else:
        for i, off in enumerate(BASS_VARIANTS[pos]):
            vel = 106 if i in (0, 4) else (96 if off in (7, 10) else 88)
            add(base + i * 2, 0, bass_root + off, vel, 1.7)

# lift arpu raz na petle (ostatni takt)
last = BARS - 1
idx = (last // BARS_PER_CHORD) % len(CHORDS)
t = CHORDS[idx][1]
for i in range(8, 16):
    add(last * 16 + i, 1, t[ARP[i]] + 24, 92, 0.8)

d = {
    "format": "circuit-tracks-song/1",
    "name": "ct-modern-arp-08",
    "title": "Modern Arp 08 - sus4 / sus2 w obrebie akordu",
    "bpm": BPM,
    "bars": BARS,
    "loop": True,
    "loops": 3,
    "instrument_set": "MODERN v1",
    "sounds": {
        "synth1": {"name": "Random Decay", "file": "patches/synth1_random_decay.syx",
                   "hex": open("../patches/synth1_random_decay.syx").read().strip()},
        "synth2": {"name": "Tablewaver Uni", "file": "patches/synth2_tablewaver_uni.syx",
                   "hex": open("../patches/synth2_tablewaver_uni.syx").read().strip()},
    },
    "mix": {"synth1_level": 98, "synth2_level": 127,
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
        {"bars": 16, "name": "A", "note": "kazdy akord: czysty -> sus4 -> sus2 -> rozwiazanie + walk basu"},
        {"bars": 16, "name": "B", "note": "to samo; lift arpu w ostatnim takcie calosci"},
    ],
    "events": sorted(events, key=lambda e: (e["s"], e["ch"], e["note"])),
}

with open("ct-modern-arp-08.json", "w") as f:
    json.dump(d, f, indent=1)

print("bars:", BARS, "events:", len(events))
