"""Real FFmpeg regressions for silence checks, using non-musical test samples."""
import random
import struct
import subprocess
import wave

import pytest

from services.premium_video.qa import _production_silence
from src.utils.ffmpeg_bin import find_ffmpeg_exe, resolve_ffmpeg_exe

pytestmark = pytest.mark.skipif(not find_ffmpeg_exe(), reason="requires FFmpeg")


@pytest.mark.parametrize("amplitude,silent", [(0, True), (40, True), (6000, False)])
def test_classifies_the_full_track_including_normal_pauses(tmp_path, amplitude, silent):
    rng = random.Random(42)
    path = tmp_path / "停顿.wav"
    samples = [rng.randint(-amplitude, amplitude) for _ in range(8000)]
    with wave.open(str(path), "wb") as wav:
        wav.setparams((1, 2, 16000, 0, "NONE", ""))
        speech = struct.pack("<8000h", *samples)
        wav.writeframes(speech + bytes(32000) + speech)
    assert _production_silence(str(path)) is silent


def test_missing_audio_stream_is_silent(tmp_path):
    path = tmp_path / "no-audio.mp4"
    subprocess.run([resolve_ffmpeg_exe(), "-v", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=48x48:d=1", "-an", "-c:v", "libx264", str(path)], check=True)
    assert _production_silence(str(path))
