# ClipLoop

Turn a video clip into an animated **GIF**, **WebP** or **APNG**. Pick the moment you want, crop it, choose a size,
and ClipLoop makes the file. It all happens on your computer: nothing is uploaded and no internet is needed after
the install.

## What it does

- **Pick the part:** drag the slider under the picture and press *Set start here* / *Set end here* (or type the times).
- **Crop:** drag a rectangle on the picture (move it, resize it by the corners), or choose a shape such as Square,
  16:9 or 9:16.
- **Size, smoothness, speed:** width in pixels, pictures per second, 0.25x to 4x speed.
- **How it plays:** normal, backwards, or *boomerang* (forwards then back, with no stutter at the loop point).
  Repeat forever, once, or a few times.
- **GIF extras:** number of colours and dithering. A good colour palette is made for each clip, so GIFs look much
  better than the usual quick converters.
- **WebP extras:** quality slider or lossless. WebP is usually far smaller than GIF with better colours.
- **Keep under a size:** tick *Keep under* (for example 8 MB for chat apps) and ClipLoop retries with a smaller
  picture (then fewer pictures per second and colours) until the file fits.
- **Live facts and size estimate** (made from a short sample of your clip), plus warnings for settings that make huge files.
- **Many videos at once:** add several videos; each keeps its own start, end and crop; the look settings are shared.
- **Play the result** in the window, open it, or show it in its folder. It never overwrites: `clip.gif`, then `clip (2).gif`.
- Phone videos that are turned sideways are handled. Dark mode: **View > Theme**.

<img width="1920" height="1049" alt="CL" src="https://github.com/user-attachments/assets/7f90416d-02b2-41a8-8841-ffecb62db10c" />

## How to run it (Windows)

1. Double-click `install_and_run.bat` the first time. It uses your Python 3.11 to 3.13 if you have one; otherwise it
   downloads a private Python 3.12 (about 30 MB, no admin rights). It also installs a copy of FFmpeg (as a Python
   package). Internet is needed for this install only.
2. Next time, double-click `run_cliploop.bat`.
3. For a normal program, double-click `build_exe.bat`; the result appears in `dist\ClipLoop`.

## Tips

- Shorter is smaller: 2 to 6 seconds is ideal. Width matters most: every doubling makes a GIF about 4 times bigger.
- 12 to 15 pictures per second looks smooth for most clips. Crop away what you do not need.
- WebP shows in current browsers, phones and most chat apps; some older programs only show GIF.

## Honest notes

- The size estimate comes from encoding a short sample from the middle of your part. On my test clip it was within
  about 1% of the real file; footage whose action changes a lot may differ by tens of percent.
- GIF is an old format: 256 colours per picture at most. Photos with smooth gradients will show some banding or
  grain; try *Smooth (best looking)* dithering or WebP.
- The window's *Play the result* works for GIF and WebP; APNG can be opened with *Open* (your browser shows it).
- Tested with 29 automated tests on Linux, with two FFmpeg versions (6.1 and the 7.0.2 that the
  `imageio-ffmpeg` package bundles): every format, trim, crop, speed, backwards, boomerang, repeat counts, colours,
  quality, size limits, estimates, stopping, a sideways phone video, odd files, the command line and the window.
  **I have not tested on Windows** (the `.bat` scripts, the Windows FFmpeg build and the `.exe` build are untested),
  and I have not tried very long or very large (4K) videos.
- Clips longer than about 30 seconds make very big files; the window warns you.
- No sound: GIF, WebP and APNG animations have none.

## Command line (optional)

```
python -m cliploop info clip.mp4
python -m cliploop make clip.mp4 -o results --start 2 --end 6 --width 480 --fps 15 -f gif
python -m cliploop make clip.mp4 -f webp --mode boomerang --max-mb 8 --crop 100,0,400,400
```

## Project files

- `cliploop/ff.py` - finds FFmpeg, looks inside a video, grabs a picture for the preview.
- `cliploop/encode.py` - builds the FFmpeg commands, runs them with progress and stop, size limit, size estimate.
- `cliploop/ui.py`, `cliploop/theme.py` - the window and dark mode. `cliploop/cli.py` - the command line.
- `tests/` - automated tests (`pip install -r requirements-dev.txt`, then `python -m pytest`).

Video handling by [FFmpeg](https://ffmpeg.org) (installed through `imageio-ffmpeg`).
