"""面板和值守共用：记住上次整张读到的表，没变的不再读。

先用一次 +table-list 问齐各表的改动号（rev），和上次读到时一样就用上次的。只给看板和定时查表用，
改单、接活、动手前复核照旧读原表。

增删行、改格子、连断关联、增删改列和选项，这张表的改动号都会变。引用列和跨表公式例外：别的表改了，
它们的值跟着变，自己这张的改动号不动。所以带这两种列的表，有一张表变过就重读
（2026-12 在真飞书上逐样核过）。
"""
import contextlib
from hashlib import sha256
import json
import time

if __package__:  # 面板用插件自带的这份，不碰项目里的。
    from . import task_docs
else:
    import task_docs

KEEP = 3600  # 秒。一直没变的，隔这么久也整张重读一次
INSIDE = {"record_id", "轮到谁"}  # 「轮到谁」是内置的公式列，只看本行


def forget(state):
    """表上的和手里的对不上：全扔掉，下次整份读。删不掉也不盖过正要说的事，满一小时自己作废。"""
    with contextlib.suppress(OSError):
        for path in (state / ".lark").glob("*.json"):
            path.unlink(missing_ok=True)


class Cache:
    """一次查表：look → 每张 get，没有的读了再 put → save。读不出、存不下都当没记过，不挡查表。"""

    def __init__(self, state, base, account):
        self.file = state / ".lark" / (sha256(f"{base}\n{account}".encode()).hexdigest()[:20] + ".json")
        self.kept, self.now, self.read = {}, {}, {}
        try:
            saved = json.loads(task_docs.regular_path(self.file).read_text(encoding="utf-8"))
            self.kept = {name: entry for name, entry in saved.items() if 0 <= time.time() - entry["at"] < KEEP}
        except (OSError, ValueError, KeyError, TypeError, AttributeError, SystemExit):
            pass

    def look(self, reply):
        """+table-list 的返回。清单不全、有重名、有一张没给改动号（旧 lark-cli），就全都照旧整张读。"""
        data = reply.get("data") or {}
        tables = data.get("tables") or []
        now = {t.get("name"): [t.get("id"), t.get("rev")] for t in tables}
        if (len(now) == len(tables) == data.get("total") and not data.get("has_more")
                and all(type(rev) is int for _, rev in now.values())):
            self.now = now

    def get(self, name):
        """(行, 清单)，和刚读回来的一样用。要重读的给 None。"""
        try:
            entry = self.kept[name]
            manifest = entry["manifest"]
            if [manifest["table_id"], manifest["rev"]] == self.now[name] and entry["all"] in (None, self.now):
                return entry["rows"], manifest
        except (KeyError, TypeError):
            pass
        return None

    def put(self, name, rows, manifest, early=False):
        """改动号以读到的这份为准，刚才问到的可能已经旧了。early：问改动号之前就开始读的，
        不知道那时别的表变没变，带跨表列的这次不留。认不出类型的列也当跨表的。"""
        rev, columns = manifest.get("rev"), manifest["columns"]
        across = any(title not in INSIDE and (column or {}).get("field_type") in (None, "lookup", "formula")
                     for title, column in columns.items())
        if name in self.now and type(rev) is int and not (across and early):
            self.read[name] = dict(at=time.time(), all=self.now if across else None, rows=rows,
                                   manifest={**manifest, "table_id": self.now[name][0]})  # 读时给的可能是表名

    def save(self):
        """存好了给真：下次没变的就不用再读。"""
        if self.now and self.read:
            tables = {name: entry for name, entry in {**self.kept, **self.read}.items() if name in self.now}
            try:
                self.file.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
                task_docs.replace_bytes(self.file, json.dumps(tables, ensure_ascii=False).encode())
            except (OSError, SystemExit):
                return False
        return bool(self.now)
