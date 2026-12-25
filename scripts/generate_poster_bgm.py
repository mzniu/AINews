"""Rebuild the 24 original instrumental AINews beds from their scores."""
from __future__ import annotations

import argparse
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from imageio_ffmpeg import get_ffmpeg_exe

RATE = 44_100
ROOT = Path(__file__).resolve().parents[1]
TAU = 2 * np.pi


@dataclass(frozen=True)
class Score:
    stem: str
    bpm: tuple[int, int]
    instruments: tuple[str, str]
    # Bass note and four upper voices, in MIDI pitches.
    chords: tuple[tuple[int, ...], ...]
    # Two four-bar melodies. Each note is (sixteenth within bar, pitch).
    melodies: tuple[tuple[tuple[tuple[int, int], ...], ...], ...]
    kicks: tuple[tuple[int, ...], tuple[int, ...]]
    backbeat: tuple[int, ...]
    swing: float = 0


SCORES = (
    Score(
        "Ignition", (128, 124), ("supersaw", "pluck"),
        ((43, 54, 57, 59, 62), (35, 54, 57, 59, 62), (38, 54, 57, 62, 64), (33, 52, 57, 59, 61)),
        (
            (((0, 69), (3, 71), (6, 74), (10, 78), (14, 76)), ((0, 74), (6, 71), (12, 69)),
             ((0, 66), (3, 69), (6, 74), (12, 76)), ((0, 73), (8, 69), (14, 66))),
            (((0, 74), (2, 78), (6, 76), (11, 71)), ((2, 69), (4, 71), (8, 74), (14, 69)),
             ((0, 76), (6, 74), (9, 69), (14, 66)), ((0, 64), (3, 69), (8, 73), (10, 71))),
        ),
        ((0, 4, 8, 12), (0, 3, 6, 8, 14)), (4, 12),
    ),
    Score(
        "Prism", (105, 110), ("glass", "keys"),
        ((42, 52, 56, 57, 61), (40, 51, 54, 56, 59), (37, 52, 56, 59, 63), (35, 51, 56, 59, 63)),
        (
            (((0, 73), (3, 68), (7, 64), (12, 68)), ((0, 71), (3, 66), (10, 63)),
             ((0, 68), (5, 71), (8, 75), (13, 73)), ((0, 71), (7, 68), (12, 66))),
            (((0, 64), (6, 66), (10, 68)), ((0, 63), (4, 66), (12, 71)),
             ((0, 73), (3, 75), (8, 68)), ((0, 66), (8, 63), (14, 59))),
        ),
        ((0, 7, 10), (0, 6, 8, 13)), (4, 12),
    ),
    Score(
        "Ticker", (108, 104), ("muted", "brass"),
        ((41, 51, 55, 56, 60), (37, 53, 56, 60, 63), (32, 51, 55, 60, 63), (39, 51, 55, 58, 60)),
        (
            (((0, 65), (3, 68), (6, 72), (12, 67)), ((0, 68), (7, 65), (10, 63)),
             ((2, 60), (5, 63), (8, 67), (14, 68)), ((2, 70), (6, 67), (12, 63))),
            (((0, 72), (6, 68), (14, 65)), ((0, 63), (3, 65), (8, 68)),
             ((0, 67), (4, 63), (11, 60)), ((0, 58), (6, 63), (10, 67))),
        ),
        ((0, 3, 8, 10, 14), (0, 6, 9, 12)), (4, 12), 0.06,
    ),
    Score(
        "Undercurrent", (86, 90), ("felt", "glass"),
        ((38, 45, 53, 57, 64), (34, 46, 53, 57, 62), (38, 45, 52, 57, 60), (33, 45, 52, 55, 62)),
        (
            (((0, 62), (8, 64), (11, 65)), ((0, 65), (10, 62)),
             ((0, 60), (8, 57), (14, 60)), ((0, 62), (8, 57))),
            (((0, 69), (6, 65)), ((0, 62), (3, 65), (12, 69)),
             ((0, 64), (10, 60)), ((0, 57), (7, 55), (12, 64))),
        ),
        ((0, 3, 10), (0, 7, 12)), (8,),
    ),
    Score(
        "Closeup", (92, 96), ("keys", "felt"),
        ((36, 51, 55, 58, 62), (41, 51, 55, 57, 62), (34, 50, 53, 57, 60), (43, 53, 57, 58, 62)),
        (
            (((0, 67), (3, 70), (6, 74), (12, 72)), ((0, 69), (7, 67), (13, 65)),
             ((0, 62), (5, 65), (8, 69), (14, 72)), ((0, 70), (6, 69), (11, 65))),
            (((0, 74), (6, 70), (10, 67)), ((0, 65), (3, 67), (8, 69), (14, 72)),
             ((2, 69), (6, 65), (10, 62)), ((0, 58), (4, 62), (10, 65), (14, 69))),
        ),
        ((0, 7, 10), (0, 6, 8, 14)), (4, 12), 0.16,
    ),
    Score(
        "Daybreak", (112, 108), ("pluck", "muted"),
        ((36, 52, 55, 60, 62), (40, 50, 55, 59, 64), (33, 52, 55, 60, 64), (43, 50, 55, 59, 64)),
        (
            (((0, 67), (4, 72), (7, 74), (12, 76)), ((0, 71), (6, 67), (12, 64)),
             ((0, 69), (4, 72), (10, 76)), ((0, 74), (7, 71), (12, 67))),
            (((0, 64), (3, 67), (9, 72)), ((0, 74), (6, 71), (10, 67), (14, 64)),
             ((0, 60), (3, 64), (6, 69), (12, 72)), ((2, 71), (6, 67), (10, 62))),
        ),
        ((0, 4, 8, 14), (0, 6, 10, 12)), (4, 12),
    ),
    Score(
        "Accelerate", (132, 128), ("supersaw", "pluck"),
        ((40, 52, 55, 59, 64), (36, 48, 55, 60, 64), (43, 55, 59, 62, 67), (38, 50, 57, 62, 66)),
        (
            (((0, 71), (3, 74), (6, 79), (10, 76), (14, 83)), ((0, 79), (5, 76), (10, 74), (14, 71)),
             ((0, 74), (4, 79), (8, 83), (12, 81)), ((0, 78), (5, 74), (9, 71), (14, 69))),
            (((0, 74), (2, 79), (7, 83), (11, 81)), ((0, 76), (4, 74), (9, 71), (13, 67)),
             ((0, 79), (5, 83), (9, 86), (14, 83)), ((0, 74), (3, 71), (8, 69), (12, 66))),
        ),
        ((0, 4, 8, 12), (0, 3, 8, 11, 14)), (4, 12),
    ),
    Score(
        "Trace", (116, 112), ("bell", "glass"),
        ((45, 57, 61, 64, 68), (40, 52, 59, 64, 68), (42, 54, 61, 64, 69), (47, 59, 63, 66, 71)),
        (
            (((0, 76), (5, 73), (8, 69), (13, 71)), ((1, 73), (6, 76), (12, 80)),
             ((0, 71), (4, 76), (10, 78), (14, 76)), ((2, 80), (7, 76), (12, 73))),
            (((0, 80), (4, 76), (9, 73), (13, 76)), ((0, 71), (7, 76), (11, 80)),
             ((2, 78), (6, 73), (10, 76), (15, 81)), ((0, 76), (5, 73), (10, 71))),
        ),
        ((0, 8), (0, 6, 10)), (8,),
    ),
    Score(
        "Momentum", (126, 122), ("muted", "pulse"),
        ((38, 50, 53, 57, 62), (34, 46, 53, 58, 62), (41, 53, 57, 60, 65), (36, 48, 55, 60, 64)),
        (
            (((0, 69), (4, 72), (7, 77), (11, 74)), ((0, 72), (5, 69), (10, 67), (14, 65)),
             ((0, 77), (3, 74), (8, 72), (12, 69)), ((0, 72), (4, 76), (9, 79), (13, 76))),
            (((0, 72), (3, 76), (7, 79), (12, 77)), ((0, 74), (5, 72), (10, 69), (14, 67)),
             ((0, 69), (4, 72), (9, 77), (13, 74)), ((0, 76), (4, 72), (8, 69), (12, 67))),
        ),
        ((0, 4, 8, 12), (0, 5, 8, 12)), (4, 12),
    ),
    Score(
        "Alert", (98, 102), ("glass", "pulse"),
        ((38, 50, 53, 57, 61), (35, 47, 54, 59, 62), (33, 45, 52, 57, 61), (36, 48, 55, 59, 62)),
        (
            (((0, 62), (7, 65), (12, 69)), ((0, 65), (10, 69)),
             ((2, 64), (8, 69), (14, 67)), ((0, 62), (9, 66), (14, 69))),
            (((0, 69), (6, 65), (12, 62)), ((1, 67), (8, 64), (14, 69)),
             ((0, 65), (7, 69), (12, 72)), ((2, 66), (9, 62), (14, 65))),
        ),
        ((0, 8, 12), (0, 6, 10, 14)), (8,),
    ),
    Score(
        "Spotlight", (104, 108), ("keys", "softpluck"),
        ((36, 48, 55, 60, 64), (33, 45, 52, 57, 60), (41, 53, 57, 60, 64), (38, 50, 53, 57, 62)),
        (
            (((0, 67), (4, 72), (9, 76), (14, 72)), ((0, 69), (6, 72), (12, 76)),
             ((2, 67), (7, 72), (12, 74)), ((0, 72), (5, 69), (10, 67), (14, 64))),
            (((0, 72), (5, 76), (10, 74)), ((0, 67), (4, 72), (12, 76)),
             ((2, 69), (6, 74), (11, 72), (14, 69)), ((0, 76), (5, 72), (10, 69))),
        ),
        ((0, 7, 10), (0, 8, 12)), (4, 12),
    ),
    Score(
        "Quickcut", (132, 128), ("supersaw", "brass"),
        ((37, 49, 52, 56, 61), (33, 45, 52, 57, 61), (40, 52, 56, 59, 64), (35, 47, 54, 59, 62)),
        (
            (((0, 73), (3, 76), (6, 80), (10, 76), (14, 83)), ((0, 76), (5, 73), (9, 71), (13, 68)),
             ((0, 80), (4, 76), (8, 73), (12, 71)), ((0, 73), (3, 76), (8, 80), (13, 76))),
            (((0, 76), (4, 80), (7, 83), (11, 80)), ((0, 73), (5, 76), (10, 80), (14, 83)),
             ((0, 80), (4, 83), (8, 85), (12, 80)), ((0, 76), (3, 73), (8, 71), (13, 68))),
        ),
        ((0, 4, 8, 12), (0, 4, 7, 8, 12, 15)), (4, 12),
    ),
)

