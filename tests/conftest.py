import os
import subprocess

import pytest

from cliploop import ff


def _ffmpeg(*args):
    subprocess.run([ff.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-y", *args], check=True)


@pytest.fixture(scope="session")
def clips(tmp_path_factory):
    d = tmp_path_factory.mktemp("clips")
    out = {}
    # 4 seconds, 10 fps, 160x120; the red level rises with time (0 -> 255), so we can tell forwards from backwards
    out["ramp"] = str(d / "ramp.mp4")
    _ffmpeg("-f", "lavfi", "-i", "color=c=black:s=160x120:d=4:r=10,geq=r='255*T/4':g=40:b=40", "-pix_fmt", "yuv420p", out["ramp"])
    out["mov"] = str(d / "ramp.mov")
    _ffmpeg("-i", out["ramp"], "-c:v", "mpeg4", out["mov"])
    out["webm"] = str(d / "ramp.webm")
    _ffmpeg("-i", out["ramp"], "-c:v", "libvpx", "-b:v", "500k", out["webm"])
    # a busy, larger clip for size tests: 3 s, 320x240, 24 fps, with sound
    out["busy"] = str(d / "busy.mp4")
    _ffmpeg("-f", "lavfi", "-i", "testsrc2=s=320x240:d=3:r=24", "-f", "lavfi", "-i", "sine=d=3", "-pix_fmt", "yuv420p", "-shortest", out["busy"])
    # a phone video: stored 160x120 but flagged to be shown turned by 90 degrees
    out["rotated"] = str(d / "rot.mp4")
    _ffmpeg("-display_rotation", "90", "-i", out["ramp"], "-c", "copy", out["rotated"])
    out["audio"] = str(d / "a.mp3")
    _ffmpeg("-f", "lavfi", "-i", "sine=d=1", out["audio"])
    out["bad"] = str(d / "bad.mp4")
    with open(out["bad"], "wb") as f:
        f.write(b"this is not a video" * 50)
    return out
