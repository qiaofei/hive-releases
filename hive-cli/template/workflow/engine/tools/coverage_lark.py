"""现有测试记录中的覆盖表，显式启用。飞书 link 用 record_id，记录工具两端都只让人填原编号。"""
import json
import time

from case_coverage import (
    DESIGN,
    check_reassignment,
    index,
    plan,
    reverse,
    validate_cases,
)
from lark_common import add_options, find, items, lark, names, plain, records, two_words
from records_common import (
    ALIAS,
    CASE,
    CASE_EXTRA,
    CASE_LINKS,
    COLS,
    COVER,
    MAIN,
    RESULTS,
    check_priority,
    die,
    split_mods,
)


def table_ids(base):
    result = lark("+table-list", "--base-token", base)
    rows = items(result)
    if find(result, "has_more") or (find(result, "total") or 0) > len(rows):
        die("表目录不全，无法确认覆盖表")
    ids = {r["name"]: r.get("id") for r in rows}
    if len(rows) != len(ids):
        die("表名重复，无法确认测试记录")
    return ids


def schema(base, table):
    got = lark("+field-list", "--base-token", base, "--table-id", table)
    cols = items(got)
    if not cols or find(got, "has_more") or (find(got, "total") or 0) > len(cols):
        die(f"{table} 字段清单不全")
    return {c["name"]: c for c in cols}


def check_schema(base, ids, *, installing=False):
    if not ids.get(CASE) or any(k in ids for k, v in ALIAS.items() if v == CASE):
        die("请先核实目标并完成普通 init，保留唯一的测试用例表")
    cases = schema(base, CASE)
    if (cases.get("编号", {}).get("type") != "auto_number" or cases.get("可复测用例", {}).get("type") != "text"
            or cases.get("模块", {}).get("type") != "select" or not cases["模块"].get("multiple")):
        die("旧表结构不符，先核实测试用例及编号，未改表")
    if COVER not in ids:
        if not installing or set(cases).intersection(CASE_LINKS):
            die("测试覆盖或双向关联不完整，先核表并按授权 init --coverage")
        return cases, {}
    points = schema(base, COVER)
    for key, back in CASE_LINKS.items():
        col, other = cases.get(key, {}), points.get(back, {})
        for left, right, target in ((col, other, COVER), (other, col, CASE)):
            if (left.get("type") != "link" or not left.get("bidirectional") or not ids.get(target)
                    or left.get("link_table") != ids[target] or not right.get("id")
                    or left.get("bidirectional_link_field_id") != right["id"]):
                die(f"{CASE}「{key}」与{COVER}「{back}」双向关联不符，先核对同名表和列，不覆盖原列")
    if not installing and (set(COLS[COVER]) - points.keys() or set(CASE_EXTRA) - cases.keys()):
        die("测试覆盖或用例扩展列不全，核实后按授权 init --coverage")
    return cases, points


def init(base, mods, fields, add_views):
    if not mods:
        die("先配 config.toml [owners]")
    ids = table_ids(base)
    cases, points = check_schema(base, ids, installing=True)
    extra = fields(CASE, mods, [c for c in CASE_EXTRA if c not in CASE_LINKS])
    expected = fields(COVER, mods)
    for f in expected:
        key = next((k for k, back in CASE_LINKS.items() if back == f["name"]), None)
        if key:
            f.update(type="link", link_table=ids[CASE], bidirectional=True, bidirectional_link_field_name=key)
    for table, live, specs in [(CASE, cases, extra), (COVER, points, expected)]:
        for f in specs:
            col = live.get(f["name"])
            if not col:
                if table == COVER and live:
                    die(f"{COVER} 缺列 {f['name']}，请先核实原表")
                continue
            if col.get("type") != f["type"] or (
                    f["type"] == "select" and bool(col.get("multiple")) != bool(f.get("multiple"))):
                die(f"{table} 的 {f['name']} 类型不符，不覆盖原列")
            if col["type"] == "select" and f["name"] != "模块":
                opts = {o["name"] for o in col.get("options", [])}
                if any(o["name"] not in opts for o in f["options"]):
                    die(f"{table} 的 {f['name']} 缺选项，请先核实原列")
    if two_words(CASE, "模块", cases["模块"], mods) or points and two_words(COVER, "模块", points["模块"], mods):
        die("模块词表不一致，未改表")
    if not points:
        lark("+table-create", "--base-token", base, "--name", COVER, "--fields", json.dumps(expected, ensure_ascii=False))
        # 反向字段由飞书生成。读回前不再写，网络中断后重跑从这里接续。
        cases, points = check_schema(base, table_ids(base), installing=True)
    else:
        add_options(base, COVER, mods, seen=points["模块"])
    missing = [f for f in extra if f["name"] not in cases]
    if missing:
        lark("+field-create", "--base-token", base, "--table-id", CASE, "--json", json.dumps(missing, ensure_ascii=False))
    check_schema(base, table_ids(base))
    for table in (COVER, CASE):
        views = names(lark("+view-list", "--base-token", base, "--table-id", table))
        add_views(base, table, views, coverage=True)
    print("已启用测试覆盖，旧用例沿用原号，未自动归类")


