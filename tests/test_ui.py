import os
import time

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")

from PIL import Image
from PySide6.QtCore import QPointF, QSettings, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication, QFileDialog, QMessageBox

from cliploop import theme, ui


@pytest.fixture
def app():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def win(app):
    QSettings(ui.ORG, ui.ORG).clear()
    theme.init(QSettings(ui.ORG, ui.ORG))
    w = ui.MainWindow()
    w.show()
    yield w
    w.close()
    QSettings(ui.ORG, ui.ORG).clear()


def wait(app, cond, timeout=60):
    t = time.time()
    while time.time() - t < timeout:
        app.processEvents()
        if cond():
            return True
        time.sleep(0.02)
    return False


def load(win, app, path):
    win.add_paths([path])
    assert wait(app, lambda: win.preview.pix is not None)


def test_starts_empty(win):
    assert win.jobs == [] and not win.make_btn.isEnabled()


def test_loads_video_and_shows_facts(win, app, clips):
    load(win, app, clips["busy"])
    assert win.files.count() == 1 and win.preview.src == (320, 240)
    assert abs(win.end.value() - 3) < 0.3 and abs(win.start.value()) < 0.01
    assert wait(app, lambda: "an estimate" in win.facts.text())
    assert "480" in win.facts.text() or "320" in win.facts.text()
    assert win.make_btn.isEnabled() and "GIF" in win.make_btn.text()


def test_bad_files_are_explained(win, app, clips, monkeypatch):
    seen = []
    monkeypatch.setattr(QMessageBox, "warning", lambda *a, **k: seen.append(a[2]))
    win.add_paths([clips["bad"], clips["audio"]])
    assert win.jobs == [] and "bad.mp4" in seen[0]
    win.add_paths([clips["audio"]])
    assert win.jobs == []


def test_trim_and_timeline_and_crop(win, app, clips):
    load(win, app, clips["ramp"])
    win.timeline.setValue(500)
    assert abs(win.pos_seconds() - 2.0) < 0.05
    win.set_start.click()
    win.timeline.setValue(750)
    win.set_end.click()
    j = win.job()
    assert abs(j.start - 2.0) < 0.05 and abs(j.end - 3.0) < 0.05
    assert "1.00 s" in win.len_label.text()
    win.aspect.setCurrentIndex(win.aspect.findData(1.0))
    win.preview.set_aspect(1.0)
    assert j.crop and j.crop[2] == j.crop[3] == 120
    win.reset_crop()
    assert j.crop is None
    win.end.setValue(0.5)                                  # end before start: cannot make
    assert not win.make_btn.isEnabled() and "end must be after" in win.warn.text()


def test_drag_to_crop(win, app, clips):
    load(win, app, clips["ramp"])
    pv = win.preview
    s, ox, oy = pv._fit()

    def ev(kind, x, y):
        return QMouseEvent(kind, QPointF(ox + x * s, oy + y * s), Qt.LeftButton, Qt.LeftButton, Qt.NoModifier)
    pv.mousePressEvent(ev(QMouseEvent.MouseButtonPress, 20, 10))
    pv.mouseMoveEvent(ev(QMouseEvent.MouseMove, 100, 90))
    pv.mouseReleaseEvent(ev(QMouseEvent.MouseButtonRelease, 100, 90))
    c = win.job().crop
    assert c and abs(c[0] - 20) <= 2 and abs(c[2] - 80) <= 2 and abs(c[3] - 80) <= 2
    pv.mousePressEvent(ev(QMouseEvent.MouseButtonPress, 60, 50))              # inside: moves it
    pv.mouseMoveEvent(ev(QMouseEvent.MouseMove, 80, 50))
    pv.mouseReleaseEvent(ev(QMouseEvent.MouseButtonRelease, 80, 50))
    assert win.job().crop[0] > c[0] + 10 and win.job().crop[2] == c[2]
    pv.mousePressEvent(ev(QMouseEvent.MouseButtonPress, 5, 5))                # outside: new, tiny click clears
    pv.mouseReleaseEvent(ev(QMouseEvent.MouseButtonRelease, 5, 5))
    assert win.job().crop is None


