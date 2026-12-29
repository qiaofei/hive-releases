#!/usr/bin/env python3
"""测试记录 · 本地文件实现：测试记录放在一个 JSON 文件里（{"Bug与优化": [...], "测试用例": [...]}），[test] base 写它的路径。接口见同目录 README.md。

  records-file.py init                                    [test] base 空着：在 [test] folder（一个目录）下建 测试记录.json，打印路径；已有：补缺的表
  records-file.py init --coverage                         在已有记录文件中启用测试覆盖
  records-file.py plan --module <模块>                     只读盘点，参数见 --help
  records-file.py add    <表> <json 文件 | ->              加几行，打印每行编号（两张表都是 1 2 3…，工具给）
  records-file.py list   <表> [--id 编号] [--module m] [--owner 名] [--status a,b] [--version 所属版本]
  records-file.py set    <表> <编号>[,<编号>…] <列>=<值>…    逗号隔开几个编号：几行写一样的值
  records-file.py attach Bug与优化 <编号> <图片>…          只记路径，不拷文件
  records-file.py init --review [--base <路径>]            待审池（review 表）另放一个文件：没给 --base 的建在 [test] folder 下的 待审池.json；review 的动作都带 --base
  records-file.py sheet-add <文件> <json 文件 | ->         往「表格的一页」末尾加行：文件是 {"rows": [[表头…], [格…]…]}（头一行是表头）；照表头的字认列，
                                                          key 那一列的字已经有的不再加；图片记成「🖼 <路径>」。每行打印「<行号> · <key 的字>」，已经有的后面跟「 · 已有」
  records-file.py sheet-check <文件> <列名>…               核这一页在不在、这几列在表头里认不认得出
  records-file.py doc-read <文件>                          把一份手测经验读成一条一条的字（qa-inc 写卡前读）：{"rows": [[表头…], …]} 的 JSON 当表格的一页
                                                          （编号是行号），别的文件当文档（有字的每一行一条）

表 = Bug与优化 | 测试用例 | 测试覆盖 | review（发现 · 动线 · findings · paths 照认）；文件里的键是旧名（15.4.31 之前 发现 · 动线，15.3.0 之前英文名）读到就换成新名；
15.3.1 之前 bug 行里的「版本」读到换成「测试版本」。
所属版本照写，不核、不自动填。待审池（review）另放一个文件，名字和列都没跟着改。
给自测和不用外部表的团队用。文件放仓外（每个副本里各有一份就不共用了）；几个会话同时写靠文件锁。
"""
import fcntl, json, os, re, sys
from pathlib import Path
from urllib.parse import unquote, urlparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from case_coverage import DESIGN, check_reassignment, plan, reverse, validate_cases
from records_common import (ALIAS, CASE, CASE_EXTRA, COVER, MAIN, check_priority, check_scope, cli, columns,
                            die, keep, local_doc, markdown, numbers, parse_sets, read_rows, renamed, sheet_columns, sheet_place, sheet_rows)


def path(url):
    p = unquote(urlparse(url).path) if url.startswith("file://") else url
    return Path(os.path.expanduser(p))


def tables(data, which=MAIN):
    """文件里的表（which：测试记录那份是 Bug与优化 · 测试用例，待审池那份是 review）：旧键（发现 · 动线 · findings · paths）换成新名，which 里缺的补空表；
    同一张表新旧键有两个都在就拒。行里的旧列名（「版本」）换成新名。"""
    for new in which:
        keys = [k for k in (*[o for o, n in ALIAS.items() if n == new], new) if k in data]
        if len(keys) > 1:
            die(f"文件里 {' 和 '.join(keys)} 都在（同一张表的新旧名）：留哪张人定，删掉多的键再来")
        if keys and keys[0] != new:
            data[new] = data.pop(keys[0])
    for t in which:
        for i, r in enumerate(data.setdefault(t, []), 1):
            renamed(t, r, f"文件里{t}第 {i} 行：")
    return data