# Bass attacks in sixteenths. A and B share a harmony but have different grooves.
NEWS_BASS = {
    "Ignition": ((0, 2, 6, 10, 14), (0, 3, 7, 10, 13)),
    "Accelerate": ((0, 3, 6, 8, 10, 14), (0, 2, 5, 8, 11, 14)),
    "Momentum": ((0, 3, 7, 10, 12), (0, 5, 8, 10, 14)),
    "Quickcut": ((0, 3, 6, 10, 13, 15), (0, 2, 6, 9, 12, 14)),
}
ENERGETIC_NEWS_STEMS = frozenset(NEWS_BASS)


def mastering_filter(score: Score) -> str:
    if score.stem in ENERGETIC_NEWS_STEMS:
        # Keep the groove audible on small speakers and leave room for codec peaks.
        return (
            "highpass=f=34,equalizer=f=345:t=o:w=2.1:g=2.6,"
            "alimiter=limit=0.75:level=false:attack=5:release=50:latency=1,volume=0.78"
        )
    return "loudnorm=I=-11:TP=-1.7:LRA=7"


def timeline(seconds: float) -> np.ndarray:
    return np.arange(round(seconds * RATE)) / RATE


def note(pitch: int, length: float, voice: str) -> np.ndarray:
    """A small bank of original oscillators with independent articulation."""
    release = {
        "pad": 0.28, "bass": 0.045, "news_bass": 0.045, "muted": 0.075, "brass": 0.12,
        "supersaw": 0.16, "pulse": 0.11, "softpluck": 0.19,
    }.get(voice, 0.33)
    t = timeline(length + release)
    phase = TAU * 440 * 2 ** ((pitch - 69) / 12) * t
    attack = 0.004
    if voice == "pad":
        attack = 0.082
        wave = np.sin(phase * 0.998) + 0.69 * np.sin(phase * 1.002)
        wave += 0.35 * np.sin(phase * 2.003) + 0.12 * np.sin(phase * 3)
    elif voice in {"bass", "news_bass"}:
        attack = 0.009
        wave = np.sin(phase) + 0.38 * np.sin(phase * 2) + 0.17 * np.sin(phase * 3)
        if voice == "news_bass":
            wave += (0.45 * np.sin(phase * 3) + 0.28 * np.sin(phase * 5)) * np.exp(-7 * t)
        wave = np.tanh(wave * 1.18) * (0.72 + 0.28 * np.exp(-6 * t))
    elif voice == "brass":
        attack = 0.018
        wave = np.sin(phase) + 0.55 * np.sin(phase * 1.005)
        for partial in range(2, 10):
            wave += np.sin(partial * phase) * np.exp(-partial * t * 1.8) / partial
        wave *= 0.59 * np.exp(-1.6 * t)
    elif voice == "felt":
        wave = np.sin(phase) + 0.47 * np.sin(phase * 2.001) + 0.2 * np.sin(phase * 3.005)
        wave += 0.21 * np.sin(phase * 5.013) * np.exp(-12 * t)
        wave *= np.exp(-2.7 * t)
    elif voice == "glass":
        wave = np.sin(phase + 1.05 * np.exp(-12 * t) * np.sin(3.008 * phase))
        wave += 0.24 * np.sin(phase * 4.017) * np.exp(-9 * t)
        wave *= np.exp(-3.9 * t)
    elif voice == "keys":
        wave = np.sin(phase + 1.42 * np.exp(-5 * t) * np.sin(phase))
        wave += 0.25 * np.sin(phase * 2.006) * np.exp(-4 * t)
        wave *= (0.93 + 0.07 * np.cos(TAU * 4.7 * t)) * np.exp(-2.3 * t)
    elif voice == "bell":
        modulation = 1.25 * np.exp(-4.8 * t) * np.sin(phase * 2.76)
        wave = np.sin(phase + modulation)
        wave += 0.34 * np.sin(phase * 2.41) * np.exp(-3.1 * t)
        wave += 0.12 * np.sin(phase * 4.13) * np.exp(-7.0 * t)
        wave *= np.exp(-1.8 * t)
    elif voice == "pulse":
        wave = np.sin(phase) + 0.46 * np.sin(phase * 2.002)
        wave += 0.17 * np.sin(phase * 3.006) + 0.08 * np.sin(phase * 5.01)
        wave *= np.exp(-1.45 * t)
    elif voice == "supersaw":
        wave = np.zeros_like(phase)
        detunes = (-0.010, -0.0065, -0.003, 0.003, 0.0065, 0.010)
        for detune in detunes:
            voice_phase = phase * (1 + detune)
            for partial in range(1, 15):
                if 440 * 2 ** ((pitch - 69) / 12) * (1 + detune) * partial >= RATE * 0.46:
                    break
                wave += np.sin(voice_phase * partial) / partial ** 1.18
        wave /= len(detunes)
        wave *= (0.82 + 0.18 * np.sin(TAU * 0.31 * t)) * np.exp(-0.9 * t)
    elif voice == "softpluck":
        wave = np.sin(phase) + 0.34 * np.sin(phase * 2.001)
        wave += 0.12 * np.sin(phase * 3.006) + 0.04 * np.sin(phase * 5.012)
        wave *= np.exp(-2.5 * t)
    else:
        # A progressively closing filter along each plucked string.
        wave = np.sin(phase)
        for partial in range(2, 12):
            wave += 1.3 * np.sin(partial * phase) * np.exp(-partial * t * 3) / partial
        wave *= np.exp((-9 if voice == "muted" else -4.1) * t)
    envelope = np.minimum(t / attack, 1) * np.clip((length + release - t) / release, 0, 1) ** 2
    return wave * envelope


