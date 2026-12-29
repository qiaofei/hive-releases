"""测试轮次在飞书的投影。显式 init，单发布端；不从项目配置推断写入目标。"""
from datetime import datetime
import hashlib
import json
import tempfile
import time
from pathlib import Path

import needs_views
from lark_common import items, lark, names, plain, records
from records_common import ALIAS, check, die, split_mods
from test_runs import DECISIONS, RESULTS, TYPES, report, result, save, totals

TABLE = "测试轮次"
CHOICES = {"状态": ("执行中", "已收尾"), "建议": DECISIONS, "类型": TYPES, "同步": ("待补", "已核对")}
COUNTS = ("计划", *RESULTS, "待执行")
COLS = ("标题", "轮次号", "所属版本", "测试版本", "状态", "建议", "主要风险", "下一步", "报告", "同步",
        "类型", "模块", "需求", "上轮", "Bug", *COUNTS, "发起人", "复核人", "开始", "结束", "基线", "构建依据", "修订", "摘要")
OVERVIEW = "轮次总览"
VISIBLE = ["标题", "所属版本", "测试版本", "状态", "建议", "主要风险", "下一步", "报告", "同步", "轮次号"]
VIEWS = {OVERVIEW: [], "进行中": [["状态", "intersects", ["执行中"]]],
         "需跟进": [["建议", "intersects", ["建议暂缓", "证据不足"]]], "复测": [["类型", "intersects", ["复测"]]]}


def field(k):
    if k in CHOICES:
        return dict(name=k, type="select", multiple=False, options=[{"name": x} for x in CHOICES[k]])
    if k in COUNTS:
        return dict(name=k, type="number", style={"type": "plain", "precision": 0})
    return dict(name=k, type="attachment" if k == "报告" else "text")


def init(base):
    args = ["--base-token", base]
    new_table = TABLE not in names(lark("+table-list", *args))
    if new_table:
        lark("+table-create", *args, "--name", TABLE, "--fields", json.dumps([field(k) for k in COLS], ensure_ascii=False))
    at = [*args, "--table-id", TABLE]
    schema = {f["name"]: f for f in items(lark("+field-list", *at))}
    bad = [k for k in COLS if schema.get(k, {}).get("type") != field(k)["type"] or
           (k in CHOICES and (schema[k].get("multiple") or set(CHOICES[k]) - {o["name"] for o in schema[k].get("options") or []}))]
    if bad:
        die("已有测试轮次表结构不符，不改已有字段：" + "、".join(bad))
    have = {v["name"]: v["id"] for v in needs_views.views(base, TABLE)}
    if new_table and len(have) == 1 and OVERVIEW not in have:
        vid = next(iter(have.values()))
        lark("+view-rename", *at, "--view-id", vid, "--name", OVERVIEW)
        have = {OVERVIEW: vid}
    for name, conditions in VIEWS.items():
        if name not in have:
            lark("+view-create", *at, "--json", json.dumps(dict(name=name, type="grid")))
        # 创建后断线，重跑只补还空着的筛选和全列默认布局，不覆盖已有定制。
        if conditions:
            old = needs_views.get(base, name, "filter", TABLE)
            want = dict(logic="and", conditions=conditions)
            if not (old or {}).get("conditions"):
                needs_views.put(base, name, "filter", want, TABLE)
            elif not needs_views.same(old, want):
                print(f"{name} 已自定义筛选，保留原样")
        visible = needs_views.get(base, name, "visible-fields", TABLE)
        if not visible or set(visible) == set(COLS):
            cols = VISIBLE + (["上轮", "Bug"] if name == "复测" else ["计划", "待执行"] if name == "进行中" else [])
            needs_views.put(base, name, "visible-fields", dict(visible_fields=cols), TABLE)
    print("核过了：测试轮次")


def projection(run, digest):
    data = {k: run[k] for k in COLS if k in run}
    attempts = [a for c in run["场景"].values() for a in c["尝试"]]
    bugs = sorted({n for a in attempts for n in a.get("Bug", "").split(",") if n})
    data.update(totals(run), Bug=",".join(bugs), 摘要=digest,
                修订=str(len(run["场景"]) + len(attempts) + int("结束" in run)))
    return {k: [v] if k in CHOICES else v for k, v in data.items()}