def load(p, which, *, require_cases=False, require_issues=False):
    try:
        raw = json.loads(p.read_text(encoding="utf-8")) if p.exists() and p.stat().st_size else {}
    except (OSError, ValueError) as e:
        die(f"测试记录不可读，先核对文件。{e}")
    if not isinstance(raw, dict):
        die("测试记录格式错误")
    if require_cases and not any(ALIAS.get(k, k) == CASE for k in raw):
        die("文件中找不到测试用例表，不能按零用例处理")
    if require_issues and not any(ALIAS.get(k, k) == MAIN[0] for k in raw):
        die("找不到 Bug与优化 表，不能核对本轮关联")
    for k, rows in raw.items():
        if ALIAS.get(k, k) in (*which, COVER) and (
                not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows)):
            die(f"测试记录中的 {k} 结构不符")
    if require_cases and any(not r.get("覆盖点") or not r.get("模块") for r in raw.get(COVER, [])):
        die("测试覆盖结构不符，先核实同名表")
    return tables(raw, which)


class Book:
    """with Book(url) as data：拿着锁读出表，出来时写回。"""
    def __init__(self, url, which=MAIN, *, require_cases=False):
        self.p, self.which, self.require_cases = path(url), which, require_cases

    def __enter__(self):
        self.p.parent.mkdir(parents=True, exist_ok=True)
        self.lock = open(f"{self.p}.lock", "w")
        fcntl.flock(self.lock, fcntl.LOCK_EX)
        self.data = load(self.p, self.which, require_cases=self.require_cases)
        return self.data

    def __exit__(self, et, *_):
        if et is None:
            tmp = self.p.with_name(self.p.name + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.replace(self.p)
        self.lock.close()


def row_of(rows, id_):
    hit = [r for r in rows if r.get("编号") == id_]
    if not hit:
        die(f"表里没有 {id_}")
    if len(hit) > 1:
        die(f"编号 {id_} 有 {len(hit)} 行（有人在表里改重了），先改成不重的再来")
    return hit[0]


def sheet(a):
    """sheet-add · sheet-check 的本地文件版（自测用，也给不用飞书的团队当「公共表」）。"""
    p = path(a.link)
    if not p.is_file():
        die(f"表格文件不在：{p}")
    with open(f"{p}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        data = json.loads(p.read_text(encoding="utf-8") or "{}")
        grid = [(i, [str(c or "") for c in r]) for i, r in enumerate(data.get("rows") or [], 1)]
        if a.act == "sheet-check":
            cols = sheet_columns(grid[0][1] if grid else [], a.columns)
            return print("认得出：" + " · ".join(f"{k} → 第 {i + 1} 列" for k, i in cols.items()))
        wanted = sheet_rows(a.file)
        for (n, had, cells, images), w in zip(sheet_place(grid, wanted), wanted):
            if not had:
                row = [""] * max([*cells, *images, -1], default=-1) + [""]
                for i, v in {**cells, **{i: f"🖼 {Path(v).resolve()}" for i, v in images.items()}}.items():
                    row[i] = v
                rows = data.setdefault("rows", [])
                rows += [[] for _ in range(n - len(rows))]
                rows[n - 1] = row
            print(f"{n} · {' '.join(str(w.get('cells', {}).get(w.get('key'), '')).split())[:40]}" + (" · 已有" if had else ""))
        tmp = p.with_name(p.name + ".tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(p)
    print(f"表 {a.link}")


def doc_read(link):
    """doc-read 的本地文件版：只读本机的文件（见 records_common.local_doc），飞书的链接要飞书版记录工具读。"""
    if re.match(r"https?://", link):
        die(f"本地文件版只读文件，不读链接：飞书的表格、文档要 [test] tool 是 records-lark.py 才读得了（{link}）")
    local_doc(str(path(link)))


def check_changes(a, data, changes):
    table = a.table
    check_scope(a, [patch for _, patch in changes])
    if a.scope == "维护" and table == CASE:
        for old, patch in changes:
            check_priority(old, patch)
    if table == COVER and COVER not in data:
        die("未启用测试覆盖，获准后用 init --coverage")
    if table == COVER and a.act == "set" and "模块" in changes[0][1]:
        check_reassignment(data[COVER], data[CASE], [old["编号"] for old, _ in changes], changes[0][1])
    if table == CASE and any(set(patch).intersection(CASE_EXTRA) or COVER in data and DESIGN.intersection(patch)
                             for _, patch in changes):
        if COVER not in data:
            die("未启用测试覆盖，获准后用 init --coverage")
        validate_cases(changes, data[COVER], data[CASE])


def main(argv=None):
    a, test, owners, base = cli(sys.argv[1:] if argv is None else argv, __doc__)
    if a.act == "doc-read":
        return doc_read(a.link)
    if a.act in ("sheet-add", "sheet-check"):
        return sheet(a)
    pool = getattr(a, "table", "") == "review" or getattr(a, "review", False)
    which = ("review",) if pool else MAIN
    if a.act == "init" and a.coverage:
        if not path(base).is_file():
            die("先用 init 建测试记录，再启用测试覆盖")
        with Book(base, require_cases=True) as data:
            data.setdefault(COVER, [])
            reverse(data[COVER], data[CASE])
        print(f"已启用测试覆盖 {base}")
    elif a.act == "init":
        if not base:
            if not test.get("folder"):
                die("config.toml [test] folder 空着：写一个目录，表建在那里")
            base = str(path(test["folder"]) / ("待审池.json" if pool else "测试记录.json"))
        base = str(path(base).resolve())  # 打印绝对路径：副本里跑的会话按相对路径会找到另一份
        with Book(base, which):
            pass
        print(f"待审池 {base}" if pool else f"表 {base}" + ("" if a.base or test.get("base") else "（填进 config.toml [test] base）"))
    elif a.act not in ("list", "plan") and not path(base).is_file():  # 只有 init 建表：写错路径别悄悄新建一本
        die(f"表不在 {path(base).resolve()}：先 init，或核 config.toml [test] base（写绝对路径）")
    elif a.act == "add":
        new = read_rows(a.table, a.file, owners)
        with Book(base, which, require_cases=a.table in (CASE, COVER)) as data:
            check_changes(a, data, [({}, r) for r in new])
            rows = data[a.table]
            n = max((int(r["编号"]) for r in rows if str(r.get("编号", "")).isdigit()), default=0)
            for i, r in enumerate(new, n + 1):
                r["编号"] = str(i)
            for r in new:
                rows.append({c: r[c] for c in columns(a.table) if r.get(c)})
                print(f"{r['编号']} · {r.get('模块', '')} · {r.get('原话') or r.get('可复测用例') or r.get('覆盖点', '')}")
        print(f"表 {base}")
    elif a.act in ("list", "plan"):
        data = load(path(base), which, require_cases=a.act == "plan" or a.table == COVER,
                    require_issues=a.act == "plan" and a.check is not None)
        if a.act == "plan":
            return plan(a, data.get(COVER), data[CASE], data[MAIN[0]])
        if a.table == COVER:
            if COVER not in data:
                die("未启用测试覆盖，获准后用 init --coverage")
            data[COVER] = reverse(data[COVER], data[CASE])
        rows = [r for r in data[a.table] if keep(a.table, r, a)]
        print(json.dumps(rows, ensure_ascii=False) if a.json else markdown(a.table, rows))
    elif a.act == "set":
        cols, ids = parse_sets(a.table, a.pairs, owners), numbers(a.id)
        with Book(base, which, require_cases=a.table in (CASE, COVER)) as data:
            # 输入列相同，各行根据自己的历史和原判据决定是否待复审。
            changes = [(row_of(data.get(a.table, []), n), cols.copy()) for n in ids]
            check_changes(a, data, changes)
            for row, patch in changes:  # 先都找到再改，有一个没有就一行都不改
                for k, v in patch.items():
                    if v:
                        row[k] = v
                    else:
                        row.pop(k, None)
        print(f"{ids[0]} 改了 {'、'.join(cols)}" if len(ids) == 1 else f"{len(ids)} 行改了 {'、'.join(cols)}（{'、'.join(ids)}）")
    else:
        with Book(base, which) as data:
            row = row_of(data[a.table], a.id)
            row["截图"] = "\n".join(filter(None, [row.get("截图", ""), *(str(Path(f).resolve()) for f in a.files)]))
        print(f"{a.id} 截图加了 {len(a.files)} 张")


if __name__ == "__main__":
    main()
