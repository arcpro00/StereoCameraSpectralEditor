from collections import OrderedDict
from dataclasses import dataclass
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory
from threading import RLock

import numpy as np
import soundfile as sf

from .dsp import CONTEXT, HOP, anchor, component
from .store import PAINT, Edit, EditStore, Selection, version


@dataclass(frozen=True)
class Metadata:
    rate: int
    frames: int
    channels: int = 2

    @property
    def duration(self):
        return self.frames / self.rate


def source(path, temp):
    try:
        return sf.SoundFile(path)
    except sf.LibsndfileError:
        wav = Path(temp) / "audio.wav"
        run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-nostdin",
                "-i",
                str(path),
                "-map",
                "0:a:0",
                "-c:a",
                "pcm_f32le",
                str(wav),
            ],
            check=True,
        )
        return sf.SoundFile(wav)


class Session:
    def __init__(self, path, db, size):
        self.temp = TemporaryDirectory()
        self.file = source(path, self.temp.name)
        f = self.file
        if f.channels != 2 or f.frames <= 0:
            self.close()
            raise ValueError("Expected nonempty stereo audio")
        self.meta = m = Metadata(f.samplerate, f.frames)
        with db:
            db.execute(
                "INSERT OR IGNORE INTO sessions(path,rate,channels,frames,duration) VALUES(?,?,?,?,?)",
                (str(path), m.rate, 2, m.frames, m.duration),
            )
            self.id, rate, frames = db.execute(
                "SELECT id,rate,frames FROM sessions WHERE path=?", (str(path),)
            ).fetchone()
        if (rate, frames) != (m.rate, m.frames):
            self.close()
            raise ValueError("Source metadata has changed")
        self.store = EditStore(db, self.id, m.frames, size)
        self.size = size
        self.selection = Selection(0, m.frames, (0, m.rate / 2), (-1, 1))
        self.cache = OrderedDict()
        self.lock = RLock()

    def close(self):
        self.file.close()
        self.temp.cleanup()

    def invalidate(self, *changes):
        # Later stages may read context from a changed earlier stage.
        for e in changes:
            a, b = e.selection.start, e.selection.end
            for later in sorted(self.store.edits.values(), key=lambda x: x.edit_order):
                s = later.selection
                if (
                    later.enabled
                    and later.edit_order > e.edit_order
                    and later.restoration_method == PAINT
                    and later.restoration
                    and s.start - CONTEXT - HOP < b
                    and s.end + CONTEXT + HOP > a
                ):
                    a, b = min(a, s.start), max(b, s.end)
                if (
                    later.enabled
                    and later.edit_order > e.edit_order
                    and s.start < b + CONTEXT
                    and s.end > a - CONTEXT
                ):
                    a = max(0, a - CONTEXT)
                    b = min(self.meta.frames, b + CONTEXT)
            for k in self.store.span(a, b):
                self.cache.pop((self.id, k, 1), None)

    def read(self, a, b):
        self.file.seek(max(0, a))
        x = self.file.read(b - max(0, a), dtype="float32", fill_value=0)
        return np.pad(x, ((max(0, -a), 0), (0, 0))) if a < 0 else x

    def process(self, a, b, extra=None, limit=None, memo=None):
        if memo is None:
            memo = {}
        left, right = a, b
        stages = []
        while True:
            edits = self.store.query(max(0, left), min(self.meta.frames, right))
            if extra:
                edits = [item for item in edits if item.id != extra.id]
                if extra.selection.start < right and extra.selection.end > left:
                    edits.append(extra)
                    edits.sort(key=lambda item: item.edit_order)
            e = next(
                (e for e in reversed(edits) if limit is None or e.edit_order < limit),
                None,
            )
            if e is None:
                break
            stages.append(e)
            limit = e.edit_order
            left -= CONTEXT
            right += CONTEXT
        x = self.read(left, right)
        for e in reversed(stages):
            anchors = None
            if e.restoration_method == PAINT and e.restoration and e.removal:
                if e.id not in memo:
                    points = []
                    before = e.selection.start // HOP * HOP - CONTEXT
                    after = (e.selection.end + HOP - 1) // HOP * HOP
                    for start, is_left in ((before, True), (after, False)):
                        if 0 <= start and start + CONTEXT <= self.meta.frames:
                            samples = self.process(
                                start, start + CONTEXT, extra, e.edit_order, memo
                            )
                            points.append(
                                anchor(samples, start, self.meta.rate, is_left)
                            )
                    memo[e.id] = points
                anchors = memo[e.id]
            x -= component(
                x,
                left,
                self.meta.rate,
                e.selection,
                e.removal,
                e.restoration,
                anchors=anchors,
            )
            x = x[CONTEXT:-CONTEXT]
            left += CONTEXT
        return x.copy() if stages else x

    def chunk(self, k, mode, selection, params):
        a = k * self.size
        b = min(a + self.size, self.meta.frames)
        if mode == "original":
            return self.read(a, b)
        if mode == "preview":
            removal, restore, method, replace_id = params
            order = (
                self.store.edits[replace_id].edit_order
                if replace_id is not None
                else float("inf")
            )
            return self.process(
                a,
                b,
                Edit(
                    replace_id or 0,
                    selection,
                    removal,
                    restore,
                    order,
                    True,
                    method,
                    version(method),
                ),
            )
        if mode in ("solo", "inverse"):
            x = self.process(a - CONTEXT, b + CONTEXT)
            y = component(x, a - CONTEXT, self.meta.rate, selection, fade_edges=False)[
                CONTEXT:-CONTEXT
            ]
            return y if mode == "solo" else x[CONTEXT:-CONTEXT] - y
        key = (self.id, k, 1)
        if key not in self.cache:
            self.cache[key] = self.process(a, b)
            if len(self.cache) > 64:
                self.cache.popitem(last=False)
        self.cache.move_to_end(key)
        return self.cache[key]

    def blocks(self, a, b, mode, params, selection=None):
        for k in self.store.span(a, b):
            with self.lock:
                x = self.chunk(k, mode, selection or self.selection, params)
            yield x[max(0, a - k * self.size) : b - k * self.size]
