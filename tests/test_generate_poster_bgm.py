import json
import subprocess

import numpy as np
import pytest
from imageio_ffmpeg import get_ffmpeg_exe

from scripts import generate_poster_bgm


def test_news_score_arrangements_use_brisk_tempo():
    scores = {score.stem: score for score in generate_poster_bgm.SCORES}

    for stem in generate_poster_bgm.ENERGETIC_NEWS_STEMS:
        assert min(scores[stem].bpm) >= 120
        assert max(scores[stem].bpm) >= 126


def test_non_news_arrangements_keep_the_balanced_mastering_target():
    score = next(score for score in generate_poster_bgm.SCORES if score.stem == "Prism")

    assert generate_poster_bgm.mastering_filter(score) == (
        "loudnorm=I=-11:TP=-1.7:LRA=7"
    )


def test_energetic_news_arrangement_builds_across_its_three_sections():
    score = next(score for score in generate_poster_bgm.SCORES if score.stem == "Ignition")
    audio = generate_poster_bgm.render(score, 0)
    section_seconds = 16 * 60 / score.bpm[0]
    section_levels = []

    for section in range(3):
        start = round(section * section_seconds * generate_poster_bgm.RATE)
        end = min(len(audio), round((section + 1) * section_seconds * generate_poster_bgm.RATE))
        samples = audio[start:end]
        section_levels.append(float((samples * samples).mean() ** 0.5))

    assert section_levels[0] < section_levels[1] < section_levels[2]
    assert section_levels[2] / section_levels[0] >= 1.6


def test_energetic_news_arrangement_adds_low_end_like_the_reference_beds():
    score = next(score for score in generate_poster_bgm.SCORES if score.stem == "Ignition")
    audio = generate_poster_bgm.render(score, 0).mean(axis=1)[::4]
    window_size = 2048
    frames = np.lib.stride_tricks.sliding_window_view(audio, window_size)[::1024]
    spectrum = np.abs(np.fft.rfft(frames * np.hanning(window_size), axis=1)) ** 2
    frequencies = np.fft.rfftfreq(window_size, 1 / 11025)
    bass_share = spectrum[:, frequencies < 160].sum() / spectrum.sum()

    assert bass_share >= 0.65


@pytest.mark.parametrize("stem", sorted(generate_poster_bgm.ENERGETIC_NEWS_STEMS))
@pytest.mark.parametrize("version", [0, 1])
def test_shipped_news_music_has_rhythmic_contrast_and_a_distinct_final_phrase(stem, version):
    score = next(score for score in generate_poster_bgm.SCORES if score.stem == stem)
    suffix = "-B" if version else ""
    path = generate_poster_bgm.ROOT / "static" / "music" / f"AINews-{stem}{suffix}.mp3"
    pcm = subprocess.check_output([
        get_ffmpeg_exe(), "-v", "error", "-i", str(path),
        "-ar", "22050", "-ac", "1", "-f", "f32le", "pipe:1",
    ])
    samples = np.frombuffer(pcm, dtype="<f4")
    assert abs(len(samples) / 22050 - 48 * 60 / score.bpm[version]) < 0.005

    # Compare the rhythm independently of any change in overall volume.
    pulses = np.array([np.sqrt(np.mean(x**2)) for x in np.array_split(samples, 12 * 16)])
    first, _, last = pulses.reshape(3, 64)
    assert np.corrcoef(first, last)[0, 1] < 0.8
    levels = [np.sqrt(np.mean(x**2)) for x in np.array_split(samples, 12 * 64)]
    quiet, loud = np.percentile(levels, [10, 90])
    assert 20 * np.log10(loud / quiet) >= 6.5

    # Check the encoded track, including intersample peaks introduced by MP3.
    result = subprocess.run([
        get_ffmpeg_exe(), "-hide_banner", "-nostats", "-i", str(path),
        "-af", "loudnorm=I=-16:TP=-1.5:LRA=7:print_format=json", "-f", "null", "-",
    ], check=True, capture_output=True, encoding="utf-8", errors="replace")
    stats = json.loads(result.stderr[result.stderr.rindex("{"):result.stderr.rindex("}") + 1])
    assert float(stats["input_tp"]) <= -1.5
    assert -13 <= float(stats["input_i"]) <= -10

    # An eight-second poster often plays through a phone speaker with limited
    # bass. Keep its first phrase audible after removing the lowest octave.
    opening_loudness = []
    for frequency_filter in ("anull", "highpass=f=175,lowpass=f=6500"):
        result = subprocess.run([
            get_ffmpeg_exe(), "-hide_banner", "-nostats", "-t", "8", "-i", str(path),
            "-af", f"{frequency_filter},ebur128=framelog=verbose", "-f", "null", "-",
        ], check=True, capture_output=True, encoding="utf-8", errors="replace")
        opening_loudness.append(float(result.stderr.rsplit("I:", 1)[1].split("LUFS", 1)[0]))
    assert opening_loudness[0] - opening_loudness[1] <= 4
