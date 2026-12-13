"""私人 SQLite 数据。只在写入时创建或扩展表，旧版档案和日志保持原样。"""

from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import pathlib
import sqlite3


def encode(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def digest(value):
    return hashlib.sha256(encode(value).encode()).hexdigest()


def exists(db, table):
    return (
        db is not None
        and db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()
        is not None
    )


def read_json(path, limit=32_000_000):
    source = pathlib.Path(path)
    if not source.is_file() or source.stat().st_size > limit:
        raise ValueError(f"需为本地文件且不超过 {limit} 字节")
    return json.loads(source.read_text("utf-8-sig"))


def new_file(path, body):
    with pathlib.Path(path).open("x", encoding="utf8", newline="\n") as stream:
        stream.write(body)
    return str(path)


def initialize(db):
    # 增量建表与写入同属一个事务，失败时一并回滚，不改写旧记录。
    db.execute("CREATE TABLE IF NOT EXISTS profile (id INTEGER PRIMARY KEY, info TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS workouts (
        id INTEGER PRIMARY KEY AUTOINCREMENT, day TEXT NOT NULL,
        exercise TEXT NOT NULL, sets_json TEXT NOT NULL, last_rir REAL)""")
    db.execute("CREATE INDEX IF NOT EXISTS by_day ON workouts(day,exercise)")
    db.execute("""CREATE TABLE IF NOT EXISTS workout_details (
        workout_id INTEGER PRIMARY KEY REFERENCES workouts(id) ON DELETE CASCADE,
        context TEXT NOT NULL, origin TEXT NOT NULL, source_key TEXT UNIQUE)""")
    db.execute("""CREATE TABLE IF NOT EXISTS plans (
        id INTEGER PRIMARY KEY AUTOINCREMENT, label TEXT NOT NULL, created TEXT NOT NULL,
        parent INTEGER REFERENCES plans(id), reason TEXT NOT NULL,
        content TEXT NOT NULL, checksum TEXT NOT NULL)""")
    db.execute("CREATE TABLE IF NOT EXISTS checkins (day TEXT PRIMARY KEY, info TEXT NOT NULL)")
    db.execute("""CREATE TABLE IF NOT EXISTS experiments (
        id INTEGER PRIMARY KEY AUTOINCREMENT, spec TEXT NOT NULL, state TEXT NOT NULL,
        created TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS observations (
        experiment INTEGER NOT NULL REFERENCES experiments(id) ON DELETE CASCADE,
        slot INTEGER NOT NULL, workout INTEGER, fingerprint TEXT, actual TEXT,
        PRIMARY KEY(experiment, slot), UNIQUE(experiment,workout))""")


@contextmanager
def database(root, write=False, *, create=False):
    """读和更新在缺库时都返回 None。只有已验证的首次新增命令可以请求建库。"""
    path = root / "data" / "coach.sqlite3"
    if any(
        f.is_symlink() or (hasattr(f, "is_junction") and f.is_junction()) for f in (path.parent, path)
    ):
        raise ValueError("请使用独立的本地数据目录")
    if create and not write:
        raise ValueError("只读连接不能创建数据库")
    if not path.exists():
        if not create:
            yield None
            return
        path.parent.mkdir(mode=0o700, exist_ok=True)
    # 用 rw 防止检查与连接之间文件消失时，SQLite 意外新建同名数据库。
    mode = "rwc" if create else "rw" if write else "ro"
    uri = path.resolve().as_uri() + "?mode=" + mode
    db = sqlite3.connect(uri, uri=True)
    db.row_factory = sqlite3.Row
    try:
        with db:
            db.execute("PRAGMA foreign_keys=ON")
            if write:
                db.execute("BEGIN IMMEDIATE")
                initialize(db)
            else:
                db.execute("BEGIN")
            yield db
    finally:
        db.close()
