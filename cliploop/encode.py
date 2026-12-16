"""Turns a video (or part of it) into an animated GIF, animated WebP or animated PNG."""
import math
import os
import shutil
import subprocess
import tempfile
import threading
from dataclasses import dataclass, replace

from . import ff

FORMATS = {"gif": "GIF (works everywhere)", "webp": "WebP (smaller, better colours)", "apng": "APNG (lossless PNG animation)"}
DITHERS = {"bayer": "Ordered (small files)", "sierra": "Smooth (best looking)", "floyd": "Floyd-Steinberg", "none": "None (flat colours)"}
MODES = {"normal": "Normal", "reverse": "Backwards", "boomerang": "Boomerang (forwards, then back)"}
MIN_WIDTH = 48


@dataclass
class Options:
    fmt: str = "gif"
    start: float = 0.0
    end: float = None                 # None = to the end of the video
    crop: tuple = None                # (x, y, w, h) in the pixels of the picture as shown
    width: int = 480                  # output width in pixels; None = as in the video
    fps: float = 15
    speed: float = 1.0
    mode: str = "normal"
    loops: int = 0                    # 0 = forever, 1 = once, N = N times
    colors: int = 256                 # GIF
    dither: str = "bayer"             # GIF
    quality: int = 75                 # WebP (0-100)
    lossless: bool = False            # WebP
    max_mb: float = None              # keep under this size (None = no limit)


@dataclass
class Result:
    path: str
    size: int
    width: int
    fps: float
    attempts: int = 1
    note: str = ""


# ---------------------------------------------------------------- building the FFmpeg command
def clip_range(o, info):
    start = max(0.0, o.start or 0.0)
    end = info.duration if (o.end is None or o.end <= 0) else min(o.end, info.duration or o.end)
    if info.duration and end > info.duration:
        end = info.duration
    return start, max(0.05, end - start)