def percussion(rng: np.random.Generator) -> dict[str, np.ndarray]:
    """Swept membrane, layered noise snare, dry rim, and filtered metal."""
    t = timeline(0.39)
    noise = rng.normal(size=t.size)
    air = np.diff(noise, prepend=0)
    body = np.convolve(noise, np.ones(8) / 3, mode="same")
    kick = np.sin(TAU * (49 * t + 2.2 * (1 - np.exp(-57 * t)))) * np.exp(-13 * t)
    kick += 0.11 * air * np.exp(-270 * t)
    clap = 0.32 * np.sin(TAU * 192 * t) * np.exp(-39 * t)
    for lag in (0, 0.011, 0.021):
        clap += 0.21 * (body + 0.64 * noise) * np.where(t >= lag, np.exp(-27 * (t - lag)), 0)
    rim = np.sin(TAU * 494 * t) + 0.8 * np.sin(TAU * 1326 * t)
    rim = (0.36 * rim + 0.37 * noise) * np.exp(-71 * t)
    hat = 0.32 * air + 0.12 * np.sin(TAU * 8237 * t)
    return {
        "kick": kick, "snare": clap, "rim": rim,
        "hat": hat * np.exp(-76 * t), "open": hat * np.exp(-22 * t),
        "snap": (np.sin(TAU * 1380 * t) + 0.5 * air) * np.exp(-150 * t),
        "wash": (0.75 * hat + 0.16 * noise) * np.exp(-9 * t),
    }


