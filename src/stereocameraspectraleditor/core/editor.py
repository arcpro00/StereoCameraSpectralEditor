from concurrent.futures import CancelledError
from pathlib import Path
from threading import Timer

import numpy as np

from . import render as exporter
from .audio import Session, cancel_processing
from .player import Player
from .store import MEDIAN, Selection, database, version


def bounds(pair, low, high):
    a, b = map(float, pair)
    if not low <= a < b <= high:
        raise ValueError(f"Expected increasing range within {low} to {high}")
    return a, b


def levels(auto_match, restore_gain_db):
    if (
        type(auto_match) is not bool
        or type(restore_gain_db) not in (int, float)
        or not -12 <= restore_gain_db <= 12
    ):
        raise ValueError("Expected Auto Match boolean and Restore Gain within ±12 dB")
    return {"auto_match": auto_match, "restore_gain_db": float(restore_gain_db)}


def validate_feather(value):
    if not isinstance(value, (int, float)) or not 0 <= value <= 1:
        raise ValueError("Feather must be between 0 and 1")
    return float(value)


def strengths(removal, restoration):
    if not (0 <= removal <= 1 and 0 <= restoration <= 1):
        raise ValueError("Strengths must be within 0–1")
    return float(removal), float(restoration)


def interval(m, start, end):
    a, b = bounds((start, end), 0, m.duration)
    return bounds_frames(m, round(a * m.rate), round(b * m.rate))


def bounds_frames(m, a, b):
    if type(a) != int or type(b) != int or not 0 <= a < b <= m.frames:
        raise ValueError("Invalid sample interval")
    return a, b


