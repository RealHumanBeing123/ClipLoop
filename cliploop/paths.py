"""Where ClipLoop keeps temporary and settings files."""
import os
import sys
import tempfile
from pathlib import Path


def app_home() -> Path:
    env = os.environ.get("CLIPLOOP_HOME")
    if env:
        p = Path(env)
    elif sys.platform.startswith("win"):
        p = Path(os.environ.get("APPDATA", str(Path.home()))) / "ClipLoop"
    else:
        p = Path(os.environ.get("XDG_DATA_HOME", str(Path.home() / ".local" / "share"))) / "ClipLoop"
    p.mkdir(parents=True, exist_ok=True)
    return p


def temp_dir() -> str:
    return tempfile.mkdtemp(prefix="cliploop_")
