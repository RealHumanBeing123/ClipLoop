"""Command line:
    python -m cliploop make clip.mp4 [more.mp4] [-o FOLDER] [-f gif|webp|apng] [--start S] [--end E] [--width W] [--fps F]
                            [--speed X] [--mode normal|reverse|boomerang] [--loops N] [--colors N] [--dither bayer|sierra|floyd|none]
                            [--quality Q] [--lossless] [--max-mb M] [--crop X,Y,W,H]
    python -m cliploop info clip.mp4
"""
import argparse
import os
import sys

from . import encode, ff


def _crop(s):
    try:
        v = tuple(int(x) for x in s.split(","))
        if len(v) != 4 or v[2] < 2 or v[3] < 2:
            raise ValueError
        return v
    except ValueError:
        raise argparse.ArgumentTypeError("use --crop X,Y,WIDTH,HEIGHT (in pixels), for example --crop 100,50,400,400")


def main(argv=None):
    ap = argparse.ArgumentParser(prog="cliploop")
    sub = ap.add_subparsers(dest="cmd", required=True)
    m = sub.add_parser("make", help="make GIF / WebP / APNG from videos")
    m.add_argument("files", nargs="+")
    m.add_argument("-o", "--output", help="folder for the results (default: next to each video)")
    m.add_argument("-f", "--format", choices=list(encode.FORMATS), default="gif")
    m.add_argument("--start", type=float, default=0.0)
    m.add_argument("--end", type=float, default=None)
    m.add_argument("--width", type=int, default=480, help="0 = as in the video")
    m.add_argument("--fps", type=float, default=15)
    m.add_argument("--speed", type=float, default=1.0)
    m.add_argument("--mode", choices=list(encode.MODES), default="normal")
    m.add_argument("--loops", type=int, default=0, help="0 = forever, 1 = once, N = N times")
    m.add_argument("--colors", type=int, default=256)
    m.add_argument("--dither", choices=list(encode.DITHERS), default="bayer")
    m.add_argument("--quality", type=int, default=75)
    m.add_argument("--lossless", action="store_true")
    m.add_argument("--max-mb", type=float, default=None)
    m.add_argument("--crop", type=_crop, default=None)
    i = sub.add_parser("info", help="show what is inside a video")
    i.add_argument("file")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "info":
            v = ff.probe(a.file)
            print(f"{os.path.basename(a.file)}: {v.width}x{v.height}, {v.fps:g} fps, {v.duration:.2f} s" + (", with sound" if v.has_audio else ""))
            return 0
        code = 0
        for f in a.files:
            try:
                info = ff.probe(f)
                o = encode.Options(fmt=a.format, start=a.start, end=a.end, crop=a.crop, width=a.width or None, fps=a.fps, speed=a.speed,
                                   mode=a.mode, loops=a.loops, colors=a.colors, dither=a.dither, quality=a.quality, lossless=a.lossless,
                                   max_mb=a.max_mb)
                folder = a.output or os.path.dirname(os.path.abspath(f))
                last = [-1]

                def prog(v):
                    pct = int(v * 100)
                    if pct != last[0] and sys.stderr.isatty():
                        last[0] = pct
                        print(f"\r{os.path.basename(f)}: {pct}%", end="", file=sys.stderr, flush=True)
                r = encode.make(f, folder, o, info, progress=prog)
                if sys.stderr.isatty():
                    print("\r" + " " * 60 + "\r", end="", file=sys.stderr)
                print(f"Saved {r.path} ({encode.human(r.size)}, {r.width} px wide)")
                if r.note:
                    print("Note:", r.note)
            except ff.VideoError as e:
                print(f"{f}: {e}", file=sys.stderr)
                code = 1
        return code
    except ff.VideoError as e:
        print("Error:", e, file=sys.stderr)
        return 2
