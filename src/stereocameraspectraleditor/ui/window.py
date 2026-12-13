from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pyqtgraph as pg
from PySide6 import QtCore as C
from PySide6 import QtWidgets as W

from ..core.dsp import WINDOW, overview
from ..core.editor import Editor
from ..core.store import HARMONIC, MEDIAN, PAINT, PHASE


class SelectionBox(W.QGraphicsRectItem):
    """Approximate the inward fades with nested translucent fills."""

    margins = None

    def paint(self, painter, option, widget=None):
        if not self.margins:
            return super().paint(painter, option, widget)
        dx, bottom, top = self.margins
        rect = self.rect()
        painter.save()
        for i in range(16):
            t = i / 16
            painter.fillRect(
                rect.adjusted(dx * t, bottom * t, -dx * t, -top * t),
                pg.mkColor(255, 195, 70, 3),
            )
        painter.setPen(self.pen())
        painter.setBrush(C.Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.restore()


class RegionView(pg.ViewBox):
    selected = C.Signal(object)

    def mouseDragEvent(self, event, axis=None):
        if event.button() != C.Qt.MouseButton.LeftButton or axis is not None:
            return super().mouseDragEvent(event, axis)
        event.accept()
        a = self.mapToView(event.buttonDownPos())
        b = self.mapToView(event.pos())
        self.selected.emit(C.QRectF(a, b).normalized())


class Window(W.QMainWindow):
    def __init__(self, path):
        super().__init__()
        self.setWindowTitle("Stereo Camera Spectral Editor")
        self.resize(1100, 720)
        self.pool = ThreadPoolExecutor(1)
        self.editor = self.pool.submit(Editor, path).result()
        self.images = {}
        self.sid = None
        self.pending = None
        self.buffering = W.QLabel()
        self.statusBar().addPermanentWidget(self.buffering)
        body = W.QWidget()
        self.setCentralWidget(body)
        layout = W.QVBoxLayout(body)

        def row():
            bar = W.QHBoxLayout()
            layout.addLayout(bar)
            return bar

        def button(bar, title, fn):
            btn = W.QPushButton(title)
            btn.clicked.connect(lambda: fn())
            bar.addWidget(btn)
            return btn

        top = row()
        button(top, "Open…", self.choose)
        self.files = W.QComboBox()
        top.addWidget(self.files, 1)
        self.files.currentIndexChanged.connect(self.switch)
        button(top, "Close", self.close_file)
        button(top, "Render WAV…", self.export)
        layout.addWidget(
            W.QLabel(
                "Drag a rectangle in either view to select • Scroll to zoom • Right-click for view options"
            )
        )
        self.views = []
        for j, label in enumerate(("Frequency (Hz)", "Stereo (−1 left, +1 right)")):
            box = RegionView()
            plot = pg.PlotWidget(viewBox=box)
            layout.addWidget(plot, 1)
            plot.setLabel("left", label)
            plot.getAxis("left").setWidth(75)
            plot.setLabel("bottom", "Time (s)")
            if j:
                plot.setXLink(self.views[0][0])
            img = pg.ImageItem(axisOrder="row-major")
            img.setColorMap(pg.colormap.get("viridis"))
            plot.addItem(img)
            roi = SelectionBox()
            roi.setPen(pg.mkPen("#ffcf62", width=2))
            roi.setBrush(pg.mkBrush(255, 195, 70, 32))
            roi.setAcceptedMouseButtons(C.Qt.MouseButton.NoButton)
            plot.addItem(roi)
            cursor = pg.InfiniteLine(0, pen="w", movable=False)
            plot.addItem(cursor)
            box.selected.connect(lambda rect, j=j: self.select(j, rect))
            self.views.append((plot, img, roi, cursor))
        transport = row()
        self.mode = W.QComboBox()
        self.mode.addItems(["edited", "original", "solo", "inverse", "preview"])
        transport.addWidget(self.mode)
        button(transport, "Play range", lambda: self.play(False))
        button(transport, "Play all", lambda: self.play(True))
        button(transport, "Stop", lambda: self.job(self.editor.stop))
        self.resume_button = button(
            transport, "Resume", lambda: self.job(lambda: self.editor.resume(self.sid))
        )
        self.resume_button.setEnabled(False)
        button(transport, "Reset selection", self.reset)
        self.info = W.QLabel()
        transport.addWidget(self.info, 1)
        methods = row()
        methods.addWidget(W.QLabel("Restoration method"))
        self.method = W.QComboBox()
        self.method.addItem("Spectral Inpainting", PAINT)
        self.method.addItem("Temporal Median", MEDIAN)
        self.method.addItem("Phase-Refined Inpainting", PHASE)
        self.method.addItem("Harmonic Inpainting", HARMONIC)
        for i, tip in enumerate(
            (
                "Predict from nearby spectral frames",
                "Suppress brief transients",
                "Align phase across multiple resolutions",
                "Track sustained notes using surviving harmonics",
            )
        ):
            self.method.setItemData(i, tip, C.Qt.ItemDataRole.ToolTipRole)
        methods.addWidget(self.method)
        self.auto_match = W.QCheckBox("Auto Match")
        self.auto_match.setChecked(True)
        methods.addWidget(self.auto_match)
        methods.addWidget(W.QLabel("Restore Gain"))
        self.gain = W.QDoubleSpinBox()
        self.gain.setRange(-12, 12)
        self.gain.setSingleStep(0.5)
        self.gain.setSuffix(" dB")
        methods.addWidget(self.gain)
        self.method.currentIndexChanged.connect(self.level_controls)
        methods.addStretch()
        button(methods, "Apply method to all restorations", self.bulk)
        controls = row()
        self.strength = []
        for name, value in [("Remove", 1), ("Restore", 0.5)]:
            controls.addWidget(W.QLabel(name))
            spin = W.QDoubleSpinBox()
            spin.setRange(0, 1)
            spin.setSingleStep(0.05)
            spin.setValue(value)
            controls.addWidget(spin)
            self.strength.append(spin)
        controls.addWidget(W.QLabel("Feather"))
        self.feather = W.QSpinBox()
        self.feather.setRange(0, 100)
        self.feather.setSuffix("%")
        self.feather.setToolTip(
            "Soften time, frequency and stereo edges inside this edit. 0% keeps the original boundaries."
        )
        self.feather.valueChanged.connect(lambda: self.draw() if self.sid else None)
        controls.addWidget(self.feather)
        button(controls, "Commit", lambda: self.change("commit"))
        self.edits = W.QComboBox()
        controls.addWidget(self.edits, 1)
        self.edits.activated.connect(self.load_edit)
        button(controls, "Update", lambda: self.change("update"))
        button(controls, "Delete", lambda: self.change("delete"))
        self.timer = C.QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(20)

    def job(self, fn, done=None):
        if self.pending:
            return
        self.centralWidget().setEnabled(False)
        self.statusBar().showMessage("Working…")
        self.pending = self.pool.submit(fn), done

    def tick(self):
        if self.pending and self.pending[0].done():
            future, done = self.pending
            self.pending = None
            self.centralWidget().setEnabled(True)
            self.statusBar().clearMessage()
            try:
                result = future.result()
                if done:
                    done(result)
            except Exception as exc:  # noqa: BLE001 - surface worker failures in the status bar
                self.statusBar().showMessage(str(exc))
        p = self.editor.player
        self.buffering.setText(
            f"Preparing audio… {p.progress:.0%}" if p.preparing else ""
        )
        if self.sid in self.editor.sessions and self.session.overload:
            self.session.overload = False
            self.statusBar().showMessage(
                "Peak above 0 dBFS — lower Restore Gain to avoid clipping", 10000
            )
        if p.error:
            self.statusBar().showMessage(str(p.error))
            p.error = None
        ready = self.editor.can_resume(self.sid)
        self.resume_button.setEnabled(ready)
        if self.sid and (p.active == self.sid or ready):
            seconds = p.position / self.session.meta.rate
            if p.active and not p.preparing:
                seconds = max(p.begin / self.session.meta.rate, seconds - p.latency)
            for *_, cursor in self.views:
                cursor.setValue(seconds)

    @property
    def session(self):
        return self.editor.sessions[self.sid]

    def choose(self):
        path = W.QFileDialog.getOpenFileName(self, "Open stereo recording")[0]
        if path:
            self.open(path)

    def open(self, path):
        def read():
            self.editor.stop()
            sid, _ = self.editor.open_session(path)
            return sid, overview(self.editor.sessions[sid].file)

        def add(result):
            sid, data = result
            self.images[sid] = data
            if self.files.findData(sid) < 0:
                self.files.addItem(Path(path).name, sid)
            self.files.setCurrentIndex(self.files.findData(sid))

        self.job(read, add)

    def close_file(self):
        if self.sid:
            sid = self.sid

            def done(_):
                del self.images[sid]
                self.files.removeItem(self.files.currentIndex())

            self.job(lambda: self.editor.close_session(sid), done)

    def switch(self):
        self.sid = self.files.currentData()
        self.edits.clear()
        self.info.clear()
        for j, (plot, img, roi, cursor) in enumerate(self.views):
            roi.setVisible(bool(self.sid))
            cursor.setValue(0)
            if not self.sid:
                img.clear()
                continue
            m = self.session.meta
            rect = C.QRectF(0, -1 if j else 0, m.duration, 2 if j else m.rate / 2)
            img.setImage(self.images[self.sid][j], levels=(-80, 0))
            img.setRect(rect)
            plot.setRange(rect, padding=0)
        if self.sid:
            self.refresh()

    def bulk(self):
        if self.sid:
            sid, method = self.sid, self.method.currentData()
            self.job(
                lambda: self.editor.set_restoration_method(sid, method),
                lambda _: self.refresh(),
            )

    def refresh(self):
        self.edits.clear()
        self.edits.addItem("New edit")
        self.load_edit()
        for e in self.editor.get_edits(self.sid):
            self.edits.addItem(
                f"#{e.id}   {e.selection.start / self.session.meta.rate:.3f} s · {e.restoration_method}",
                e,
            )
        self.draw()

    def draw(self):
        v = self.session.selection
        rate = self.session.meta.rate
        a, b = v.start / rate, v.end / rate
        amount = self.feather.value() / 100
        for (_, _, roi, _), (low, high), limits, width in zip(
            self.views,
            (v.frequency, v.stereo),
            ((0, rate / 2), (-1, 1)),
            (4 * rate / WINDOW, 0.1),
        ):
            dx = min((b - a) / 2, max(0.003, 0.04 * amount))
            dy = min((high - low) / 2, width * amount)
            roi.margins = (
                (dx, dy if low > limits[0] else 0, dy if high < limits[1] else 0)
                if amount
                else None
            )
            roi.update()
            roi.setRect(a, low, b - a, high - low)
        self.info.setText(
            f"{a:.3f}–{b:.3f} s   {v.frequency[0]:.0f}–{v.frequency[1]:.0f} Hz   {v.stereo[0]:+.2f} to {v.stereo[1]:+.2f}"
        )

    def select(self, j, r):
        if not self.sid:
            return
        v = self.session.selection
        m = self.session.meta
        ranges = [v.frequency, v.stereo]
        ranges[j] = (
            max(-1 if j else 0, r.top()),
            min(1 if j else m.rate / 2, r.bottom()),
        )
        try:
            self.editor.set_selection(
                self.sid, max(0, r.left()), min(m.duration, r.right()), *ranges
            )
        except ValueError:
            return
        self.draw()

    def reset(self):
        if self.sid:
            self.editor.set_selection(self.sid, 0, self.session.meta.duration)
            self.draw()

    def play(self, all_audio):
        if not self.sid:
            return
        v = self.session.selection
        m = self.session.meta
        times = (0, m.duration) if all_audio else (v.start / m.rate, v.end / m.rate)
        args = (
            self.sid,
            *times,
            self.mode.currentText(),
            *(s.value() for s in self.strength),
        )
        e = self.edits.currentData()
        method = self.method.currentData()
        feather = self.feather.value() / 100
        levels = {
            "auto_match": self.auto_match.isChecked() and method != MEDIAN,
            "restore_gain_db": self.gain.value() if method != MEDIAN else 0,
        }
        self.job(
            lambda: self.editor.play(
                *args,
                feather=feather,
                **levels,
                restoration_method=method,
                replace_id=e.id if e else None,
            )
        )

    def level_controls(self):
        for widget in (self.auto_match, self.gain):
            widget.setEnabled(self.method.currentData() != MEDIAN)

    def load_edit(self):
        e = self.edits.currentData()
        if e:
            self.method.setCurrentIndex(self.method.findData(e.restoration_method))
            self.session.selection = e.selection
            self.strength[0].setValue(e.removal)
            self.strength[1].setValue(e.restoration)
            self.feather.setValue(round(e.feather * 100))
            self.auto_match.setChecked(e.auto_match)
            self.gain.setValue(e.restore_gain_db)
            self.draw()

        else:
            self.method.setCurrentIndex(0)
            self.strength[0].setValue(1)
            self.strength[1].setValue(0.5)
            self.feather.setValue(0)
            self.auto_match.setChecked(True)
            self.gain.setValue(0)

    def change(self, action):
        method = self.method.currentData()
        feather = self.feather.value() / 100
        levels = {
            "auto_match": self.auto_match.isChecked() and method != MEDIAN,
            "restore_gain_db": self.gain.value() if method != MEDIAN else 0,
        }
        if not self.sid:
            return
        e = self.edits.currentData()
        sid = self.sid
        args = (self.session.selection, *(s.value() for s in self.strength))

        def apply():
            if action == "commit":
                self.editor.commit_edit(
                    sid, *args, feather=feather, **levels, restoration_method=method
                )
            elif not e:
                raise ValueError("Choose an edit first")
            elif action == "update":
                self.editor.update_edit(
                    sid,
                    e.id,
                    *args,
                    feather=feather,
                    **levels,
                    restoration_method=method,
                )
            else:
                self.editor.delete_edit(sid, e.id)

        self.job(apply, lambda _: self.refresh())

    def export(self):
        if self.sid:
            path = W.QFileDialog.getSaveFileName(
                self, "New WAV file", "", "WAV (*.wav)"
            )[0]
            if path:
                self.job(lambda: self.editor.render(self.sid, path))

    def closeEvent(self, event):
        self.timer.stop()
        self.pool.submit(self.editor.close).result()
        self.pool.shutdown()
        event.accept()