def summary(base, version, closing=False):
    rows = records(base, TABLE, [["所属版本", "==", version]], only=["所属版本", "轮次号", "开始", "测试版本", "标题", "状态",
                   "建议", "同步", *COUNTS])
    rows = [r for r in rows if r.get("所属版本") == version]
    if not rows:
        return "本版暂无测试轮次"
    rows.sort(key=lambda x: x.get("开始", ""), reverse=True)

    def line(r):
        counts = " · ".join(f"{k} {r[k]}" for k in COUNTS if r.get(k) not in (None, "", "0"))
        return (f'{r.get("轮次号") or "缺轮次号"} {r.get("标题", "")} · {r.get("测试版本") or "缺构建"} · '
                f'{r.get("状态", "")} {r.get("建议", "")} · {counts} · 同步{r.get("同步") or "未知"}')

    if not closing:
        return "最近一轮（只算本轮）" + line(rows[0])
    attention = [r for r in rows if r.get("状态") != "已收尾" or r.get("同步") != "已核对"
                 or r.get("建议") not in ("仅复测", "建议签收本范围")]
    return "\n".join([f"本版测试轮次 {len(rows)} 轮，需核对 {len(attention)} 轮（历史结果，结合后续复测判断）",
                      *[line(r) for r in attention]])


def sync(base, run, root):
    key = run["轮次号"]
    text = report(run)
    digest = hashlib.sha256(text.encode()).hexdigest()
    desired = projection(run, digest)
    filename = f"{key}-{digest[:12]}.txt"
    at = ["--base-token", base, "--table-id", TABLE]
    pending = root / ".pending"
    receipt = root / ".receipt"

    def fingerprint(row):
        values = [plain(row.get(k)) for k in COLS if k not in ("报告", "同步")]
        return hashlib.sha256(json.dumps(values).encode()).hexdigest()

    def lookup():
        hits = records(base, TABLE, [["轮次号", "==", key]], raw=True)
        hits = [r for r in hits if r.get("轮次号") == key]
        if len(hits) > 1:
            die(f"轮次号重复，人工核对：{key}")
        return hits[0] if hits else {}

    def matches(row):
        return all(plain(row.get(k)) == plain(v) for k, v in desired.items())

    def attached(row):
        return "结束" not in run or any(a.get("name") == filename for a in row.get("报告") or [])

    def confirm(predicate):
        for delay in (0, 1, 2):
            time.sleep(delay)
            row = lookup()
            if row and predicate(row):
                return row
        die("写入尚未核实，稍后重跑 sync；不要手工重复加行")

    def update(row, data):
        payload = {"update_records": {row["record_id"]: data}}
        lark("+record-batch-update", *at, "--json", json.dumps(payload, ensure_ascii=False))

    last = json.loads(receipt.read_text(encoding="utf-8")) if receipt.exists() else None
    if last and last.pop("verified", None):
        save(receipt, json.dumps(last))
    row = lookup()
    if last:
        if not row or row["record_id"] != last["record_id"]:
            die("已同步的轮次暂时查不到或记录 ID 改变，不重复建行")
        if not matches(row) and fingerprint(row) != last["fingerprint"]:
            die("远端轮次已被改动，核对两份记录后再同步")
    dirty = {**desired, "同步": ["待补"]}
    if not row:
        if pending.exists():
            die("上次新增轮次的结果不明，先查表，确认未写入才能清除 .pending 再同步")
        save(pending, key)
        lark("+record-batch-create", *at, "--json", json.dumps({"create_records": [dirty]}, ensure_ascii=False))
        row = confirm(matches)
    if not matches(row):
        if (plain(row.get("状态")) == "已收尾" or not str(row.get("修订")).isdigit() or
                int(row["修订"]) >= int(desired["修订"])):
            die("远端已收尾或存在并发修改，保留两份记录，不覆盖")
        update(row, dirty)
        row = confirm(matches)
    saved = dict(record_id=row["record_id"], fingerprint=fingerprint(row))
    save(receipt, json.dumps(saved))
    pending.unlink(missing_ok=True)
    if not attached(row):
        if plain(row.get("同步")) == "已核对":
            update(row, {"同步": ["待补"]})
        # 只传程序从轮次生成的文本，不上传工作目录里的原始文件。
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / filename).write_text(text, encoding="utf-8")
            lark("+record-upload-attachment", *at, "--record-id", row["record_id"], "--field-id", "报告",
                 "--file", "./" + filename, cwd=tmp)
        row = confirm(lambda r: matches(r) and attached(r))
    if plain(row.get("同步")) != "已核对":
        update(row, {"同步": ["已核对"]})
        row = confirm(lambda r: matches(r) and attached(r) and plain(r.get("同步")) == "已核对")
    save(receipt, json.dumps(dict(saved, verified=digest)))
    print(f'{key} 已核对 · {row["record_id"]}')


