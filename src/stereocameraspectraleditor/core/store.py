import json
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

MEDIAN = "temporal median"
PAINT = "inpainting"
PHASE = "phase refined"
HARMONIC = "harmonic"
ADVANCED = (PHASE, HARMONIC)
VERSIONS = {MEDIAN: 1, PAINT: 2, PHASE: 3, HARMONIC: 4}


def version(method):
    if method not in VERSIONS:
        raise ValueError("Unknown restoration method")
    return VERSIONS[method]


def upgrade(db, path):
    if db.execute("PRAGMA user_version").fetchone()[0]:
        return
    if (
        str(path) != ":memory:"
        and db.execute("SELECT 1 FROM sessions LIMIT 1").fetchone()
    ):
        target = Path(f"{path}.{datetime.now():%Y%m%d-%H%M%S-%f}.bak")
        target.touch(exist_ok=False)
        with closing(sqlite3.connect(target)) as backup:
            db.backup(backup)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("PRAGMA user_version").fetchone()[0]:
            return
        for i, params in db.execute(
            "SELECT id,parameters FROM edits WHERE restoration=? AND version=1",
            (MEDIAN,),
        ).fetchall():
            if json.loads(params)["restoration"] > 0:
                db.execute(
                    "UPDATE edits SET restoration=?,version=2 WHERE id=?", (PAINT, i)
                )
        db.execute("PRAGMA user_version=1")


@dataclass(frozen=True)
class Selection:
    start: int
    end: int
    frequency: tuple
    stereo: tuple


@dataclass(frozen=True)
class Edit:
    id: int
    selection: Selection
    removal: float
    restoration: float
    edit_order: int
    enabled: bool = True
    restoration_method: str = MEDIAN
    version: int = 1
    feather: float = 0.0
    auto_match: bool = False
    restore_gain_db: float = 0.0


def database(path):
    db = sqlite3.connect(path)
    db.executescript("""
    PRAGMA foreign_keys=ON;
    CREATE TABLE IF NOT EXISTS sessions(
      id INTEGER PRIMARY KEY,path TEXT UNIQUE,rate INTEGER,channels INTEGER,
      frames INTEGER,duration REAL,created TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE TABLE IF NOT EXISTS edits(
      id INTEGER PRIMARY KEY AUTOINCREMENT,session INTEGER REFERENCES sessions(id),
      start_sample INTEGER,end_sample INTEGER,low REAL,high REAL,left_pos REAL,right_pos REAL,
      parameters TEXT,edit_order INTEGER,enabled INTEGER,
      removal TEXT DEFAULT 'attenuation', restoration TEXT DEFAULT 'temporal median',
      version INTEGER DEFAULT 1,created TEXT DEFAULT CURRENT_TIMESTAMP,
      updated TEXT DEFAULT CURRENT_TIMESTAMP);
    CREATE INDEX IF NOT EXISTS intervals ON edits(session,start_sample);
    """)
    try:
        upgrade(db, path)
    except Exception:
        db.close()
        raise
    return db


class EditStore:
    def __init__(self, db, sid, frames, size):
        self.db, self.sid, self.size = db, sid, size
        self.buckets = [set() for _ in range((frames + size - 1) // size)]
        self.edits = {}
        for row in db.execute(
            "SELECT id,start_sample,end_sample,low,high,left_pos,right_pos,parameters,edit_order,enabled,version,restoration FROM edits WHERE session=?",
            (sid,),
        ):
            i, a, b, f, g, l, r, p, n, on, v, method = row
            if v != version(method):
                raise ValueError("Unsupported processing version")
            self.index(
                Edit(
                    i,
                    Selection(a, b, (f, g), (l, r)),
                    edit_order=n,
                    enabled=bool(on),
                    restoration_method=method,
                    version=v,
                    **json.loads(p),
                )
            )

    def span(self, a, b):
        return range(a // self.size, (b - 1) // self.size + 1)

    def index(self, e, delete=False):
        for k in self.span(e.selection.start, e.selection.end):
            bucket = self.buckets[k]
            if delete:
                bucket.remove(e.id)
            else:
                bucket.add(e.id)
        if delete:
            del self.edits[e.id]
        else:
            self.edits[e.id] = e

    def query(self, a, b):
        ids = set()
        for k in self.span(a, b):
            ids.update(self.buckets[k])
        return sorted(
            (
                e
                for i in ids
                if (e := self.edits[i]).enabled
                and e.selection.start < b
                and e.selection.end > a
            ),
            key=lambda e: (e.edit_order, e.id),
        )

    def save(
        self,
        s,
        removal,
        restoration,
        enabled=True,
        i=None,
        method=MEDIAN,
        feather=0.0,
        auto_match=False,
        restore_gain_db=0.0,
    ):
        old = self.edits[i] if i is not None else None
        order = (
            old.edit_order
            if old
            else max((e.edit_order for e in self.edits.values()), default=0) + 1
        )
        args = (
            self.sid,
            s.start,
            s.end,
            *s.frequency,
            *s.stereo,
            json.dumps(
                {
                    "removal": removal,
                    "restoration": restoration,
                    "feather": feather,
                    "auto_match": auto_match,
                    "restore_gain_db": restore_gain_db,
                }
            ),
            order,
            enabled,
            method,
            version(method),
        )
        with self.db:
            if old:
                self.db.execute(
                    "UPDATE edits SET session=?,start_sample=?,end_sample=?,low=?,high=?,left_pos=?,right_pos=?,parameters=?,edit_order=?,enabled=?,restoration=?,version=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                    (*args, i),
                )
            else:
                i = self.db.execute(
                    "INSERT INTO edits(session,start_sample,end_sample,low,high,left_pos,right_pos,parameters,edit_order,enabled,restoration,version) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
                    args,
                ).lastrowid
        if old:
            self.index(old, True)
        e = Edit(
            i,
            s,
            removal,
            restoration,
            order,
            enabled,
            method,
            version(method),
            feather,
            auto_match,
            restore_gain_db,
        )
        self.index(e)
        return e

    def delete(self, i):
        e = self.edits[i]
        with self.db:
            self.db.execute("DELETE FROM edits WHERE id=?", (i,))
        self.index(e, True)

    def switch(self, method):
        v = version(method)
        changes = [
            replace(e, restoration_method=method, version=v)
            for e in self.edits.values()
            if e.restoration > 0 and e.restoration_method != method
        ]
        with self.db:
            self.db.executemany(
                "UPDATE edits SET restoration=?,version=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                [(method, v, e.id) for e in changes],
            )
        self.edits.update((e.id, e) for e in changes)
