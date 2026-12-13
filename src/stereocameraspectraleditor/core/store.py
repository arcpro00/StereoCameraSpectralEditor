import json
import sqlite3
from dataclasses import dataclass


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
    return db


class EditStore:
    def __init__(self, db, sid, frames, size):
        self.db, self.sid, self.size = db, sid, size
        self.buckets = [set() for _ in range((frames + size - 1) // size)]
        self.edits = {}
        for row in db.execute(
            "SELECT id,start_sample,end_sample,low,high,left_pos,right_pos,parameters,edit_order,enabled,version FROM edits WHERE session=?",
            (sid,),
        ):
            i, a, b, f, g, l, r, p, n, on, v = row
            if v != 1:
                raise ValueError("Unsupported processing version")
            self.index(
                Edit(
                    i,
                    Selection(a, b, (f, g), (l, r)),
                    edit_order=n,
                    enabled=bool(on),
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

    def save(self, s, removal, restoration, enabled=True, i=None):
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
            json.dumps({"removal": removal, "restoration": restoration}),
            order,
            enabled,
        )
        with self.db:
            if old:
                self.db.execute(
                    "UPDATE edits SET session=?,start_sample=?,end_sample=?,low=?,high=?,left_pos=?,right_pos=?,parameters=?,edit_order=?,enabled=?,updated=CURRENT_TIMESTAMP WHERE id=?",
                    (*args, i),
                )
            else:
                i = self.db.execute(
                    "INSERT INTO edits(session,start_sample,end_sample,low,high,left_pos,right_pos,parameters,edit_order,enabled) VALUES(?,?,?,?,?,?,?,?,?,?)",
                    args,
                ).lastrowid
        if old:
            self.index(old, True)
        e = Edit(i, s, removal, restoration, order, enabled)
        self.index(e)
        return e

    def delete(self, i):
        e = self.edits[i]
        with self.db:
            self.db.execute("DELETE FROM edits WHERE id=?", (i,))
        self.index(e, True)