def decode(rows, links, others):
    """把关联对象转换为原编号，不能用 plain 静默丢掉只有 id 的对象。"""
    lookup = {row["record_id"]: n for n, row in index("关联表", others).items()}
    out = []
    for r in rows:
        data = {k: plain(v) for k, v in r.items() if k not in links}
        for c in links:
            if c not in r:
                continue
            values = r[c] or []
            if not isinstance(values, list) or any(not isinstance(v, dict) or v.get("id") not in lookup for v in values):
                die(f"编号 {r.get('编号')} 的 {c} 关联无法核实，请核对两张表")
            data[c] = ",".join(lookup[v["id"]] for v in values)
        out.append(data)
    return out


def listed(base, table, tid, conds):
    if table not in (CASE, COVER):
        return records(base, tid, conds)
    rows = records(base, tid, conds, raw=True)
    other, links = (COVER, CASE_LINKS) if table == CASE else (CASE, CASE_LINKS.values())
    linked = any(r.get(k) for r in rows for k in links)
    if table == COVER or linked:
        check_schema(base, table_ids(base))
    refs = records(base, other, only=["编号"]) if linked else []
    return decode(rows, links, refs)


def case_name(ids):
    source = [t for t in ids if ALIAS.get(t, t) == CASE]
    if len(source) != 1:
        die("找不到唯一的测试用例表，不能按零用例处理")
    return source[0]


def snapshot(base, ids, table, required, *, legacy=False):
    manifest = {}
    # CLI 清单回显传入的 --table-id。先锁定目录中的实际 ID，不能把表名当 ID 比较。
    if not ids.get(table):
        die(f"{table} 表标识缺失，先核对目标和读取权限")
    rows = records(base, ids[table], raw=not legacy, manifest=manifest)
    cols = manifest["columns"]
    if manifest["table_id"] != ids[table] or set(required) - cols.keys() or legacy and set(CASE_LINKS).intersection(cols):
        die(f"{table} 读取范围不符，先核对目标和关联列的读取权限")
    return rows


def overview(a, base):
    ids = table_ids(base)
    source = case_name(ids)
    required = ["编号", "模块", "可复测用例"]
    issues = None
    if a.check is not None:
        required.extend(RESULTS)
        found = [t for t in ids if ALIAS.get(t, t) == MAIN[0]]
        if len(found) != 1 or not ids[found[0]]:
            die("找不到唯一的 Bug与优化 表，不能核对本轮关联")
        tid, manifest = ids[found[0]], {}
        fields = ["编号", "模块", "备注", "复测"]
        issues = records(base, tid, [["模块", "intersects", [a.module]]], only=fields, manifest=manifest)
        if manifest["table_id"] != tid or set(fields) - manifest["columns"].keys():
            die("问题记录读取不全，先核对目标和读取权限")
    if COVER not in ids:
        return plan(a, None, snapshot(base, ids, source, required, legacy=True), issues)
    check_schema(base, ids)
    raw_cases = snapshot(base, ids, CASE, [*required, *CASE_EXTRA])
    raw_points = snapshot(base, ids, COVER, COLS[COVER])
    points = decode(raw_points, CASE_LINKS.values(), raw_cases)
    cases = decode(raw_cases, CASE_LINKS, raw_points)
    for point, derived in zip(points, reverse(points, cases)):
        for key in CASE_LINKS.values():
            if sorted(split_mods(point.get(key, ""))) != sorted(split_mods(derived[key])):
                die(f"覆盖点 {point['编号']} 双向记录不一致，重新核实两表")
    plan(a, points, cases, issues)


