"""The source data kept between runs: one SQLite file of gzip bodies, published to R2."""

from __future__ import annotations

import gzip
import json
import shutil
import sqlite3
from contextlib import closing
from pathlib import Path

from purchase_price.services import equipment_radar as radar

SCHEMA = "maintenance-source-sqlite-v1"
PREFIX = "derived/v1/maintenance-source"
STATE_NAME = "maintenance-source-current"


class State:
    def __init__(self, files: dict[str, str] | None = None, meta: dict[str, str] | None = None):
        self.files = files or {}
        self.meta = meta or {}

    @classmethod
    def load(cls, path: Path) -> State:
        with closing(sqlite3.connect(path)) as db:
            meta = dict(db.execute("SELECT key, value FROM meta"))
            if meta.pop("schema", None) != SCHEMA:
                raise ValueError("Invalid maintenance source schema")
            files = {name: gzip.decompress(body).decode("utf-8")
                     for name, body in db.execute("SELECT name, body FROM files")}
        return cls(files, meta)

    def save(self, path: Path) -> Path:
        """mtime=0: the same content gives the same bytes, so an unchanged state is not re-uploaded."""
        path.unlink(missing_ok=True)
        with closing(sqlite3.connect(path)) as db:
            db.execute("CREATE TABLE files(name TEXT PRIMARY KEY, body BLOB)")
            db.execute("CREATE TABLE meta(key TEXT PRIMARY KEY, value TEXT)")
            db.executemany("INSERT INTO files VALUES (?,?)", [
                (name, gzip.compress(text.encode("utf-8"), mtime=0))
                for name, text in sorted(self.files.items())])
            db.executemany("INSERT INTO meta VALUES (?,?)",
                           sorted({**self.meta, "schema": SCHEMA}.items()))
            db.commit()
        return path

    def lines(self, name: str) -> list[dict]:
        return [json.loads(line) for line in self.files.get(name, "").split("\n") if line.strip()]

    def add_lines(self, name: str, rows) -> None:
        self.files[name] = self.files.get(name, "") + "".join(
            json.dumps(row, ensure_ascii=False) + "\n" for row in rows)

    def json(self, name: str, default):
        return json.loads(self.files[name]) if name in self.files else default

    def set_json(self, name: str, value) -> None:
        self.files[name] = json.dumps(value, ensure_ascii=False)

    def done(self, name: str) -> set[str]:
        return {line for line in self.files.get(name, "").split("\n") if line}

    def mark(self, name: str, tags) -> None:
        self.files[name] = "".join(f"{tag}\n" for tag in sorted(self.done(name) | set(tags)))


def download(settings, work: Path) -> State | None:
    found = radar.download_current(settings, work / "cache", state_name=STATE_NAME, prefix=PREFIX,
                                   schema=SCHEMA, stem="maintenance-source")
    if not found:
        return None
    return State.load(shutil.copy2(found[0], work / "state.sqlite"))


def publish(state: State, work: Path, *, as_of: str) -> None:
    from purchase_price.scripts.build_unified_ledger import publish_file

    publish_file(state.save(work / "state.sqlite"), prefix=PREFIX, schema=SCHEMA,
                 state_name=STATE_NAME, rows=len(state.files), as_of=as_of)
