"""The ClipLoop window."""
import os
import sys
from dataclasses import dataclass

from PySide6.QtCore import QObject, QPointF, QRectF, QSettings, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QColor, QDesktopServices, QImage, QKeySequence, QMovie, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QApplication, QCheckBox, QComboBox, QDoubleSpinBox, QFileDialog, QGroupBox, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QMainWindow, QMessageBox, QProgressBar, QPushButton, QRadioButton,
                               QScrollArea, QSizePolicy, QSlider, QSpinBox, QStackedWidget, QVBoxLayout, QWidget, QFormLayout)

from . import __version__, encode, ff, theme

ORG = "ClipLoop"
MARK = {"waiting": "•", "working": "▶", "done": "✓", "failed": "✗"}
ASPECTS = [("Free", None), ("Same as the video", "orig"), ("Square 1:1", 1.0), ("Wide 16:9", 16 / 9), ("Tall 9:16", 9 / 16),
           ("Photo 4:3", 4 / 3), ("Photo 3:4", 3 / 4)]


@dataclass
class Job:
    path: str
    info: ff.VideoInfo = None
    start: float = 0.0
    end: float = None
    crop: tuple = None
    state: str = "waiting"
    error: str = ""
    result: str = ""
    note: str = ""


def pil_to_pixmap(im):
    im = im.convert("RGB")
    q = QImage(im.tobytes("raw", "RGB"), im.width, im.height, im.width * 3, QImage.Format_RGB888).copy()
    return QPixmap.fromImage(q)


# ---------------------------------------------------------------- the picture with a crop rectangle
class Preview(QWidget):
    cropChanged = Signal(object)

    def __init__(self):
        super().__init__()
        self.pix = None
        self.src = (0, 0)                  # size of the video picture in pixels
        self.crop = None                   # (x, y, w, h) in video pixels, or None
        self.aspect = None
        self.movie = None
        self.message = "Add a video to begin."
        self._drag = None
        self.setMinimumSize(420, 300)
        self.setMouseTracking(True)

    # --- geometry
    def _fit(self):
        if self.pix is None or not self.src[0]:
            return 1.0, 0.0, 0.0
        s = min((self.width() - 16) / self.src[0], (self.height() - 16) / self.src[1])
        return s, (self.width() - self.src[0] * s) / 2, (self.height() - self.src[1] * s) / 2

    def to_src(self, p):
        s, ox, oy = self._fit()
        return (p.x() - ox) / s, (p.y() - oy) / s

    def set_pixmap(self, pix, src=None):
        self.pix = pix
        if src:
            self.src = src
        self.update()

    def set_crop(self, crop):
        self.crop = tuple(crop) if crop else None
        self.update()

    def _ratio(self):
        if self.aspect == "orig":
            return self.src[0] / self.src[1] if self.src[1] else None
        return self.aspect

    def set_aspect(self, a):
        """Pick a crop shape: draws the biggest such rectangle in the middle of the picture."""
        self.aspect = a
        r = self._ratio()
        W, H = self.src
        if r is None or not W:
            return
        w, h = (W, W / r) if W / r <= H else (H * r, H)
        self.crop = (int((W - w) / 2), int((H - h) / 2), int(w), int(h))
        self.cropChanged.emit(self._clean())
        self.update()

    def _clean(self):
        if not self.crop:
            return None
        x, y, w, h = self.crop
        if w >= self.src[0] - 1 and h >= self.src[1] - 1:
            return None
        return (int(round(x)), int(round(y)), int(round(w)), int(round(h)))

    # --- mouse
    def _corners(self):
        x, y, w, h = self.crop
        return {"tl": (x, y), "tr": (x + w, y), "bl": (x, y + h), "br": (x + w, y + h)}

    def mousePressEvent(self, e):
        if self.pix is None or self.movie or e.button() != Qt.LeftButton:
            return
        s, ox, oy = self._fit()
        px, py = self.to_src(e.position())
        if self.crop:
            for name, (cx, cy) in self._corners().items():
                if abs(cx - px) * s < 12 and abs(cy - py) * s < 12:
                    opp = {"tl": "br", "tr": "bl", "bl": "tr", "br": "tl"}[name]
                    self._drag = ("size", self._corners()[opp])
                    return
            x, y, w, h = self.crop
            if x <= px <= x + w and y <= py <= y + h:
                self._drag = ("move", (px - x, py - y))
                return
        self._drag = ("size", (max(0, min(px, self.src[0])), max(0, min(py, self.src[1]))))
        self.crop = None

    def mouseMoveEvent(self, e):
        if self._drag is None:
            if self.pix is not None and not self.movie:
                px, py = self.to_src(e.position())
                inside = self.crop and self.crop[0] <= px <= self.crop[0] + self.crop[2] and self.crop[1] <= py <= self.crop[1] + self.crop[3]
                self.setCursor(Qt.SizeAllCursor if inside else Qt.CrossCursor)
            return
        W, H = self.src
        px, py = self.to_src(e.position())
        px, py = max(0, min(px, W)), max(0, min(py, H))
        kind, a = self._drag
        if kind == "move":
            x, y, w, h = self.crop
            self.crop = (max(0, min(px - a[0], W - w)), max(0, min(py - a[1], H - h)), w, h)
        else:
            ax, ay = a
            w, h = abs(px - ax), abs(py - ay)
            r = self._ratio()
            if r:
                room_w = ax if px < ax else W - ax
                room_h = ay if py < ay else H - ay
                w = min(w, room_w, room_h * r)
                h = w / r if w > 0 else 0
            self.crop = (min(ax, ax - w) if px < ax else ax, min(ay, ay - h) if py < ay else ay, w, h)
        self.update()

    def mouseReleaseEvent(self, e):
        if self._drag is None:
            return
        self._drag = None
        if self.crop and (self.crop[2] < 16 or self.crop[3] < 16):
            self.crop = None
        self.cropChanged.emit(self._clean())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.fillRect(self.rect(), self.palette().alternateBase())
        if self.pix is None:
            p.setPen(self.palette().text().color())
            p.drawText(self.rect(), Qt.AlignCenter | Qt.TextWordWrap, self.message)
            return
        s, ox, oy = self._fit()
        target = QRectF(ox, oy, self.src[0] * s, self.src[1] * s)
        p.setRenderHint(QPainter.SmoothPixmapTransform, True)
        p.drawPixmap(target.toRect(), self.pix)
        if self.crop and not self.movie:
            x, y, w, h = self.crop
            r = QRectF(ox + x * s, oy + y * s, w * s, h * s)
            shade = QColor(0, 0, 0, 120)
            for part in (QRectF(target.left(), target.top(), target.width(), r.top() - target.top()),
                         QRectF(target.left(), r.bottom(), target.width(), target.bottom() - r.bottom()),
                         QRectF(target.left(), r.top(), r.left() - target.left(), r.height()),
                         QRectF(r.right(), r.top(), target.right() - r.right(), r.height())):
                p.fillRect(part, shade)
            p.setPen(QPen(QColor(255, 255, 255), 2))
            p.setBrush(Qt.NoBrush)
            p.drawRect(r)
            p.setPen(QPen(QColor(30, 30, 30), 1, Qt.DashLine))
            p.drawRect(r)
            for cx, cy in self._corners().values():
                p.fillRect(QRectF(ox + cx * s - 5, oy + cy * s - 5, 10, 10), QColor(255, 255, 255))


