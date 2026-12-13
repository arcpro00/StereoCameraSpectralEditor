import sys
from collections import OrderedDict
from concurrent.futures import CancelledError
from contextvars import ContextVar
from dataclasses import dataclass
from pathlib import Path
from subprocess import run
from tempfile import TemporaryDirectory, TemporaryFile
from threading import RLock

import numpy as np
import soundfile as sf

from . import advanced as adv
from .dsp import CONTEXT, HOP, anchor, component, gaussian_ramp
from .levels import reference
from .store import ADVANCED, PAINT, Edit, EditStore, Selection, version

cancel_processing = ContextVar("cancel_processing", default=None)


@dataclass(frozen=True)
class Metadata:
    rate: int
    frames: int
    channels: int = 2

    @property
    def duration(self):
        return self.frames / self.rate


def ffmpeg_path():
    """Use the signed helper in frozen builds and PATH during development."""
    if getattr(sys, "frozen", False):
        return str(Path(sys._MEIPASS) / "ffmpeg")
    return "ffmpeg"


def source(path, temp):
    try:
        return sf.SoundFile(path)
    except sf.LibsndfileError:
        wav = Path(temp) / "audio.wav"
        run(
            [
                ffmpeg_path(),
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
        self.overload = False
        self.revision = 0
        self.anchors = OrderedDict()
        self.repairs = OrderedDict()
        self.spill = None
        self.offsets = {}

    def clear_repairs(self):
        self.repairs.clear()
        self.offsets.clear()
        if self.spill is not None:
            self.spill.close()
            self.spill = None

    def trim_repairs(self):
        while len(self.repairs) > 48:
            key, value = self.repairs.popitem(last=False)
            if len(key) != 3 or key in self.offsets:
                continue
            # Retain only committed tiles on disk, never temporary previews.
            edit, extra, _ = key
            if extra or self.store.edits.get(edit.id) != edit:
                continue
            if self.spill is None:
                self.spill = TemporaryFile(dir=self.temp.name)  # noqa: SIM115 - owned until invalidation or session close
            pos = self.spill.seek(0, 2)
            np.save(self.spill, value, allow_pickle=False)
            self.offsets[key] = pos

    def close(self):
        if hasattr(self, "repairs"):
            self.clear_repairs()
        self.file.close()
        self.temp.cleanup()

    def invalidate(self, *changes):
        self.revision += 1
        self.anchors.clear()
        self.clear_repairs()
        # Later stages may read context from a changed earlier stage.
        for e in changes:
            a, b = e.selection.start, e.selection.end
            for later in sorted(self.store.edits.values(), key=lambda x: x.edit_order):
                s = later.selection
                if (
                    later.enabled
                    and later.edit_order > e.edit_order
                    and (later.restoration_method in ADVANCED or later.auto_match)
                ):
                    margin = max(adv.TILE + adv.PAD, adv.context(s, self.meta.rate))
                    if s.start - margin < b and s.end + margin > a:
                        a, b = min(a, s.start), max(b, s.end)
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

    def advanced_delta(self, e, left, x, extra, memo):
        s = e.selection
        rate = self.meta.rate

        def prior(a, b):
            lo = a // HOP * HOP
            return self.process(lo, b, extra, e.edit_order, memo)[a - lo :]

        # A later preview cannot influence the input to this edit.
        if extra and extra.edit_order >= e.edit_order:
            extra = None
        key = (e, extra)
        out = np.zeros_like(x)
        for k in range(
            max(s.start, left) // adv.TILE,
            (min(s.end, left + len(x)) - 1) // adv.TILE + 1,
        ):
            start = k * adv.TILE
            tile = (e, extra, k)
            if tile in self.offsets and tile not in self.repairs:
                self.spill.seek(self.offsets[tile])
                self.repairs[tile] = np.load(self.spill, allow_pickle=False)
            if tile not in self.repairs:
                if key not in self.repairs:
                    width = (
                        max(round(0.2 * rate), CONTEXT + HOP)
                        if e.restoration_method == PAINT
                        else adv.context(s, rate)
                    )
                    a = max(0, s.start - width)
                    b = min(self.meta.frames, s.end + width)
                    before = prior(a, s.start) if a < s.start else x[:0]
                    after = prior(s.end, b) if b > s.end else x[:0]
                    if e.restoration_method == PAINT:
                        edges = []
                        for pos, is_left in (
                            (s.start // HOP * HOP - CONTEXT, True),
                            ((s.end + HOP - 1) // HOP * HOP, False),
                        ):
                            if 0 <= pos and pos + CONTEXT <= self.meta.frames:
                                samples = before if is_left else after
                                offset = pos - (a if is_left else s.end)
                                edges.append(
                                    anchor(
                                        samples[offset : offset + CONTEXT],
                                        pos,
                                        rate,
                                        is_left,
                                    )
                                )
                    else:
                        edges = {}
                        for n in adv.SIZES:
                            pair = (
                                adv.boundary(before, n, a, True),
                                adv.boundary(after, n, s.end, False),
                            )
                            if any(v is not None for v in pair):
                                edges[n] = pair
                    refs = (
                        (reference(before, True, rate), reference(after, False, rate))
                        if e.auto_match
                        else (None, None)
                    )
                    self.repairs[key] = edges, refs
                edges, refs = self.repairs[key]
                self.repairs.move_to_end(key)
                if not edges:
                    self.trim_repairs()
                    return component(
                        x, left, rate, s, e.removal, e.restoration, feather=e.feather
                    )
                samples = prior(start - adv.PAD, start + adv.TILE + adv.PAD)
                self.repairs[tile] = adv.repair(
                    samples,
                    start - adv.PAD,
                    rate,
                    e,
                    edges,
                    cancel_processing.get(),
                    refs,
                )
            self.repairs.move_to_end(tile)
            a = max(left, s.start, start)
            b = min(left + len(x), s.end, start + adv.TILE)
            t = np.arange(a, b)
            d = np.minimum(t - s.start + 1, s.end - t)
            width = min(max(0.003, 0.04 * e.feather) * rate, (s.end - s.start + 1) // 2)
            fade = (
                gaussian_ramp(d, width)
                if e.feather
                else np.clip(d / max(1, rate * 0.003), 0, 1)
            )
            out[a - left : b - left] = (
                self.repairs[tile][a - start : b - start] * fade[:, None]
            )
            self.trim_repairs()
        return out

    def process(self, a, b, extra=None, limit=None, memo=None):
        if memo is None:
            memo = self.anchors if extra is None else {}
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
            stages.append((e, left, right))
            limit = e.edit_order
            # Only outputs inside the edit require additional input context.
            left = min(left, max(left, e.selection.start) // HOP * HOP - CONTEXT)
            right = max(
                right, (min(right, e.selection.end) + HOP - 1) // HOP * HOP + CONTEXT
            )
        x = self.read(left, right)
        for e, output_start, output_end in reversed(stages):
            check = cancel_processing.get()
            if check and check():
                raise CancelledError
            if (
                (
                    e.restoration_method in ADVANCED
                    or (e.restoration_method == PAINT and e.auto_match)
                )
                and e.removal
                and e.restoration
            ):
                x -= self.advanced_delta(e, left, x, extra, memo)
                x = x[output_start - left : output_end - left]
                left = output_start
                continue
            anchors = None
            if e.restoration_method == PAINT and e.restoration and e.removal:
                if e.id not in memo:
                    points = []
                    before = e.selection.start // HOP * HOP - CONTEXT
                    after = (e.selection.end + HOP - 1) // HOP * HOP
                    for start, is_left in ((before, True), (after, False)):
                        if 0 <= start and start + CONTEXT <= self.meta.frames:
                            # Inside the requested output we already have the exact
                            # result of every preceding stage at this boundary.
                            if a <= start and start + CONTEXT <= b:
                                samples = x[start - left : start - left + CONTEXT]
                            else:
                                samples = self.process(
                                    start, start + CONTEXT, extra, e.edit_order, memo
                                )
                            points.append(
                                anchor(samples, start, self.meta.rate, is_left)
                            )
                    memo[e.id] = points
                    if memo is self.anchors and len(memo) > 256:
                        memo.popitem(last=False)
                anchors = memo[e.id]
            # Bound the transform to affected frames plus hop-aligned context.
            lo = max(0, (e.selection.start - left) // HOP * HOP - CONTEXT)
            hi = min(len(x), (e.selection.end - left + HOP - 1) // HOP * HOP + CONTEXT)
            x[lo:hi] -= component(
                x[lo:hi],
                left + lo,
                self.meta.rate,
                e.selection,
                e.removal,
                e.restoration * 10 ** (e.restore_gain_db / 20)
                if anchors and e.restore_gain_db
                else e.restoration,
                anchors=anchors,
                feather=e.feather,
            )
            x = x[output_start - left : output_end - left]
            left = output_start
        return x.copy() if stages else x

    def prepare_cluster(self, k):
        # Group short, dense repairs so their anchors can share one forward pass.
        with self.lock:
            if (self.id, k, 1) in self.cache:
                return
            edits = self.store.query(
                k * self.size, min((k + 1) * self.size, self.meta.frames)
            )
            if len(edits) < 4:
                return
            lo = (
                max(0, min(e.selection.start for e in edits) - CONTEXT - HOP)
                // self.size
            )
            hi = min(
                self.meta.frames, max(e.selection.end for e in edits) + CONTEXT + HOP
            )
            hi = min(self.meta.frames, ((hi + self.size - 1) // self.size) * self.size)
            a = lo * self.size
            if hi - a > min(16 * self.size, 131072):
                return
            result = self.process(a, hi)
            for j in self.store.span(a, hi):
                offset = j * self.size - a
                self.cache[self.id, j, 1] = result[offset : offset + self.size].copy()
                if len(self.cache) > 64:
                    self.cache.popitem(last=False)

    def chunk(self, k, mode, selection, params):
        a = k * self.size
        b = min(a + self.size, self.meta.frames)
        if mode == "original":
            return self.read(a, b)
        if mode == "preview":
            removal, restore, method, feather, levels, replace_id = params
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
                    feather,
                    **levels,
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
            block = x[max(0, a - k * self.size) : b - k * self.size]
            if mode in ("edited", "preview") and np.any(abs(block) > 1):
                self.overload = True
            yield block
