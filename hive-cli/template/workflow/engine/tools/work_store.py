"""Transactional local Work ledger shared by checkouts. No reads of project code or network calls."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import secrets
import sqlite3

import work_records as records


# Keep summaries independent from the history. A step represents its current attempt.
# Its previous requests and deliveries remain in the append-only event stream.
SCHEMA = (
    """CREATE TABLE work (
        id TEXT PRIMARY KEY NOT NULL, project TEXT NOT NULL, source TEXT NOT NULL,
        row_key TEXT NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(revision > 0), closed INTEGER NOT NULL CHECK(closed IN (0,1)),
        request TEXT NOT NULL UNIQUE, spec TEXT NOT NULL, summary TEXT NOT NULL
    )""",
    "CREATE UNIQUE INDEX one_source ON work(source) WHERE closed=0 AND source<>''",
    "CREATE UNIQUE INDEX one_row ON work(row_key) WHERE closed=0 AND row_key<>''",
    """CREATE TABLE step (
        work TEXT NOT NULL REFERENCES work(id), name TEXT NOT NULL, position INTEGER NOT NULL,
        request TEXT NOT NULL UNIQUE, phase TEXT NOT NULL, resource TEXT, body TEXT NOT NULL,
        PRIMARY KEY(work, name), UNIQUE(work, position)
    )""",
    """CREATE UNIQUE INDEX one_writer ON step(resource)
        WHERE resource IS NOT NULL AND phase IN ('reserved','running','uncertain')""",
    """CREATE TABLE event (
        serial INTEGER PRIMARY KEY, work TEXT NOT NULL REFERENCES work(id),
        receipt TEXT UNIQUE, body TEXT NOT NULL
    )""",
    "CREATE INDEX history ON event(work,serial)",
    "PRAGMA application_id=1213683531",
    "PRAGMA user_version=1",
)


def encode(item):
    return json.dumps(item, ensure_ascii=False, separators=(",", ":"), allow_nan=False)


def now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def token():
    return secrets.token_hex(16)


def identity(wf):
    git = wf.MAIN / ".git"
    stat = git.stat()
    if not git.is_dir() or git.is_symlink():
        raise ValueError("Work 需要本机 Git 主检出。")
    return encode([str(wf.MAIN), stat.st_dev, stat.st_ino])


@contextmanager
def connect(state, *, write=False):
    path = records.regular(state / "work.sqlite3")
    if not write and not path.exists():
        yield None
        return
    if write:
        state.mkdir(mode=0o700, parents=True, exist_ok=True)
    for suffix in ("-journal", "-wal", "-shm"):
        records.regular(path.with_name(path.name + suffix))
    if write and not path.exists():
        try:
            os.close(os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL, 0o600))
        except FileExistsError:
            pass
    stat = records.regular(path).stat()
    if stat.st_nlink != 1 or stat.st_uid != os.getuid() or stat.st_mode & 0o077:
        raise ValueError("Work 库只允许本机本人读写，请核对文件权限。")
    db = None
    try:
        db = sqlite3.connect(path.as_uri() + ("?mode=rw" if write else "?mode=ro"), uri=True,
                             isolation_level=None, timeout=5)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
        if not db.execute("SELECT 1 FROM sqlite_master LIMIT 1").fetchone():
            # A rejected first request may leave an empty file after rolling back DDL.
            if not write:
                yield None
                return
            for line in SCHEMA:
                db.execute(line)
        if (db.execute("PRAGMA user_version").fetchone()[0] != 1 or
                db.execute("PRAGMA application_id").fetchone()[0] != 1213683531):
            raise ValueError("本机 Work 库版本不符，请核对插件和库文件。")
        yield db
        db.commit()
    except sqlite3.IntegrityError as exc:
        raise ValueError("这份原件、请求或交付位置已有工作占用，请刷新核对。") from exc
    except sqlite3.Error as exc:
        raise ValueError("本机 Work 库正忙或不可用，请先刷新核对进展，勿重复派工。") from exc
    finally:
        if db is not None:
            db.close()  # uncommitted changes are discarded


def check(db, project):
    row = db.execute("SELECT project FROM work LIMIT 1").fetchone()
    if row and row[0] != project:
        raise ValueError("主检出已移动或被替换，请核对原项目的 Work 库。")


def claims(state):
    """One snapshot per scan. The locked dispatch path always constructs a new Desk."""
    with connect(state) as db:
        if db is None:
            return {}
        return {source: key for key, ref, row in db.execute(
            "SELECT id,source,row_key FROM work WHERE closed=0 AND source<>''")
                for source in (ref, row) if source}


def get(db, key):
    row = db.execute("SELECT spec FROM work WHERE id=?", (key,)).fetchone()
    if not row:
        raise ValueError("未找到这份 Work，请刷新后核对项目。")
    work = json.loads(row[0])
    work["steps"] = [json.loads(item[0]) for item in db.execute(
        "SELECT body FROM step WHERE work=? ORDER BY position", (key,))]
    work["_events"] = []
    return work


def events(db, key, before=None, limit=40):
    """The cursor is stable even while the agent continues to report progress."""
    rows = db.execute("SELECT serial,body FROM event WHERE work=? AND serial<? ORDER BY serial DESC LIMIT ?",
                      (key, (1 << 63)-1 if before is None else before, limit+1)).fetchall()
    return dict(events=[json.loads(row["body"]) for row in reversed(rows[:limit])],
                earlier=rows[limit-1]["serial"] if len(rows) > limit else None)


def append(work, action, message, *, step=None, actor="引擎", receipt=None, **fields):
    link = dict(step=step["id"], attempt=step["attempt"], request=step["request"]) if step else {}
    work["_events"].append((receipt, dict(action=action, message=message, actor=actor, at=now(), **link, **fields)))


def save(db, project, work, summarize):
    pending = work["_events"]
    if not pending:
        return
    work["revision"] += 1
    work["updated"] = pending[-1][1]["at"]
    spec = {k: v for k, v in work.items() if k not in ("steps", "_events")}
    key = work["id"]
    db.execute("""INSERT INTO work VALUES (?,?,?,?,?,?,?,?,?,?,?)
        ON CONFLICT(id) DO UPDATE SET updated=excluded.updated, revision=excluded.revision,
        source=excluded.source, row_key=excluded.row_key,
        closed=excluded.closed, request=excluded.request, spec=excluded.spec, summary=excluded.summary""",
               (key, project, work.get("sourceKey", ""), work.get("workRow", ""), work["created"],
                work["updated"], work["revision"], bool(work.get("end")), work["client"], encode(spec),
                encode(summarize(work))))
    db.execute("DELETE FROM step WHERE work=?", (key,))
    db.executemany("INSERT INTO step VALUES(?,?,?,?,?,?,?)", (
        (key, item["id"], index, item["request"], item["phase"], item.get("resource"), encode(item))
        for index, item in enumerate(work["steps"])))
    db.executemany("INSERT INTO event(work,receipt,body) VALUES(?,?,?)",
                   ((key, receipt, encode(event)) for receipt, event in pending))
    pending.clear()