# ---------------------------------------------------------------- background work
class FrameLoader(QObject):
    """Fetches single pictures for the preview, one at a time; only the newest request matters."""
    ready = Signal(int, object)

    def __init__(self):
        super().__init__()
        self.thread = None
        self.pending = None

    def request(self, path, t, serial):
        self.pending = (path, t, serial)
        if self.thread is None:
            self._next()

    def _next(self):
        if self.pending is None:
            return
        path, t, serial = self.pending
        self.pending = None
        th = _FrameThread(path, t, serial)
        th.done.connect(self.ready)
        th.finished.connect(self._finished)
        self.thread = th
        th.start()

    def _finished(self):
        th, self.thread = self.thread, None
        if th:
            th.wait()
            th.deleteLater()
        self._next()

    def stop(self):
        self.pending = None
        if self.thread:
            self.thread.wait(10000)


class _FrameThread(QThread):
    done = Signal(int, object)

    def __init__(self, path, t, serial):
        super().__init__()
        self.path, self.t, self.serial = path, t, serial

    def run(self):
        try:
            self.done.emit(self.serial, ff.frame_at(self.path, self.t))
        except Exception:
            self.done.emit(self.serial, None)


class EstimateThread(QThread):
    done = Signal(int, object)

    def __init__(self, serial, job, opts):
        super().__init__()
        self.serial, self.job, self.opts = serial, job, opts
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        try:
            self.done.emit(self.serial, encode.estimate(self.job.path, self.opts, self.job.info, cancelled=lambda: self._cancel))
        except Exception:
            self.done.emit(self.serial, None)


class MakeThread(QThread):
    progress = Signal(float)
    started_one = Signal(int)
    one_done = Signal(int, object)
    one_failed = Signal(int, str)

    def __init__(self, work, folder):
        super().__init__()
        self.work, self.folder = work, folder          # work = [(index, job, options)]
        self._cancel = False

    def cancel(self):
        self._cancel = True

    def run(self):
        n = len(self.work)
        for k, (i, job, opts) in enumerate(self.work):
            if self._cancel:
                return
            self.started_one.emit(i)
            try:
                folder = self.folder or os.path.dirname(os.path.abspath(job.path))
                r = encode.make(job.path, folder, opts, job.info, progress=lambda f, k=k: self.progress.emit((k + f) / n),
                                cancelled=lambda: self._cancel)
                self.one_done.emit(i, r)
            except ff.Cancelled:
                return
            except Exception as e:
                self.one_failed.emit(i, str(e))
        self.progress.emit(1.0)