class Editor:
    def __init__(self, path, chunk_size=8192, player=None):
        if type(chunk_size) != int or chunk_size <= 0 or chunk_size % 256:
            raise ValueError("Chunk size must be a positive multiple of 256")
        self.db = database(path)
        self.sessions = {}
        self.paths = {}
        self.size = chunk_size
        self.player = player or Player()
        self.warmer = None

    def _cancel_warm(self):
        if self.warmer:
            self.warmer.cancel()
            self.warmer.join()
            self.warmer = None

    def _warm(self, s, *changes):
        # Coalesce successive edits. Never wait for a worker under s.lock.
        self._cancel_warm()

        def prepare():
            cancel_processing.set(timer.finished.is_set)
            try:
                warm()
            except CancelledError:
                return

        def warm():
            candidates = [s.selection.start // s.size]
            if self.can_resume(s.id):
                candidates.insert(0, self.player.position // s.size)
            for e in changes:
                candidates.extend(s.store.span(e.selection.start, e.selection.end)[:64])
            for k in list(dict.fromkeys(candidates))[:64]:
                if timer.finished.is_set() or self.player.active is not None:
                    return
                with s.lock:
                    if s.store.buckets[k]:
                        s.prepare_cluster(k)
                        s.chunk(k, "edited", s.selection, ())

        timer = Timer(0.35, prepare)
        timer.daemon = True
        self.warmer = timer
        timer.start()

    def open_session(self, path):
        path = Path(path).resolve(strict=True)
        if path in self.paths:
            s = self.sessions[self.paths[path]]
        else:
            if len(self.sessions) >= 5:
                raise ValueError("Close a session first")
            s = Session(path, self.db, self.size)
            self.sessions[s.id] = s
            self.paths[path] = s.id
        return s.id, s.meta

    def close_session(self, sid):
        self._cancel_warm()
        if self.player.active == sid:
            self.stop()
        if self.player.stopped and self.player.stopped[0] == sid:
            self.player.stopped = None
        self.sessions.pop(sid).close()
        self.paths = {p: i for p, i in self.paths.items() if i != sid}

    def close(self):
        self.stop()
        for sid in list(self.sessions):
            self.close_session(sid)
        self.db.close()

    def _selection(self, s, selection):
        v = selection if selection is not None else s.selection
        return Selection(
            *bounds_frames(s.meta, v.start, v.end),
            bounds(v.frequency, 0, s.meta.rate / 2),
            bounds(v.stereo, -1, 1),
        )

    def set_selection(self, sid, start, end, frequency=None, stereo=(-1, 1)):
        s = self.sessions[sid]
        if frequency is None:
            frequency = (0, s.meta.rate / 2)
        s.selection = self._selection(
            s, Selection(*interval(s.meta, start, end), frequency, stereo)
        )
        return s.selection

    def update_filter(self, sid, frequency, stereo):
        s = self.sessions[sid]
        v = s.selection
        s.selection = self._selection(s, Selection(v.start, v.end, frequency, stereo))
        return s.selection

    def set_restoration_method(self, sid, restoration_method):
        s = self.sessions[sid]
        with s.lock:
            s.store.switch(restoration_method)
            s.cache.clear()
            s.anchors.clear()
            s.clear_repairs()
            s.revision += 1
        self._warm(s, *s.store.edits.values())

    def _preview(
        self,
        s,
        removal,
        restoration,
        method,
        replace_id,
        feather,
        auto_match,
        restore_gain_db,
    ):
        version(method)
        if replace_id is not None and replace_id not in s.store.edits:
            raise KeyError(replace_id)
        return (
            *strengths(removal, restoration),
            method,
            validate_feather(feather),
            levels(auto_match, restore_gain_db),
            replace_id,
        )

    def play(
        self,
        sid,
        start,
        end,
        mode="edited",
        removal=1,
        restoration=0,
        *,
        restoration_method=MEDIAN,
        feather=0.0,
        auto_match=False,
        restore_gain_db=0.0,
        replace_id=None,
    ):
        if mode not in ("original", "edited", "solo", "inverse", "preview"):
            raise ValueError("Unknown playback mode")
        s = self.sessions[sid]
        self._cancel_warm()
        self.player.start(
            s,
            *interval(s.meta, start, end),
            mode,
            self._preview(
                s,
                removal,
                restoration,
                restoration_method,
                replace_id,
                feather,
                auto_match,
                restore_gain_db,
            ),
        )

    def stop(self):
        self.player.stop()

    def can_resume(self, sid):
        stopped = self.player.stopped
        if not stopped or stopped[0] != sid or self.player.active is not None:
            return False
        replace_id = stopped[4][-1]
        return (
            stopped[3] != "preview"
            or replace_id is None
            or replace_id in self.sessions[sid].store.edits
        )

    def resume(self, sid):
        """Restart stopped playback at the next unwritten frame of this session."""
        if not self.can_resume(sid):
            raise ValueError("No stopped playback for this session")
        _, start, end, mode, params = self.player.stopped
        self._cancel_warm()
        self.player.start(self.sessions[sid], start, end, mode, params)

    def preview_edit(
        self,
        sid,
        selection=None,
        removal=1,
        restoration=0,
        *,
        restoration_method=MEDIAN,
        feather=0.0,
        auto_match=False,
        restore_gain_db=0.0,
        replace_id=None,
    ):
        s = self.sessions[sid]
        v = self._selection(s, selection)
        return np.concatenate(
            list(
                s.blocks(
                    v.start,
                    v.end,
                    "preview",
                    self._preview(
                        s,
                        removal,
                        restoration,
                        restoration_method,
                        replace_id,
                        feather,
                        auto_match,
                        restore_gain_db,
                    ),
                    v,
                )
            )
        )

    def commit_edit(
        self,
        sid,
        selection=None,
        removal=1,
        restoration=0,
        *,
        restoration_method=MEDIAN,
        feather=0.0,
        auto_match=False,
        restore_gain_db=0.0,
    ):
        s = self.sessions[sid]
        with s.lock:
            e = s.store.save(
                self._selection(s, selection),
                *strengths(removal, restoration),
                method=restoration_method,
                feather=validate_feather(feather),
                **levels(auto_match, restore_gain_db),
            )
            s.invalidate(e)
        self._warm(s, e)
        return e

    def get_edits(self, sid):
        return sorted(
            self.sessions[sid].store.edits.values(), key=lambda e: e.edit_order
        )

    def update_edit(
        self,
        sid,
        i,
        selection=None,
        removal=None,
        restoration=None,
        enabled=None,
        *,
        restoration_method=None,
        feather=None,
        auto_match=None,
        restore_gain_db=None,
    ):
        s = self.sessions[sid]
        with s.lock:
            old = s.store.edits[i]
            if enabled is None:
                enabled = old.enabled
            if type(enabled) != bool:
                raise ValueError("Expected boolean enabled")
            params = strengths(
                old.removal if removal is None else removal,
                old.restoration if restoration is None else restoration,
            )
            e = s.store.save(
                self._selection(s, old.selection if selection is None else selection),
                *params,
                enabled,
                i,
                feather=old.feather if feather is None else validate_feather(feather),
                **levels(
                    old.auto_match if auto_match is None else auto_match,
                    old.restore_gain_db if restore_gain_db is None else restore_gain_db,
                ),
                method=old.restoration_method
                if restoration_method is None
                else restoration_method,
            )
            s.invalidate(old, e)
        self._warm(s, e, old)
        return e

    def delete_edit(self, sid, i):
        s = self.sessions[sid]
        with s.lock:
            old = s.store.edits[i]
            s.store.delete(i)
            s.invalidate(old)
        self._warm(s, old)

    def render(self, sid, path):
        exporter.render(self.sessions[sid], path)