def play(bus: np.ndarray, start: float, sound: np.ndarray, gain: float, pan: float = 0) -> None:
    """Place a note on a circular tape, including releases across the loop seam."""
    pos = round(start * RATE) % len(bus)
    angle = (1 + pan) * np.pi / 4
    stereo = sound[:, None] * gain * np.array([np.cos(angle), np.sin(angle)])
    count = min(len(bus) - pos, len(sound))
    bus[pos:pos + count] += stereo[:count]
    if count < len(sound):
        bus[:len(sound) - count] += stereo[count:]


def news_accents(rhythm: np.ndarray, kit: dict[str, np.ndarray], bar: int, step: float) -> None:
    """Punch in immediately, then lead into each four-bar phrase with a pickup."""
    start = bar * 16 * step
    if bar % 4 == 0:
        play(rhythm, start, kit["wash"], 0.19, 0.32)
    if bar % 4 == 3:
        end = start + 16 * step
        play(rhythm, end - len(kit["wash"]) / RATE, kit["wash"][::-1], 0.12, -0.32)
        for tick, strength in ((12, 0.18), (14, 0.22), (15, 0.28)):
            play(rhythm, start + tick * step, kit["snare"], strength, 0.12 * (tick - 14))
    elif bar >= 4:
        # Short ghost notes on the last offbeat; keep the opening phrase clear.
        play(rhythm, start + 11 * step, kit["rim"], 0.13, -0.24)
        play(rhythm, start + 15 * step, kit["hat"], 0.12, 0.24)


