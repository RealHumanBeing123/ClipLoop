"""Talking to FFmpeg: find it, look inside a video, grab a picture from it.
FFmpeg does the heavy lifting (decoding every kind of video, rotating phone videos, scaling, making the GIF palette).
The `imageio-ffmpeg` package (installed by requirements.txt) carries its own copy, so nothing else has to be installed."""
import io
import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from functools import lru_cache

from PIL import Image

VIDEO_EXTS = {".mp4", ".mkv", ".mov", ".avi", ".webm", ".m4v", ".wmv", ".flv", ".mpg", ".mpeg", ".ts", ".m2ts", ".mts",
              ".3gp", ".ogv", ".gif", ".apng", ".webp"}


class VideoError(Exception):
    """A problem with the file or with FFmpeg, written so that it can be shown to the person."""


class Cancelled(Exception):
    pass


def is_video(path) -> bool:
    return os.path.splitext(str(path))[1].lower() in VIDEO_EXTS


@lru_cache(maxsize=1)
def ffmpeg_exe() -> str:
    env = os.environ.get("CLIPLOOP_FFMPEG")
    if env and os.path.exists(env):
        return env
    try:
        import imageio_ffmpeg
        exe = imageio_ffmpeg.get_ffmpeg_exe()
        if exe and os.path.exists(exe):
            return exe
    except Exception:
        pass
    found = shutil.which("ffmpeg")
    if found:
        return found
    raise VideoError("FFmpeg was not found. Run install_and_run.bat again (it installs it), or install FFmpeg yourself.")


def _flags():
    return {"creationflags": 0x08000000} if sys.platform.startswith("win") else {}     # no black console window on Windows


def run_text(args, timeout=120):
    """Runs ffmpeg and returns (returncode, stderr text)."""
    p = subprocess.run([ffmpeg_exe(), "-hide_banner", *args], capture_output=True, timeout=timeout, **_flags())
    return p.returncode, p.stderr.decode("utf-8", "replace")


@lru_cache(maxsize=1)
def encoders() -> str:
    try:
        p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-encoders"], capture_output=True, timeout=60, **_flags())
        return p.stdout.decode("utf-8", "replace")
    except Exception:
        return ""


def has_encoder(name) -> bool:
    return re.search(rf"\s{re.escape(name)}\s", encoders()) is not None


@dataclass
class VideoInfo:
    path: str = ""
    duration: float = 0.0      # seconds
    width: int = 0             # as shown (after rotation)
    height: int = 0
    fps: float = 0.0
    has_audio: bool = False


def _secs(h, m, s):
    return int(h) * 3600 + int(m) * 60 + float(s)


def probe(path) -> VideoInfo:
    path = str(path)
    if not os.path.exists(path):
        raise VideoError(f"File not found: {path}")
    code, err = run_text(["-i", path])
    if "Invalid data found" in err or "moov atom not found" in err:
        raise VideoError("This file is damaged or is not a video that FFmpeg can read.")
    vline = next((ln for ln in err.splitlines() if re.search(r"Stream #\d+:\d+.*: Video:", ln)), None)
    if vline is None:
        raise VideoError("There is no picture in this file (it may be audio only, or not a video).")
    info = VideoInfo(path=path, has_audio=bool(re.search(r"Stream #\d+:\d+.*: Audio:", err)))
    m = re.search(r"Duration:\s*(\d+):(\d+):([\d.]+)", err)
    if m:
        info.duration = _secs(*m.groups())
    sizes = re.findall(r"[\s,\[](\d{2,5})x(\d{2,5})[\s,\[]", vline + " ")
    if sizes:
        info.width, info.height = (int(v) for v in sizes[0])
    m = re.search(r"([\d.]+)\s*fps", vline) or re.search(r"([\d.]+)\s*tbr", vline)
    if m:
        info.fps = float(m.group(1))
    rot = re.search(r"displaymatrix: rotation of (-?[\d.]+) degrees", err) or re.search(r"^\s*rotate\s*:\s*(-?\d+)", err, re.M)
    if rot and int(round(abs(float(rot.group(1))))) % 180 == 90:
        info.width, info.height = info.height, info.width
    if not info.duration:                              # some files do not say: let FFmpeg count
        code, err2 = run_text(["-i", path, "-an", "-f", "null", "-"], timeout=600)
        t = re.findall(r"time=(\d+):(\d+):([\d.]+)", err2)
        if t:
            info.duration = _secs(*t[-1])
    if not (info.width and info.height):
        im = frame_at(path, 0)
        info.width, info.height = im.size
    return info


def frame_at(path, t=0.0, max_side=900) -> Image.Image:
    """One picture from the video at time t (seconds), already turned the right way up."""
    path = str(path)
    for tt in (max(0.0, t), max(0.0, t - 0.5), 0.0):
        vf = f"scale=w='min({max_side},iw)':h='min({max_side},ih)':force_original_aspect_ratio=decrease:flags=bilinear"
        p = subprocess.run([ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-ss", f"{tt:.3f}", "-i", path, "-frames:v", "1", "-an",
                            "-vf", vf, "-f", "image2pipe", "-c:v", "png", "-"], capture_output=True, timeout=120, **_flags())
        if p.returncode == 0 and p.stdout:
            im = Image.open(io.BytesIO(p.stdout))
            im.load()
            return im.convert("RGB")
    raise VideoError("Could not read a picture from this video.")