def case_values(run, cases):
    """同一用例多环境合并，按最弱证据记。旧行整轮未执行则不动。"""
    priority = ["有问题", "阻塞", "未执行", "部分通过", "通过"]
    worst = min(cases, key=lambda c: priority.index(result(c)))
    state = result(worst)
    if all(result(c) == "未执行" for c in cases):
        return None
    evidence = worst
    if state == "未执行":
        state = "部分通过"
        evidence = min((c for c in cases if result(c) != "未执行"), key=lambda c: priority.index(result(c)))
    obs = next(a for a in reversed(evidence["尝试"]) if a["结果"] == result(evidence))
    bugs = sorted({b for c in cases for a in c["尝试"] for b in a.get("Bug", "").split(",") if b})
    ref = run["轮次号"] + " / " + worst["编号"]
    missing = f'未执行，{worst["尝试"][-1]["边界"]}' if evidence is not worst else obs.get("边界", "本轮实装")
    bound = f'{ref} · 共 {len(cases)} 项 · ' + missing
    gap = worst["尝试"][-1] if evidence is not worst else obs
    follow_up = gap.get("补测", run["下一步"])
    short = lambda s: s if len(s) <= 120 else s[:119] + "…"
    stamp = max(a["时间"] for c in cases for a in c["尝试"] if a["结果"] != "未执行")
    return {"结果": state, "测试版本": run["测试版本"], "所属版本": run["所属版本"], "测试时间": stamp,
            "已验证结果": short(obs["所见"]), "实际操作路径": short(obs["操作"]), "未覆盖或证据边界": short(bound),
            "证据索引": ",".join(bugs), "下次怎么测": short(follow_up) if state != "通过" else ""}


def update_cases(base, run):
    grouped = {}
    for c in run["场景"].values():
        if c.get("用例"):
            grouped.setdefault(c["用例"], []).append(c)
    tables = [t for t in names(lark("+table-list", "--base-token", base)) if ALIAS.get(t, t) == "测试用例"]
    if len(tables) != 1:
        die("需要唯一的测试用例表")
    table = tables[0]
    rows = records(base, table)
    updates = {}
    for number, cases in grouped.items():
        data = case_values(run, cases)
        if not data:
            continue
        check("测试用例", data, {})
        found = [r for r in rows if r.get("编号") == number]
        if len(found) != 1:
            die(f"用例 {number} 找不到或重号")
        row = found[0]
        if not set(split_mods(row.get("模块", ""))) & set(split_mods(run["模块"])):
            die(f"用例 {number} 模块不符")
        if all(row.get(k, "") == v for k, v in data.items()):
            continue
        if row.get("测试时间"):
            try:
                old = datetime.fromisoformat(row["测试时间"])
                if old >= datetime.fromisoformat(data["测试时间"]):
                    die(f"用例 {number} 已有同一时间或更新的结果，拒绝覆盖")
            except (ValueError, TypeError):
                die(f"用例 {number} 旧时间无时区或格式不明，请核对后用原工具更新")
        elif row.get("结果"):
            die(f"用例 {number} 已有结果但缺时间，请先核对")
        updates[row["record_id"]] = data
    ids = list(updates)
    for i in range(0, len(ids), 200):
        batch = {rid: {k: [v] if k in ("结果", "所属版本") else v or None for k, v in updates[rid].items()}
                 for rid in ids[i:i + 200]}
        lark("+record-batch-update", "--base-token", base, "--table-id", table,
             "--json", json.dumps({"update_records": batch}, ensure_ascii=False))
    if updates:
        after = {r["record_id"]: r for r in records(base, table)}
        if any(after.get(rid, {}).get(k, "") != v for rid, data in updates.items() for k, v in data.items()):
            die("用例回读不符，核对现场再补写")
    print(f"测试用例更新 {len(updates)} 条")