def render(score: Score, version: int) -> np.ndarray:
    bpm = score.bpm[version]
    bars = 8 if bpm <= 96 else 12
    step = 60 / bpm / 4
    rng = np.random.default_rng(bpm * 100 + SCORES.index(score) * 2 + version)
    kit = percussion(rng)
    bed = np.zeros((round(bars * 16 * step * RATE), 2))
    leads = np.zeros_like(bed)
    rhythm = np.zeros_like(bed)
    dark = score.stem in {"Undercurrent", "Alert"}
    warm = score.stem in {"Closeup", "Spotlight"}
    bright = score.stem in ENERGETIC_NEWS_STEMS
    rim = dark or warm or score.stem in {"Prism", "Trace"}
    transpose = (0, -2)[version]
    for bar in range(bars):
        start = bar * 16 * step
        section = bar // 4
        # In the last phrase the alternate groove answers the opening hook.
        groove = 1 - version if bright and section == 2 else version
        kicks = score.kicks[groove]
        pickup = bright and bar % 4 == 3
        if pickup:
            kicks = tuple(tick for tick in kicks if tick < 12)
        root, *harmony = (pitch + transpose for pitch in score.chords[bar % 4])
        if root < 31:
            root += 12

        def at(tick: int) -> float:
            return start + (tick + score.swing * (tick % 2)) * step

        for i, pitch in enumerate(harmony):
            pad = note(pitch, step * 15.7, "pad")
            pad_gain = 0.051
            if dark:
                pad_gain = 0.067
            if bright:
                pad_gain = 0.037
            play(bed, start, pad, pad_gain, (-0.55, 0.38, -0.24, 0.64)[i])

        # An upbeat chord answer opens the second phrase. Stagger the keys slightly.
        stabs = (2, 10) if groove else (6, 14)
        if dark:
            stabs = (6,)
        if bright and bar % 4 == 0:
            stabs = (0, *stabs)
        chord_voice = "keys" if warm else "muted"
        if bright and score.stem in {"Ignition", "Quickcut"}:
            chord_voice = "brass"
        for tick in stabs:
            for i, pitch in enumerate(harmony[1:]):
                key = note(pitch, step * 2, chord_voice)
                play(leads, at(tick) + 0.009 * i, key, 0.08 if section == 1 else 0.054, 0.35 - i * 0.36)

        # The bass anticipates chord changes differently in each arrangement.
        bass = (0, 6, 10, 14) if version else (0, 5, 8, 11)
        if bright:
            bass = NEWS_BASS[score.stem][groove]
            if pickup:
                bass = tuple(tick for tick in bass if tick < 12)
        if dark:
            bass = (0, 10) if version else (0, 7, 12)
        for index, tick in enumerate(bass):
            length = (bass + (12 if pickup else 16,))[index + 1] - tick
            octave = 12 if index == 2 and not dark and (version or bar % 2) else 0
            sustain = step * length * (0.55 if bright else 0.76)
            line = note(root + octave, sustain, "news_bass" if bright else "bass")
            bass_gain = 0.21
            if warm:
                bass_gain = 0.19
            if bright:
                bass_gain = 0.30
            # Let the kick speak before the bass arrives on shared attacks.
            onset = at(tick) + (0.042 if bright and tick in kicks else 0.009)
            play(rhythm, onset, line, bass_gain)
            if bright:
                sub_line = note(root - 12, sustain, "bass")
                play(rhythm, onset, sub_line, 0.12)

        # Leave space for reading, then introduce a variation at bars five and nine.
        phrase = score.melodies[version if section != 1 else 1 - version][bar % 4]
        voice = score.instruments[version]
        for index, (tick, pitch) in enumerate(phrase):
            if (section == 2 and index == 1 and not bright) or (pickup and tick >= 12):
                continue
            next_tick = phrase[index + 1][0] if index + 1 < len(phrase) else 16
            length = min(next_tick - tick, 5) * step * (0.62 if bright else 0.84)
            sound = note(pitch + transpose, length, voice)
            if bright:
                strength = 0.225 if index == 0 else 0.165
            else:
                strength = 0.224 if index == 0 else 0.185
            play(leads, at(tick), sound, strength, 0.10 * (-1) ** index)
        if section == 1 or (bright and section == 2) or score.stem in {"Prism", "Trace"}:
            for i, tick in enumerate((2, 5, 9, 14)):
                response = note(harmony[(i + bar) % 4] + 12, step, "glass" if version else "pluck")
                play(leads, at(tick), response, 0.060 if bright else 0.050, 0.51 * (-1) ** i)

        if bright:
            news_accents(rhythm, kit, bar, step)
        for tick in kicks:
            kick_gain = 0.44
            if dark or warm:
                kick_gain = 0.35
            if bright:
                kick_gain = 0.72 if tick == 0 else 0.63
                play(rhythm, at(tick), kit["snap"], 0.19)
            play(rhythm, at(tick), kit["kick"], kick_gain)
        for tick in score.backbeat:
            if pickup and tick >= 12:
                continue
            backbeat_gain = 0.32 if rim else 0.35
            if bright:
                backbeat_gain = 0.50
            play(rhythm, at(tick) + 0.006, kit["rim" if rim else "snare"], backbeat_gain)
        hats = (2, 6, 10, 14) if dark else range(0, 16, 2)
        for tick in hats:
            accent, offbeat = 0.082, 0.15
            if bright:
                accent, offbeat = 0.115, 0.225
            velocity = (accent if tick % 4 == 0 else offbeat) * rng.uniform(0.83, 1.08)
            sample = "open" if tick == 14 and bar % 2 and not dark else "hat"
            play(rhythm, at(tick) + rng.uniform(0, 0.007), kit[sample], velocity, (-1) ** (tick // 2) * 0.24)
        if bar % 4 == 3 and not dark and not bright:
            for tick in (11, 13, 15):
                play(rhythm, at(tick), kit["rim"], 0.1 + 0.012 * (tick - 11), -0.18)

    # Beat-synced stereo echoes and a short diffuse space. Bass and kick stay dry.
    for ticks, level in ((3, 0.19), (6, 0.085), (9, 0.036)):
        bed += level * np.roll(leads[:, ::-1], round(step * RATE * ticks), axis=0)
    for delay in rng.uniform(0.015, 0.23, 16):
        bed += 0.078 * np.exp(-11 * delay) * np.roll(leads[:, ::-1], round(delay * RATE), axis=0)
    pulse = np.arange(len(bed)) / (step * RATE) % 4
    bed *= (1 - (0.34 if bright else 0.15) * np.exp(-pulse * 1.8))[:, None]
    mix_drive = 2.05 if bright else 1.95
    mix = np.tanh(mix_drive * (bed + leads + rhythm))
    if bright:
        section_length = 4 * 16 * step
        time = np.arange(len(mix)) / RATE
        progression = np.interp(
            time,
            (0, section_length, section_length * 2, len(mix) / RATE),
            (0.78, 0.93, 1.30, 1.42),
        )
        mix *= progression[:, None]
    # Keep codec boundary transients small even on players without gapless support.
    ramp = np.linspace(0, 1, round(0.003 * RATE))[:, None]
    mix[:len(ramp)] *= ramp
    mix[-len(ramp):] *= ramp[::-1]
    return mix


def encode(score: Score, version: int, output_dir: Path) -> None:
    name = f"AINews-{score.stem}" + ("-B" if version else "")
    target = output_dir / f"{name}.mp3"
    audio = render(score, version)
    subprocess.run(
        [
            get_ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y",
            "-f", "f32le", "-ar", str(RATE), "-ac", "2", "-i", "pipe:0",
            "-af", mastering_filter(score), "-ar", str(RATE),
            "-c:a", "libmp3lame", "-b:a", "192k", "-metadata", "artist=AINews",
            "-metadata", f"title={name}", "-metadata", f"TBPM={score.bpm[version]}", str(target),
        ],
        input=audio.astype("<f4").tobytes(),
        check=True,
    )
    print(f"{target.name}  {len(audio) / RATE:.2f}s  {score.bpm[version]} BPM", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=ROOT / "static" / "music")
    destination = parser.parse_args().output_dir
    destination.mkdir(parents=True, exist_ok=True)
    for piece in SCORES:
        for arrangement in (0, 1):
            encode(piece, arrangement, destination)