# ---------------------------------------------------------------- the window
class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"ClipLoop {__version__}")
        self.resize(1260, 820)
        self.setAcceptDrops(True)
        self.settings = QSettings(ORG, ORG)
        self.jobs = []
        self.current = None
        self.serial = 0
        self.frame_serial = 0
        self.est_thread = None
        self.est_serial = 0
        self.make_thread = None
        self.out_dir = ""
        self._built = False
        self.loader = FrameLoader()
        self.loader.ready.connect(self.on_frame)

        root = QWidget()
        self.setCentralWidget(root)
        outer = QHBoxLayout(root)

        # ---------- left panel
        panel = QWidget()
        left = QVBoxLayout(panel)
        left.setContentsMargins(0, 0, 6, 0)
        left.addWidget(QLabel("<b>1. Videos</b>"))
        self.files = QListWidget()
        self.files.setMinimumHeight(110)
        self.files.setMaximumHeight(170)
        self.files.currentRowChanged.connect(self.select_job)
        left.addWidget(self.files)
        row = QHBoxLayout()
        self.add_btn = QPushButton("Add videos...")
        self.add_btn.clicked.connect(self.add_dialog)
        self.remove_btn = QPushButton("Remove")
        self.remove_btn.clicked.connect(self.remove_selected)
        self.clear_btn = QPushButton("Clear")
        self.clear_btn.clicked.connect(self.clear_all)
        for b in (self.add_btn, self.remove_btn, self.clear_btn):
            row.addWidget(b)
        left.addLayout(row)

        left.addWidget(QLabel("<b>2. Which part?</b>"))
        tb = QGroupBox()
        tf = QFormLayout(tb)
        self.start = QDoubleSpinBox()
        self.end = QDoubleSpinBox()
        for w in (self.start, self.end):
            w.setDecimals(2)
            w.setSingleStep(0.1)
            w.setSuffix(" s")
            w.setRange(0, 0)
            w.valueChanged.connect(self.trim_changed)
        tf.addRow("From", self.start)
        tf.addRow("To", self.end)
        self.len_label = QLabel("")
        tf.addRow("Length", self.len_label)
        hint = QLabel("Use the slider under the picture, then \"Set start here\" / \"Set end here\". Drag on the picture to crop.")
        hint.setWordWrap(True)
        hint.setStyleSheet("color: gray;")
        tf.addRow(hint)
        self.aspect = QComboBox()
        for t, v in ASPECTS:
            self.aspect.addItem(t, v)
        self.aspect.activated.connect(lambda i: self.preview.set_aspect(self.aspect.itemData(i)))
        tf.addRow("Crop shape", self.aspect)
        self.crop_reset = QPushButton("Remove crop")
        self.crop_reset.clicked.connect(self.reset_crop)
        tf.addRow("", self.crop_reset)
        left.addWidget(tb)

        left.addWidget(QLabel("<b>3. Look</b>"))
        lb = QGroupBox()
        lf = QFormLayout(lb)
        self.fmt = QComboBox()
        for k, t in encode.FORMATS.items():
            self.fmt.addItem(t, k)
        lf.addRow("Format", self.fmt)
        self.out_w = QSpinBox()
        self.out_w.setRange(0, 4000)
        self.out_w.setSingleStep(40)
        self.out_w.setValue(480)
        self.out_w.setSuffix(" px wide")
        self.out_w.setSpecialValueText("As in the video")
        lf.addRow("Size", self.out_w)
        self.fps = QSpinBox()
        self.fps.setRange(1, 60)
        self.fps.setValue(15)
        self.fps.setSuffix(" pictures per second")
        lf.addRow("Smoothness", self.fps)
        self.speed = QComboBox()
        for v in (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0):
            self.speed.addItem(f"{v:g}x" + (" (normal)" if v == 1 else ""), v)
        self.speed.setCurrentIndex(3)
        lf.addRow("Speed", self.speed)
        self.mode = QComboBox()
        for k, t in encode.MODES.items():
            self.mode.addItem(t, k)
        lf.addRow("Plays", self.mode)
        self.loops = QComboBox()
        for t, v in (("Forever", 0), ("Once", 1), ("2 times", 2), ("3 times", 3), ("5 times", 5), ("10 times", 10)):
            self.loops.addItem(t, v)
        lf.addRow("Repeat", self.loops)
        self.stack = QStackedWidget()
        g = QWidget()
        gf = QFormLayout(g)
        gf.setContentsMargins(0, 0, 0, 0)
        self.colors = QSpinBox()
        self.colors.setRange(2, 256)
        self.colors.setValue(256)
        self.colors.setToolTip("Fewer colours = a smaller file, but more banding.")
        self.dither = QComboBox()
        for k, t in encode.DITHERS.items():
            self.dither.addItem(t, k)
        gf.addRow("Colours", self.colors)
        gf.addRow("Dithering", self.dither)
        w = QWidget()
        wf = QFormLayout(w)
        wf.setContentsMargins(0, 0, 0, 0)
        self.quality = QSlider(Qt.Horizontal)
        self.quality.setRange(10, 100)
        self.quality.setValue(75)
        self.lossless = QCheckBox("Lossless (perfect, but big)")
        wf.addRow("Quality", self.quality)
        wf.addRow("", self.lossless)
        a = QLabel("APNG is lossless and files can be large.")
        a.setWordWrap(True)
        for pg in (g, w, a):
            self.stack.addWidget(pg)
        lf.addRow(self.stack)
        left.addWidget(lb)

        bottom = QVBoxLayout()                              # always visible, below the scrolling settings
        bottom.addWidget(QLabel("<b>4. Make it</b>"))
        sb = QGroupBox()
        sv = QVBoxLayout(sb)
        lim = QHBoxLayout()
        self.limit_on = QCheckBox("Keep under")
        self.limit = QDoubleSpinBox()
        self.limit.setRange(0.05, 500)
        self.limit.setValue(8.0)
        self.limit.setDecimals(2)
        self.limit.setSuffix(" MB")
        lim.addWidget(self.limit_on)
        lim.addWidget(self.limit, 1)
        sv.addLayout(lim)
        self.where_same = QRadioButton("Next to each video")
        self.where_same.setChecked(True)
        self.where_dir = QRadioButton("In a folder I choose")
        self.dir_btn = QPushButton("Choose folder...")
        self.dir_btn.clicked.connect(self.choose_folder)
        d = QHBoxLayout()
        d.addWidget(self.where_dir)
        d.addWidget(self.dir_btn)
        sv.addWidget(self.where_same)
        sv.addLayout(d)
        r = QHBoxLayout()
        self.make_btn = QPushButton("Make GIF")
        f = self.make_btn.font()
        f.setBold(True)
        self.make_btn.setFont(f)
        self.make_btn.clicked.connect(lambda: self.make([self.current]))
        self.make_all_btn = QPushButton("Make all")
        self.make_all_btn.clicked.connect(lambda: self.make(list(range(len(self.jobs)))))
        self.cancel_btn = QPushButton("Stop")
        self.cancel_btn.clicked.connect(self.stop_make)
        self.cancel_btn.setVisible(False)
        r.addWidget(self.make_btn)
        r.addWidget(self.make_all_btn)
        r.addWidget(self.cancel_btn)
        sv.addLayout(r)
        bottom.addWidget(sb)
        left.addStretch()

        scroll = QScrollArea()
        scroll.setWidget(panel)
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setFrameShape(QScrollArea.NoFrame)
        leftcol = QWidget()
        leftcol.setFixedWidth(410)
        lc = QVBoxLayout(leftcol)
        lc.setContentsMargins(0, 0, 0, 0)
        lc.addWidget(scroll, 1)
        lc.addLayout(bottom)
        outer.addWidget(leftcol)

        # ---------- right: picture, timeline, facts
        right = QVBoxLayout()
        outer.addLayout(right, 1)
        self.preview = Preview()
        self.preview.cropChanged.connect(self.crop_changed)
        right.addWidget(self.preview, 1)
        tl = QHBoxLayout()
        self.timeline = QSlider(Qt.Horizontal)
        self.timeline.setRange(0, 1000)
        self.timeline.valueChanged.connect(self.pos_changed)
        self.time_label = QLabel("0.00 s")
        self.time_label.setMinimumWidth(70)
        self.set_start = QPushButton("Set start here")
        self.set_start.clicked.connect(lambda: self.start.setValue(self.pos_seconds()))
        self.set_end = QPushButton("Set end here")
        self.set_end.clicked.connect(lambda: self.end.setValue(self.pos_seconds()))
        tl.addWidget(self.timeline, 1)
        tl.addWidget(self.time_label)
        tl.addWidget(self.set_start)
        tl.addWidget(self.set_end)
        right.addLayout(tl)
        self.facts = QLabel("")
        self.facts.setWordWrap(True)
        right.addWidget(self.facts)
        self.warn = QLabel("")
        self.warn.setWordWrap(True)
        self.warn.setStyleSheet("color: #c27c00;")
        right.addWidget(self.warn)
        rr = QHBoxLayout()
        self.play_btn = QPushButton("Play the result")
        self.play_btn.clicked.connect(self.toggle_play)
        self.open_btn = QPushButton("Open")
        self.open_btn.clicked.connect(lambda: self.open_result(False))
        self.folder_btn = QPushButton("Show in folder")
        self.folder_btn.clicked.connect(lambda: self.open_result(True))
        for b in (self.play_btn, self.open_btn, self.folder_btn):
            rr.addWidget(b)
        rr.addStretch()
        right.addLayout(rr)

        self.status = QLabel("Ready.")
        self.bar = QProgressBar()
        self.bar.setRange(0, 1000)
        self.bar.setMaximumWidth(260)
        self.bar.setVisible(False)
        self.statusBar().addWidget(self.status, 1)
        self.statusBar().addPermanentWidget(self.bar)

        fm = self.menuBar().addMenu("&File")
        for text, key, fn in (("Add videos...", QKeySequence.Open, self.add_dialog), ("Make this one", QKeySequence.Save, lambda: self.make([self.current])),
                              ("Quit", QKeySequence.Quit, self.close)):
            act = QAction(text, self)
            act.setShortcut(key)
            act.triggered.connect(fn)
            fm.addAction(act)
        theme.add_menu(self, self.settings)
        hm = self.menuBar().addMenu("&Help")
        for text, fn in (("Tips for small, good-looking GIFs", self.tips), ("About", self.about)):
            act = QAction(text, self)
            act.triggered.connect(fn)
            hm.addAction(act)

        for wdg in (self.fmt, self.speed, self.mode, self.loops, self.dither):
            wdg.currentIndexChanged.connect(self.opts_changed)
        for wdg in (self.out_w, self.fps, self.colors, self.quality):
            wdg.valueChanged.connect(self.opts_changed)
        for wdg in (self.lossless, self.limit_on):
            wdg.toggled.connect(self.opts_changed)
        self.limit.valueChanged.connect(self.opts_changed)
        self.fmt.currentIndexChanged.connect(self.format_changed)

        self.frame_timer = QTimer(self)
        self.frame_timer.setSingleShot(True)
        self.frame_timer.setInterval(120)
        self.frame_timer.timeout.connect(self.load_frame)
        self.est_timer = QTimer(self)
        self.est_timer.setSingleShot(True)
        self.est_timer.setInterval(800)
        self.est_timer.timeout.connect(self.start_estimate)

        self.load_settings()
        self._built = True
        self.format_changed()
        self.update_buttons()

    # ---------- settings
    def load_settings(self):
        s = self.settings
        self.fmt.setCurrentIndex(max(0, self.fmt.findData(s.value("fmt", "gif"))))
        self.out_w.setValue(int(s.value("width", 480)))
        self.fps.setValue(int(s.value("fps", 15)))
        self.speed.setCurrentIndex(max(0, self.speed.findData(float(s.value("speed", 1.0)))))
        self.mode.setCurrentIndex(max(0, self.mode.findData(s.value("mode", "normal"))))
        self.loops.setCurrentIndex(max(0, self.loops.findData(int(s.value("loops", 0)))))
        self.colors.setValue(int(s.value("colors", 256)))
        self.dither.setCurrentIndex(max(0, self.dither.findData(s.value("dither", "bayer"))))
        self.quality.setValue(int(s.value("quality", 75)))
        self.lossless.setChecked(s.value("lossless", "false") == "true")
        self.limit_on.setChecked(s.value("limit_on", "false") == "true")
        self.limit.setValue(float(s.value("limit", 8.0)))
        self.out_dir = str(s.value("out_dir", ""))
        if self.out_dir and os.path.isdir(self.out_dir) and s.value("where", "same") == "dir":
            self.where_dir.setChecked(True)
        self.dir_btn.setText(f"Folder: {os.path.basename(self.out_dir)}" if self.out_dir else "Choose folder...")

    def save_settings(self):
        s = self.settings
        for k, w in (("fmt", self.fmt), ("speed", self.speed), ("mode", self.mode), ("loops", self.loops), ("dither", self.dither)):
            s.setValue(k, w.currentData())
        for k, w in (("width", self.out_w), ("fps", self.fps), ("colors", self.colors), ("quality", self.quality), ("limit", self.limit)):
            s.setValue(k, w.value())
        s.setValue("lossless", "true" if self.lossless.isChecked() else "false")
        s.setValue("limit_on", "true" if self.limit_on.isChecked() else "false")
        s.setValue("out_dir", self.out_dir)
        s.setValue("where", "dir" if self.where_dir.isChecked() else "same")

    def options_for(self, job):
        return encode.Options(fmt=self.fmt.currentData(), start=job.start, end=job.end, crop=job.crop, width=self.out_w.value() or None,
                              fps=self.fps.value(), speed=self.speed.currentData(), mode=self.mode.currentData(), loops=self.loops.currentData(),
                              colors=self.colors.value(), dither=self.dither.currentData(), quality=self.quality.value(),
                              lossless=self.lossless.isChecked(), max_mb=self.limit.value() if self.limit_on.isChecked() else None)

    def format_changed(self, *_):
        self.stack.setCurrentIndex(["gif", "webp", "apng"].index(self.fmt.currentData()))
        self.make_btn.setText("Make " + {"gif": "GIF", "webp": "WebP", "apng": "APNG"}[self.fmt.currentData()])

    # ---------- the list of videos
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls():
            e.acceptProposedAction()

    def dropEvent(self, e):
        self.add_paths([u.toLocalFile() for u in e.mimeData().urls() if u.isLocalFile()])

    def add_dialog(self):
        pattern = "Videos (" + " ".join("*" + x for x in sorted(ff.VIDEO_EXTS)) + ");;All files (*)"
        found, _ = QFileDialog.getOpenFileNames(self, "Choose videos", self.settings.value("last_dir", os.path.expanduser("~")), pattern)
        if found:
            self.settings.setValue("last_dir", os.path.dirname(found[0]))
            self.add_paths(found)

    def add_paths(self, paths):
        files = []
        for p in paths:
            if os.path.isdir(p):
                for folder, _d, names in os.walk(p):
                    files += [os.path.join(folder, n) for n in sorted(names) if ff.is_video(n)]
            elif ff.is_video(p):
                files.append(p)
        have = {j.path for j in self.jobs}
        bad = []
        for p in files:
            if p in have:
                continue
            try:
                info = ff.probe(p)
            except ff.VideoError as e:
                bad.append(f"{os.path.basename(p)}: {e}")
                continue
            self.jobs.append(Job(p, info, 0.0, None))
            self.files.addItem(QListWidgetItem())
            self.refresh_item(len(self.jobs) - 1)
            have.add(p)
        if bad:
            QMessageBox.warning(self, "Some files were skipped", "\n".join(bad[:8]))
        if self.jobs and self.files.currentRow() < 0:
            self.files.setCurrentRow(0)
        self.update_buttons()

    def refresh_item(self, i):
        j = self.jobs[i]
        it = self.files.item(i)
        it.setText(f"{MARK[j.state]}  {os.path.basename(j.path)}")
        it.setToolTip(j.path + (f"\n{j.error}" if j.error else "") + (f"\nSaved: {j.result}" if j.result else ""))

    def remove_selected(self):
        i = self.files.currentRow()
        if i >= 0 and self.make_thread is None:
            self.files.takeItem(i)
            del self.jobs[i]
            self.current = None
            self.select_job(self.files.currentRow())

    def clear_all(self):
        if self.make_thread is None:
            self.files.clear()
            self.jobs.clear()
            self.current = None
            self.select_job(-1)

    def job(self):
        return self.jobs[self.current] if self.current is not None else None

    def select_job(self, row):
        self.stop_movie()
        self.current = row if 0 <= row < len(self.jobs) else None
        j = self.job()
        self._built, was = False, self._built
        if j is None:
            self.preview.message = "Add a video to begin."
            self.preview.set_pixmap(None)
            self.preview.set_crop(None)
            self.start.setRange(0, 0)
            self.end.setRange(0, 0)
            self.facts.setText("")
        else:
            dur = max(j.info.duration, 0.1)
            self.start.setRange(0, dur)
            self.end.setRange(0, dur)
            self.start.setValue(j.start)
            self.end.setValue(j.end if j.end is not None else dur)
            self.preview.src = (j.info.width, j.info.height)
            self.preview.set_crop(j.crop)
            self.timeline.setValue(int(1000 * j.start / dur))
        self._built = was
        self.update_len()
        self.update_buttons()
        if j is not None:
            self.load_frame()
            self.opts_changed()

    # ---------- trim, crop, timeline
    def pos_seconds(self):
        j = self.job()
        return round(self.timeline.value() / 1000 * j.info.duration, 2) if j else 0.0

    def pos_changed(self, *_):
        self.time_label.setText(f"{self.pos_seconds():.2f} s")
        if self.job() and not self.preview.movie:
            self.frame_timer.start()

    def load_frame(self):
        j = self.job()
        if j is None:
            return
        self.frame_serial += 1
        self.loader.request(j.path, self.pos_seconds(), self.frame_serial)

    def on_frame(self, serial, im):
        if serial != self.frame_serial or self.preview.movie:
            return
        j = self.job()
        if im is None or j is None:
            self.preview.message = "Could not show a picture from this video."
            self.preview.set_pixmap(None)
            return
        self.preview.set_pixmap(pil_to_pixmap(im), (j.info.width, j.info.height))

    def trim_changed(self, *_):
        j = self.job()
        if j is None or not self._built:
            return
        j.start = self.start.value()
        e = self.end.value()
        j.end = None if abs(e - j.info.duration) < 0.005 else e
        self.update_len()
        self.opts_changed()

    def update_len(self):
        j = self.job()
        if j is None:
            self.len_label.setText("")
            return
        s, length = encode.clip_range(self.options_for(j), j.info)
        self.len_label.setText(f"{length:.2f} s" if self.end.value() > self.start.value() else "The end must be after the start")

    def crop_changed(self, crop):
        j = self.job()
        if j is None:
            return
        j.crop = crop
        if crop is None:
            self.aspect.setCurrentIndex(0)
        self.opts_changed()

    def reset_crop(self):
        j = self.job()
        if j:
            j.crop = None
            self.preview.set_crop(None)
            self.aspect.setCurrentIndex(0)
            self.opts_changed()

    # ---------- facts, warnings, size estimate
    def opts_changed(self, *_):
        if not self._built:
            return
        self.update_buttons()
        j = self.job()
        if j is None:
            return
        o = self.options_for(j)
        self.update_len()
        secs = encode.out_seconds(o, j.info)
        w = encode.out_width(o, j.info)
        src_w, src_h = (o.crop[2], o.crop[3]) if o.crop else (j.info.width, j.info.height)
        h = int(round(w * src_h / src_w / 2)) * 2 if src_w else 0
        frames = int(round(secs * o.fps))
        self.facts.setText(f"Result: {w} × {h} px · about {secs:.1f} s · {frames} pictures · estimating the file size...")
        warns = []
        if secs > 30:
            warns.append("This is a long animation; the file will be very large. Consider a shorter part.")
        if o.fmt == "gif" and w > 800:
            warns.append("GIFs wider than about 800 px get huge. WebP is much smaller for big sizes.")
        if o.fmt == "gif" and o.fps > 20:
            warns.append("More than 20 pictures per second makes GIFs big; 12–15 usually looks fine.")
        if self.end.value() <= self.start.value():
            warns.append("The end must be after the start.")
        self.warn.setText("\n".join("• " + x for x in warns))
        self.est_serial += 1
        self.est_timer.start()

    def start_estimate(self):
        j = self.job()
        if j is None or self.make_thread is not None or self.end.value() <= self.start.value():
            return
        if self.est_thread is not None:
            self.est_thread.cancel()
            self.est_timer.start()                      # try again when the old estimate has stopped
            return
        t = EstimateThread(self.est_serial, j, self.options_for(j))
        t.done.connect(self.on_estimate)
        t.finished.connect(self.on_estimate_finished)
        self.est_thread = t
        t.start()

    def on_estimate(self, serial, size):
        if serial != self.est_serial or size is None:
            return
        txt = self.facts.text().replace("estimating the file size...", f"about {encode.human(size)} (an estimate)")
        self.facts.setText(txt)

    def on_estimate_finished(self):
        t, self.est_thread = self.est_thread, None
        if t:
            t.wait()
            t.deleteLater()

    # ---------- making
    def choose_folder(self):
        d = QFileDialog.getExistingDirectory(self, "Where should the results go?", self.out_dir or os.path.expanduser("~"))
        if d:
            self.out_dir = d
            self.where_dir.setChecked(True)
            self.dir_btn.setText(f"Folder: {os.path.basename(d)}")

    def update_buttons(self):
        busy = self.make_thread is not None
        j = self.job()
        ok = j is not None and self.end.value() > self.start.value() and not busy
        self.make_btn.setEnabled(ok)
        self.make_all_btn.setEnabled(len(self.jobs) > 1 and not busy)
        self.make_all_btn.setText(f"Make all ({len(self.jobs)})" if len(self.jobs) > 1 else "Make all")
        self.cancel_btn.setVisible(busy)
        for w in (self.add_btn, self.remove_btn, self.clear_btn):
            w.setEnabled(not busy)
        has = bool(j and j.result and os.path.exists(j.result))
        self.play_btn.setEnabled(has and j.result.lower().endswith((".gif", ".webp")))
        self.open_btn.setEnabled(has)
        self.folder_btn.setEnabled(has)
        self.play_btn.setText("Back to the video" if self.preview.movie else "Play the result")

    def make(self, indices):
        indices = [i for i in indices if i is not None and 0 <= i < len(self.jobs)]
        if not indices or self.make_thread is not None:
            return
        if self.est_thread:
            self.est_thread.cancel()
        folder = self.out_dir if (self.where_dir.isChecked() and self.out_dir) else None
        work = []
        for i in indices:
            j = self.jobs[i]
            j.state, j.error, j.note = "waiting", "", ""
            self.refresh_item(i)
            work.append((i, j, self.options_for(j)))
        self.make_thread = MakeThread(work, folder)
        t = self.make_thread
        t.started_one.connect(self.on_started)
        t.progress.connect(lambda f: (self.bar.setValue(int(f * 1000)), None))
        t.one_done.connect(self.on_done)
        t.one_failed.connect(self.on_failed)
        t.finished.connect(self.on_make_finished)
        self.bar.setVisible(True)
        self.bar.setValue(0)
        t.start()
        self.update_buttons()

    def on_started(self, i):
        self.jobs[i].state = "working"
        self.refresh_item(i)
        self.status.setText(f"Making {os.path.basename(self.jobs[i].path)}...")

    def on_done(self, i, r):
        j = self.jobs[i]
        j.state, j.result, j.note = "done", r.path, r.note
        self.refresh_item(i)
        self.status.setText(f"Saved {os.path.basename(r.path)} ({encode.human(r.size)})" + (f". {r.note}" if r.note else ""))
        if r.note and "Could not" in r.note:
            QMessageBox.information(self, "Bigger than your limit", r.note)

    def on_failed(self, i, msg):
        j = self.jobs[i]
        j.state, j.error = "failed", msg
        self.refresh_item(i)
        self.status.setText(f"{os.path.basename(j.path)}: {msg}")
        QMessageBox.warning(self, "Could not make it", f"{os.path.basename(j.path)}\n\n{msg}")

    def on_make_finished(self):
        t, self.make_thread = self.make_thread, None
        if t:
            t.wait()
            t.deleteLater()
        for i, j in enumerate(self.jobs):                      # anything stopped halfway goes back to waiting
            if j.state == "working":
                j.state = "waiting"
                self.refresh_item(i)
        self.bar.setVisible(False)
        self.update_buttons()
        self.opts_changed()

    def stop_make(self):
        if self.make_thread:
            self.make_thread.cancel()
            self.status.setText("Stopping...")

    # ---------- the result
    def toggle_play(self):
        if self.preview.movie:
            self.stop_movie()
            self.load_frame()
            return
        j = self.job()
        if not (j and j.result and os.path.exists(j.result)):
            return
        mv = QMovie(j.result)
        if not mv.isValid():
            QMessageBox.information(self, "Play", "This window cannot play that file. Use \"Open\" to see it in your viewer or browser.")
            return
        self.preview.movie = mv
        mv.frameChanged.connect(lambda *_: self.preview.set_pixmap(mv.currentPixmap(), (mv.currentPixmap().width(), mv.currentPixmap().height())))
        mv.start()
        self.update_buttons()

    def stop_movie(self):
        mv = self.preview.movie
        if mv:
            mv.stop()
            self.preview.movie = None
            j = self.job()
            if j:
                self.preview.src = (j.info.width, j.info.height)
        self.update_buttons()

    def open_result(self, folder):
        j = self.job()
        if not (j and j.result):
            return
        target = os.path.dirname(j.result) if folder else j.result
        QDesktopServices.openUrl(QUrl.fromLocalFile(target))

    # ---------- help
    def tips(self):
        QMessageBox.information(self, "Tips for small, good-looking GIFs", (
            "• Shorter is smaller: pick just the moment you need (2-6 seconds is ideal).\n"
            "• Width matters most: 480 px is a good size; every doubling makes the file about 4 times bigger.\n"
            "• 12-15 pictures per second looks smooth enough for most clips.\n"
            "• Crop away what you do not need: a smaller picture means a smaller file.\n"
            "• WebP is usually much smaller than GIF with better colours (most browsers, phones and chat apps show it; a few older programs do not).\n"
            "• Tick \"Keep under\" and ClipLoop shrinks the picture size (then frame rate and colours) until the file fits, for example 8 MB or 25 MB limits of chat apps.\n"
            "• The size shown is an estimate from a short sample; the real file can differ by some tens of percent."))

    def about(self):
        QMessageBox.about(self, "About ClipLoop", f"ClipLoop {__version__}\nTurns video clips into GIF, WebP or APNG animations.\n"
                          "Everything happens on your computer; nothing is uploaded.\nVideo handling by FFmpeg.")

    def closeEvent(self, e):
        self._built = False
        self.frame_timer.stop()
        self.est_timer.stop()
        if self.make_thread:
            if QMessageBox.question(self, "Stop?", "ClipLoop is still working. Stop and close?") != QMessageBox.Yes:
                self._built = True
                e.ignore()
                return
            self.make_thread.cancel()
            self.make_thread.wait(15000)
        if self.est_thread:
            self.est_thread.cancel()
            self.est_thread.wait(15000)
        self.loader.stop()
        self.stop_movie()
        self.save_settings()
        super().closeEvent(e)


def run():
    app = QApplication(sys.argv)
    app.setApplicationName("ClipLoop")
    theme.init(QSettings(ORG, ORG))
    w = MainWindow()
    w.show()
    return app.exec()
