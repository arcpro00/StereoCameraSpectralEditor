from contextlib import ExitStack
from queue import Empty, Full, Queue
from tempfile import TemporaryFile
from threading import Event, Thread
from time import perf_counter

import numpy as np
import sounddevice as sd

from .audio import cancel_processing
from .store import ADVANCED


class Player:
    def __init__(self, output=sd.OutputStream):
        self.output = output
        self.thread = None
        self.cancel = Event()
        self.position = 0
        self.stopped = None
        self.error = None
        self.active = None
        self.preparing = False
        self.underruns = self.refills = self.peak_frames = 0
        self.startup = 0
        self.latency = 0

    def stop(self):
        self.cancel.set()
        if self.thread:
            self.thread.join()
        self.active = None

    def start(self, s, a, b, mode, params):
        self.stop()
        self.stopped = None
        self.cancel.clear()
        self.position = a
        self.begin = a
        self.latency = 0
        self.active = s.id
        self.error = None
        self.preparing = True
        self.progress = 0
        self.underruns = self.refills = self.peak_frames = 0
        self.started = perf_counter()
        self.thread = Thread(target=self.run, args=(s, b, mode, params), daemon=True)
        self.thread.start()

    def run(self, s, b, mode, params):
        try:
            self.stream = None
            with ExitStack() as streams:
                while self.position < b and not self.cancel.is_set():
                    self.pipeline(s, b, mode, params, streams)
        except Exception as exc:  # noqa: BLE001 - propagate worker failures to UI
            self.error = exc
        finally:
            self.preparing = False
            if self.cancel.is_set() and self.position < b and self.error is None:
                self.stopped = (s.id, self.position, b, mode, params)
            self.active = None

    def pipeline(self, s, b, mode, params, streams):
        start = self.position
        revision = s.revision
        selection = s.selection
        interactive = mode in ("preview", "solo", "inverse")
        rate = s.meta.rate
        capacity = max(2, int(rate * (0.5 if interactive else 10) / s.size))
        queue = Queue(capacity)
        abandon = Event()
        ready = Event()
        finished = Event()
        errors = []

        def cancelled():
            if revision != s.revision or (interactive and selection != s.selection):
                abandon.set()
            return abandon.is_set() or self.cancel.is_set()

        def produce():
            cancel_processing.set(cancelled)
            try:
                cursor = start
                target = min(
                    capacity,
                    max(1, round(rate * (0.1 if interactive else 0.5) / s.size)),
                )
                with ExitStack() as files:
                    spill = None
                    offsets = {}
                    # Find high-density runs even when preceded by clean audio.
                    if mode != "original":
                        span = s.store.span(start, b)
                        threshold = min(9, max(4, round(9 * 48000 / rate)))
                        buckets = s.store.buckets
                        for k in span:
                            if cancelled():
                                return
                            self.progress = (k - span.start) / len(span)
                            lo = max(start, k * s.size)
                            hi = min(b, (k + 1) * s.size)
                            with s.lock:
                                heavy = any(
                                    (e.restoration_method in ADVANCED or e.auto_match)
                                    and e.restoration
                                    for e in s.store.query(lo, hi)
                                )
                            if (
                                mode == "preview"
                                and (params[2] in ADVANCED or params[4]["auto_match"])
                                and selection.start < hi
                                and selection.end > lo
                            ):
                                heavy = True
                            # Neighboring chunks may depend on the same dense run.
                            if not heavy and (
                                max(map(len, buckets[max(0, k - 1) : k + 2]))
                                < threshold
                            ):
                                continue
                            if spill is None:
                                spill = files.enter_context(
                                    TemporaryFile(dir=s.temp.name)
                                )
                            if mode == "edited" and not heavy:
                                s.prepare_cluster(k)
                            x = next(s.blocks(lo, hi, mode, params, selection))
                            offsets[k] = spill.tell()
                            spill.write(x.tobytes())
                    while cursor < b and not cancelled():
                        k = cursor // s.size
                        end = min(b, (k + 1) * s.size)
                        then = perf_counter()
                        if k in offsets:
                            spill.seek(offsets[k])
                            count = end - cursor
                            x = np.frombuffer(
                                spill.read(count * 8), dtype="float32"
                            ).reshape(count, 2)
                        else:
                            if mode == "edited" and len(s.store.buckets[k]) >= 4:
                                s.prepare_cluster(k)
                            x = next(s.blocks(cursor, end, mode, params, selection))
                        elapsed = perf_counter() - then
                        if elapsed > 0.75 * s.size / rate:
                            target = capacity
                        put(x, target)
                        cursor = end
            except Exception as exc:  # noqa: BLE001 - forward to output worker
                errors.append(exc)
            finally:
                finished.set()
                ready.set()

        def put(x, target):
            block = np.ascontiguousarray(x, dtype="float32")
            while not cancelled():
                try:
                    queue.put(block, timeout=0.01)
                except Full:
                    continue
                depth = queue.qsize()
                self.peak_frames = max(self.peak_frames, depth * s.size)
                if depth >= target:
                    ready.set()
                return

        worker = Thread(target=produce, daemon=True)
        self.preparing = self.stream is None
        worker.start()
        try:
            while self.position < b and not cancelled():
                if self.stream is None:
                    if not ready.wait(0.01):
                        continue
                    if cancelled():
                        return
                    if errors:
                        raise errors[0]
                    self.stream = streams.enter_context(
                        self.output(
                            samplerate=rate,
                            channels=2,
                            dtype="float32",
                            latency="low" if interactive else 0.05,
                        )
                    )
                    self.latency = getattr(self.stream, "latency", 0)
                    if self.position == start:
                        self.startup = perf_counter() - self.started
                    self.preparing = False
                try:
                    x = queue.get(timeout=0.005)
                except Empty:
                    if errors:
                        raise errors[0]
                    if finished.is_set():
                        if errors:
                            raise errors[0]
                        continue
                    ready.clear()
                    if finished.is_set() or queue.full():
                        ready.set()
                    streams.close()
                    self.stream = None
                    self.preparing = True
                    self.refills += 1
                    continue
                for i in range(0, len(x), 256):
                    if cancelled():
                        return
                    block = x[i : i + 256]
                    if self.stream.write(block):
                        self.underruns += 1
                    self.position += len(block)
        finally:
            abandon.set()
            worker.join()