def prepare(base, tables, table, rows, ids=(), *, maintain=False):
    """在 add/set 写任何一行前，核对本 Base 的关联和编号。返回同一批读到的写入目标。"""
    links_affected = COVER in tables and ids and DESIGN.intersection(rows[0])
    if table == CASE and not links_affected and not any(set(CASE_EXTRA).intersection(r) for r in rows):
        # 仅写摘要或旧列无需读取整套关联，旧表也能在维护范围内调高优先级。
        if maintain and ids and "复测优先级" in rows[0]:
            old = index(CASE, records(base, case_name(tables), only=["编号", "复测优先级"], manifest={}))
            for n, patch in zip(ids, rows, strict=True):
                if n not in old:
                    die(f"测试用例编号 {n} 不存在")
                check_priority(old[n], patch)
        return
    check_schema(base, tables)
    if table == COVER and (not ids or "模块" not in rows[0]):
        return
    points = records(base, COVER, only=["编号", "模块"], manifest={})
    cases = decode(snapshot(base, tables, CASE, ["编号", "模块", *CASE_EXTRA]), CASE_LINKS, points)
    to_id = {n: r["record_id"] for n, r in index(COVER, points).items()}
    if table == COVER:
        check_reassignment(points, cases, ids, rows[0])
        return [to_id[n] for n in ids]
    current = index(CASE, cases)
    if any(n not in current for n in ids):
        die("测试用例编号不存在，未写入")
    changes = [(current[n], patch) for n, patch in zip(ids, rows, strict=True)] if ids else [({}, r) for r in rows]
    if maintain:
        for old, patch in changes:
            check_priority(old, patch)
    validate_cases(changes, points, cases)
    for row in rows:
        for k in CASE_LINKS:
            if k in row:
                row[k] = [{"id": to_id[n]} for n in split_mods(row[k])] or None
    return [current[n]["record_id"] for n in ids]


def same_cell(key, actual, sent):
    if key in CASE_LINKS:
        links = actual or []
        if not isinstance(links, list) or any(not isinstance(v, dict) or not v.get("id") for v in links):
            return False
        return sorted(v["id"] for v in links) == sorted(v["id"] for v in sent or [])
    if key == "模块":
        return sorted(split_mods(plain(actual))) == sorted(sent or [])
    return plain(actual) == plain(sent)


def read_back(base, table, rids, values, numbers=()):
    """批写回执可能照抄已消失的记录 id。按真实行、原编号和提交的每一列核对，不能直接重试。"""
    caution = "写入后回读未能确认，先查原表，不要重复写入"
    if len(set(rids)) != len(values) or len(rids) != len(values) or numbers and len(numbers) != len(rids):
        die(f"{caution}，返回的行数或行标识不符")
    wanted = {"编号"}.union(*(row.keys() for row in values))
    # 并行写不同用例时，飞书偶尔短暂返回旧值。只为值不一致再读一次，逐行复核整批，不重发写入。
    for attempt in range(2):
        if attempt:
            time.sleep(0.5)
        try:
            rows = records(base, table, only=sorted(wanted), raw=True, manifest={})
        except SystemExit as exc:
            die(f"{caution}。{exc.code}")
        by_id = {r["record_id"]: r for r in rows}
        out, mismatch = {}, None
        for i, (rid, patch) in enumerate(zip(rids, values, strict=True)):
            row = by_id.get(rid, {})
            n = plain(row.get("编号"))
            if not n or numbers and n != numbers[i]:
                die(f"{caution}，{table}原行缺失或编号已变")
            for key, sent in patch.items():
                if key not in row:
                    die(f"{caution}，{table} {n} 的 {key} 缺失")
                if not same_cell(key, row[key], sent) and not mismatch:
                    mismatch = f"{table} {n} 的 {key} 不符"
            out[rid] = n
        if not mismatch:
            return out
    die(f"{caution}，{mismatch}")
