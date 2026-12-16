import os

import pytest
from PIL import Image

from cliploop import encode, ff
from cliploop.encode import Options


def frames(path):
    im = Image.open(path)
    out = []
    for i in range(im.n_frames):
        im.seek(i)
        out.append(im.convert("RGB"))
    return im, out


def red(im):
    return im.getpixel((im.width // 2, im.height // 2))[0]


def test_probe(clips):
    i = ff.probe(clips["ramp"])
    assert (i.width, i.height) == (160, 120) and abs(i.duration - 4) < 0.2 and abs(i.fps - 10) < 0.5 and not i.has_audio
    b = ff.probe(clips["busy"])
    assert b.has_audio and (b.width, b.height) == (320, 240)
    for k in ("mov", "webm"):
        assert abs(ff.probe(clips[k]).duration - 4) < 0.3


def test_probe_rotation_and_preview(clips):
    i = ff.probe(clips["rotated"])
    assert (i.width, i.height) == (120, 160)
    assert ff.frame_at(clips["rotated"], 1).size[0] < ff.frame_at(clips["rotated"], 1).size[1]


def test_probe_errors(clips):
    with pytest.raises(ff.VideoError, match="no picture"):
        ff.probe(clips["audio"])
    with pytest.raises(ff.VideoError):
        ff.probe(clips["bad"])
    with pytest.raises(ff.VideoError, match="not found"):
        ff.probe("/nope/missing.mp4")


def test_frame_at(clips):
    a, b = ff.frame_at(clips["ramp"], 0.2), ff.frame_at(clips["ramp"], 3.5)
    assert red(b) > red(a) + 120
    assert max(ff.frame_at(clips["busy"], 1, max_side=100).size) <= 100
    assert ff.frame_at(clips["ramp"], 99).size == (160, 120)         # past the end: falls back to a real picture


@pytest.mark.parametrize("fmt", ["gif", "webp", "apng"])
def test_basic_formats(clips, tmp_path, fmt):
    info = ff.probe(clips["ramp"])
    r = encode.make(clips["ramp"], str(tmp_path), Options(fmt=fmt, width=80, fps=10), info)
    assert r.path.endswith("." + fmt) and r.size == os.path.getsize(r.path) > 100
    im, fr = frames(r.path)
    assert im.size == (80, 60)
    assert 38 <= len(fr) <= 42
    assert red(fr[-1]) > red(fr[0]) + 120


def test_trim_and_fps_and_speed(clips, tmp_path):
    info = ff.probe(clips["ramp"])
    _, fr = frames(encode.make(clips["ramp"], str(tmp_path), Options(start=1, end=3, width=80, fps=5), info, name="a").path)
    assert 9 <= len(fr) <= 11                                            # 2 s at 5 fps
    assert 45 < red(fr[0]) < 90 and 150 < red(fr[-1]) < 215             # it is the 1 s - 3 s part (red 64 -> 191)
    _, fast = frames(encode.make(clips["ramp"], str(tmp_path), Options(width=80, fps=10, speed=2), info, name="b").path)
    assert 18 <= len(fast) <= 22                                         # twice as fast = half the frames
    _, slow = frames(encode.make(clips["ramp"], str(tmp_path), Options(start=0, end=2, width=80, fps=10, speed=0.5), info, name="c").path)
    assert 38 <= len(slow) <= 42


def test_crop_and_width(clips, tmp_path):
    info = ff.probe(clips["ramp"])
    r = encode.make(clips["ramp"], str(tmp_path), Options(crop=(20, 10, 100, 100), width=50, fps=5), info, name="crop")
    assert Image.open(r.path).size == (50, 50)
    r = encode.make(clips["ramp"], str(tmp_path), Options(width=None, fps=5), info, name="orig")
    assert Image.open(r.path).size == (160, 120)
    r = encode.make(clips["ramp"], str(tmp_path), Options(width=1000, fps=5), info, name="big")      # never enlarged
    assert Image.open(r.path).size == (160, 120)
    r = encode.make(clips["ramp"], str(tmp_path), Options(crop=(150, 110, 100, 100), width=40, fps=5), info, name="edge")   # crop outside is pulled in
    assert Image.open(r.path).size[0] == 40


def test_reverse_and_boomerang(clips, tmp_path):
    info = ff.probe(clips["ramp"])
    _, rev = frames(encode.make(clips["ramp"], str(tmp_path), Options(width=80, fps=10, mode="reverse"), info, name="rev").path)
    assert red(rev[0]) > red(rev[-1]) + 120
    _, boom = frames(encode.make(clips["ramp"], str(tmp_path), Options(width=80, fps=10, mode="boomerang"), info, name="boom").path)
    assert 70 <= len(boom) <= 82
    reds = [red(f) for f in boom]
    peak = reds.index(max(reds))
    assert 30 <= peak <= 50 and reds[0] < 40 and reds[-1] < 60
    assert all(reds[i] <= reds[i + 1] + 8 for i in range(peak)) and all(reds[i] >= reds[i + 1] - 8 for i in range(peak, len(reds) - 1))


def test_loops(clips, tmp_path):
    info = ff.probe(clips["ramp"])
    for fmt, key in (("gif", "loop"), ("webp", "loop")):
        for loops, expect in ((0, 0), (1, None if fmt == "gif" else 1), (3, 2 if fmt == "gif" else 3)):
            p = encode.make(clips["ramp"], str(tmp_path), Options(fmt=fmt, end=1, width=48, fps=5, loops=loops), info, name=f"l_{fmt}_{loops}").path
            assert Image.open(p).info.get(key) == expect, (fmt, loops, Image.open(p).info)


def test_gif_colours_and_dither(clips, tmp_path):
    info = ff.probe(clips["busy"])
    small = encode.make(clips["busy"], str(tmp_path), Options(width=160, fps=12, colors=16, dither="none"), info, name="c16")
    big = encode.make(clips["busy"], str(tmp_path), Options(width=160, fps=12, colors=256, dither="sierra"), info, name="c256")
    im = Image.open(small.path)
    import numpy as np
    assert len(np.unique(np.asarray(im.convert("RGB")).reshape(-1, 3), axis=0)) <= 16 + 1
    assert small.size < big.size
    for d in encode.DITHERS:
        encode.make(clips["busy"], str(tmp_path), Options(width=100, fps=8, end=1, dither=d), info, name="d_" + d)


def test_webp_quality_and_lossless(clips, tmp_path):
    info = ff.probe(clips["busy"])
    lo = encode.make(clips["busy"], str(tmp_path), Options(fmt="webp", width=160, fps=12, quality=20), info, name="lo").size
    hi = encode.make(clips["busy"], str(tmp_path), Options(fmt="webp", width=160, fps=12, quality=95), info, name="hi").size
    ll = encode.make(clips["busy"], str(tmp_path), Options(fmt="webp", width=160, fps=12, lossless=True), info, name="ll").size
    assert lo < hi < ll


def test_never_overwrites(clips, tmp_path):
    info = ff.probe(clips["ramp"])
    a = encode.make(clips["ramp"], str(tmp_path), Options(end=1, width=48, fps=5), info, name="same").path
    b = encode.make(clips["ramp"], str(tmp_path), Options(end=1, width=48, fps=5), info, name="same").path
    assert os.path.basename(a) == "same.gif" and os.path.basename(b) == "same (2).gif"


def test_size_limit(clips, tmp_path):
    info = ff.probe(clips["busy"])
    free = encode.make(clips["busy"], str(tmp_path), Options(width=320, fps=24), info, name="free")
    limit = free.size / 1048576 / 3
    r = encode.make(clips["busy"], str(tmp_path), Options(width=320, fps=24, max_mb=limit), info, name="capped")
    assert r.size <= limit * 1048576 and r.attempts > 1 and r.width < 320 and "smaller" in r.note.lower()
    impossible = encode.make(clips["busy"], str(tmp_path), Options(width=320, fps=24, max_mb=0.0005), info, name="tiny")
    assert "Could not get under" in impossible.note and os.path.exists(impossible.path)


def test_estimate_is_in_the_right_ballpark(clips, tmp_path):
    info = ff.probe(clips["busy"])
    o = Options(width=240, fps=15)
    est = encode.estimate(clips["busy"], o, info, sample=1.0)
    real = encode.make(clips["busy"], str(tmp_path), o, info).size
    assert 0.4 < est / real < 2.5, (est, real)


def test_progress_and_cancel(clips, tmp_path):
    info = ff.probe(clips["busy"])
    seen = []
    encode.make(clips["busy"], str(tmp_path), Options(width=240, fps=15), info, name="p", progress=seen.append)
    assert seen and seen[-1] == 1.0 and all(0 <= v <= 1 for v in seen)
    with pytest.raises(ff.Cancelled):
        encode.make(clips["busy"], str(tmp_path), Options(width=240, fps=15), info, name="x", cancelled=lambda: True)
    assert not os.path.exists(tmp_path / "x.gif")


def test_helpers():
    assert encode.human(500) == "500 bytes" and encode.human(1536) == "1.5 KB" and encode.human(5 * 1048576) == "5.0 MB"
    info = ff.VideoInfo(duration=10, width=640, height=360)
    assert encode.out_width(Options(width=481), info) == 480 and encode.out_width(Options(width=None), info) == 640
    assert encode.out_seconds(Options(speed=2, mode="boomerang"), info) == 10.0


def test_cli(clips, tmp_path, capsys):
    from cliploop import cli
    assert cli.main(["info", clips["busy"]]) == 0
    assert "320x240" in capsys.readouterr().out
    assert cli.main(["make", clips["ramp"], "-o", str(tmp_path), "-f", "webp", "--width", "64", "--end", "1", "--mode", "boomerang"]) == 0
    assert "Saved" in capsys.readouterr().out and any(n.endswith(".webp") for n in os.listdir(tmp_path))
    assert cli.main(["make", clips["bad"], clips["ramp"], "-o", str(tmp_path), "--width", "48", "--end", "1"]) == 1     # one bad file does not stop the others
    assert sum(n.endswith(".gif") for n in os.listdir(tmp_path)) == 1
    assert cli.main(["info", clips["audio"]]) == 2
    with pytest.raises(SystemExit):
        cli.main(["make", clips["ramp"], "--crop", "1,2,3"])