def out_width(o, info):
    """The width the result will really have (even number, never bigger than the picture)."""
    src = o.crop[2] if o.crop else info.width
    w = min(o.width or src, src)
    return max(2, int(w) // 2 * 2)


def out_seconds(o, info):
    _s, length = clip_range(o, info)
    t = length / max(o.speed, 0.01)
    return t * (2 if o.mode == "boomerang" else 1)


def _graph(o, info, label):
    parts = []
    if o.crop:
        x, y, w, h = (int(round(v)) for v in o.crop)
        w, h = max(2, w // 2 * 2), max(2, h // 2 * 2)
        x, y = max(0, min(x, info.width - w)), max(0, min(y, info.height - h))
        parts.append(f"crop={w}:{h}:{x}:{y}")
    if abs(o.speed - 1.0) > 1e-6:
        parts.append(f"setpts=PTS/{o.speed:.4f}")
    parts.append(f"fps={o.fps:g}")
    parts.append(f"scale={out_width(o, info)}:-2:flags=lanczos")
    chain = ",".join(parts)
    if o.mode == "normal":
        return f"[0:v]{chain}[{label}]"
    if o.mode == "reverse":
        return f"[0:v]{chain},reverse[{label}]"
    # boomerang: forwards, then backwards; the first and last picture are not shown twice, so the loop has no stutter
    return (f"[0:v]{chain},split[a][b];[a]trim=start_frame=1,setpts=PTS-STARTPTS[f];"
            f"[b]reverse,trim=start_frame=1,setpts=PTS-STARTPTS[r];[f][r]concat=n=2:v=1:a=0[{label}]")


def _input(o, info, src):
    start, length = clip_range(o, info)
    args = []
    if start > 0:
        args += ["-ss", f"{start:.3f}"]
    args += ["-t", f"{length:.3f}", "-i", src]
    return args


def _loop_args(o):
    if o.fmt == "gif":
        return ["-loop", "0" if o.loops == 0 else ("-1" if o.loops == 1 else str(o.loops - 1))]
    if o.fmt == "webp":
        return ["-loop", str(o.loops)]
    return ["-plays", str(o.loops)]


def build_commands(o, info, src, out, palette):
    """The FFmpeg command line(s) (a list of argument lists): two for GIF (palette, then picture), one for the others."""
    base = [ff.ffmpeg_exe(), "-hide_banner", "-loglevel", "error", "-nostdin", "-y", "-progress", "pipe:1", "-nostats"]
    if o.fmt == "gif":
        colors = max(2, min(256, int(o.colors)))
        pass1 = base + _input(o, info, src) + ["-an", "-sn", "-filter_complex",
                f"{_graph(o, info, 'g')};[g]palettegen=max_colors={colors}:stats_mode=diff[p]", "-map", "[p]", "-frames:v", "1", "-update", "1", palette]
        dither = {"bayer": "dither=bayer:bayer_scale=3", "sierra": "dither=sierra2_4a", "floyd": "dither=floyd_steinberg",
                  "none": "dither=none"}.get(o.dither, "dither=bayer:bayer_scale=3")
        pass2 = base + _input(o, info, src) + ["-i", palette, "-an", "-sn", "-filter_complex",
                f"{_graph(o, info, 'g')};[g][1:v]paletteuse={dither}:diff_mode=rectangle[o]", "-map", "[o]"] + _loop_args(o) + ["-f", "gif", out]
        return [pass1, pass2]
    codec = "libwebp_anim" if ff.has_encoder("libwebp_anim") else "libwebp"
    if o.fmt == "webp":
        enc = ["-c:v", codec, "-lossless", "1" if o.lossless else "0", "-quality", str(int(o.quality)), "-compression_level", "4",
               "-pix_fmt", "yuva420p" if not o.lossless else "bgra"] + _loop_args(o) + ["-f", "webp", out]
    else:
        enc = ["-c:v", "apng", "-pred", "mixed"] + _loop_args(o) + ["-f", "apng", out]
    return [base + _input(o, info, src) + ["-an", "-sn", "-filter_complex", f"{_graph(o, info, 'g')}", "-map", "[g]"] + enc]


# ---------------------------------------------------------------- running it
def _run(cmd, expected, base, span, progress, cancelled):
    """Runs one FFmpeg command. progress(fraction 0..1) gets base + span * how far it is."""
    err = tempfile.TemporaryFile()
    flags = {"creationflags": 0x08000000} if os.name == "nt" else {}
    p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=err, **flags)
    stop = threading.Event()

    def watcher():                                              # stops FFmpeg soon after "cancel" is pressed
        while not stop.wait(0.15):
            if cancelled():
                p.kill()
                return
    threading.Thread(target=watcher, daemon=True).start()
    try:
        for raw in p.stdout:
            line = raw.decode("utf-8", "replace").strip()
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    t = int(line.split("=")[1]) / 1_000_000
                except ValueError:
                    continue
                if progress and expected > 0:
                    progress(min(1.0, base + span * min(1.0, max(0.0, t) / expected)))
        p.wait()
    finally:
        stop.set()
        if p.poll() is None:
            p.kill()
    if cancelled():
        err.close()
        raise ff.Cancelled()
    if p.returncode != 0:
        err.seek(0)
        msg = err.read().decode("utf-8", "replace").strip().splitlines()
        err.close()
        raise ff.VideoError("FFmpeg could not make the picture: " + (msg[-1] if msg else f"error {p.returncode}"))
    err.close()


def render(o, info, src, out, progress=None, cancelled=lambda: False):
    """Makes ONE file with exactly these options. Returns its size in bytes."""
    tmp = tempfile.mkdtemp(prefix="cliploop_")
    try:
        palette = os.path.join(tmp, "palette.png")
        tmp_out = os.path.join(tmp, "out." + o.fmt)
        cmds = build_commands(o, info, src, tmp_out, palette)
        exp = out_seconds(o, info)
        n = len(cmds)
        for i, cmd in enumerate(cmds):
            _run(cmd, exp, i / n, 1.0 / n, progress, cancelled)
        if not os.path.exists(tmp_out) or os.path.getsize(tmp_out) == 0:
            raise ff.VideoError("The result is empty. Is the chosen part of the video too short?")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        shutil.move(tmp_out, out)
        return os.path.getsize(out)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def unique_path(folder, stem, ext):
    p = os.path.join(folder, f"{stem}.{ext}")
    n = 2
    while os.path.exists(p):
        p = os.path.join(folder, f"{stem} ({n}).{ext}")
        n += 1
    return p


def _shrink(o, info, size, target):
    """Smaller settings for the next try: size drops with the picture area, so scale the width by the square root."""
    cur = out_width(o, info)
    nw = int(cur * math.sqrt(target / max(size, 1)) * 0.93)
    nw = max(MIN_WIDTH, nw // 2 * 2)
    n = replace(o, width=nw)
    if nw >= cur or nw == MIN_WIDTH:                            # cannot shrink the picture more: use fewer frames / colours
        n = replace(n, fps=max(5, round(o.fps * 0.75)), colors=max(32, int(o.colors * 0.75)), quality=max(20, o.quality - 15))
    return n


def make(src, out_folder, o, info=None, name=None, progress=None, cancelled=lambda: False):
    """The whole job: makes the file (never overwriting one that exists). With a size limit it tries smaller settings until it fits."""
    info = info or ff.probe(src)
    stem = name or os.path.splitext(os.path.basename(src))[0]
    out = unique_path(out_folder, stem, o.fmt)
    limit = int(o.max_mb * 1024 * 1024) if o.max_mb else None
    cur, attempts, note = o, 1, ""
    best = None
    for attempt in range(1, 7 if limit else 2):
        attempts = attempt
        part = (lambda f: progress((attempt - 1 + f) / (6 if limit else 1))) if (progress and limit) else progress
        size = render(cur, info, src, out, part, cancelled)
        best = (size, cur)
        if not limit or size <= limit:
            break
        if attempt < 6:
            cur = _shrink(cur, info, size, limit)
    size, used = best
    if limit and size > limit:
        note = f"Could not get under {o.max_mb:g} MB (smallest try: {size / 1048576:.1f} MB). Try a shorter part or a lower frame rate."
    elif limit and attempts > 1:
        note = f"Made smaller to fit: {out_width(used, info)} px wide, {used.fps:g} frames per second."
    if progress:
        progress(1.0)
    return Result(out, size, out_width(used, info), used.fps, attempts, note)


def estimate(src, o, info, sample=2.0, cancelled=lambda: False):
    """A guess of the finished size in bytes: makes a short sample from the middle of the chosen part and scales it up."""
    start, length = clip_range(o, info)
    s = min(sample, length)
    mid = start + (length - s) / 2
    so = replace(o, start=mid, end=mid + s, max_mb=None)
    tmp = tempfile.mkdtemp(prefix="cliploop_est_")
    try:
        out = os.path.join(tmp, "e." + o.fmt)
        size = render(so, info, src, out, None, cancelled)
        return int(size * (length / s))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def human(n):
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else (f"{n:.1f} {unit}" if n < 100 else f"{n:.0f} {unit}")
        n /= 1024
    return str(n)