def test_make_one_and_play(win, app, clips, tmp_path, monkeypatch):
    import shutil
    src = tmp_path / "in.mp4"
    shutil.copy(clips["ramp"], src)
    load(win, app, str(src))
    win.out_w.setValue(80)
    win.fps.setValue(10)
    win.make_btn.click()
    assert wait(app, lambda: win.make_thread is None and win.job().state == "done")
    r = win.job().result
    assert os.path.dirname(r) == str(tmp_path) and r.endswith(".gif") and Image.open(r).size == (80, 60)
    assert win.play_btn.isEnabled() and win.open_btn.isEnabled()
    win.play_btn.click()
    assert win.preview.movie is not None
    win.play_btn.click()
    assert win.preview.movie is None
    win.make_btn.click()                                     # again: a second file, not an overwrite
    assert wait(app, lambda: win.make_thread is None and win.job().result.endswith("(2).gif"))


def test_formats_limit_and_folder(win, app, clips, tmp_path, monkeypatch):
    load(win, app, clips["busy"])
    out = tmp_path / "out"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    win.choose_folder()
    win.fmt.setCurrentIndex(win.fmt.findData("webp"))
    assert "WebP" in win.make_btn.text() and win.stack.currentIndex() == 1
    win.out_w.setValue(240)
    win.limit_on.setChecked(True)
    win.limit.setValue(0.05)
    seen = []
    monkeypatch.setattr(QMessageBox, "information", lambda *a, **k: seen.append(a[2]))
    win.make_btn.click()
    assert wait(app, lambda: win.make_thread is None and win.job().state == "done")
    assert os.path.dirname(win.job().result) == str(out) and win.job().result.endswith(".webp")
    assert os.path.getsize(win.job().result) <= 0.05 * 1048576 or "Could not" in (seen[0] if seen else "")


def test_batch(win, app, clips, tmp_path, monkeypatch):
    win.add_paths([clips["ramp"], clips["mov"], clips["webm"]])
    assert win.files.count() == 3 and win.make_all_btn.isEnabled() and "3" in win.make_all_btn.text()
    out = tmp_path / "b"
    out.mkdir()
    monkeypatch.setattr(QFileDialog, "getExistingDirectory", lambda *a, **k: str(out))
    win.choose_folder()
    win.out_w.setValue(64)
    win.fps.setValue(8)
    win.make_all_btn.click()
    assert wait(app, lambda: win.make_thread is None and all(j.state == "done" for j in win.jobs))
    assert len(os.listdir(out)) == 3
    assert all(win.files.item(i).text().startswith("✓") for i in range(3))


def test_stop(win, app, clips, tmp_path):
    load(win, app, clips["busy"])
    win.out_w.setValue(320)
    win.fps.setValue(24)
    win.fmt.setCurrentIndex(win.fmt.findData("apng"))
    win.make_btn.click()
    assert win.cancel_btn.isVisible() or win.make_thread is not None
    win.stop_make()
    assert wait(app, lambda: win.make_thread is None)
    assert win.job().state in ("waiting", "done")


def test_settings_remembered_and_theme(win, app, clips):
    win.out_w.setValue(320)
    win.fmt.setCurrentIndex(win.fmt.findData("webp"))
    win.speed.setCurrentIndex(win.speed.findData(2.0))
    win.limit_on.setChecked(True)
    win.close()
    w2 = ui.MainWindow()
    assert w2.out_w.value() == 320 and w2.fmt.currentData() == "webp" and w2.speed.currentData() == 2.0 and w2.limit_on.isChecked()
    w2.close()
    theme.apply("dark")
    app.processEvents()
    assert theme.is_dark()
    theme.apply("light")
