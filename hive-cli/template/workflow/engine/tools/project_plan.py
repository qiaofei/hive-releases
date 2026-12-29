"""项目经理的共同规划。只读 show，明确委托才 init、记决定或逐行调整计划。"""
import argparse
import hashlib
import html
import json
import re
import secrets
import sys
import time
import tomllib
from contextlib import contextmanager, redirect_stdout
from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import needs_views
import role_skills
from lark_common import add_options, find, lark, records, token
from needs_backup import files
from needs_identity import me, one
from needs_schema import NEED_TABLES, link
from records_common import conf_path, die

DOC, TABLE = "项目规划", "项目计划"
TYPES = ("阶段", "计划事项", "里程碑")
STATES = ("待讨论", "已计划", "进行中", "已完成", "暂缓", "取消")
DATES = ("计划开始", "计划完成", "预计完成")
BAR = {"start_time": "计划开始", "end_time": "计划完成", "title": "名称"}
READY = "阶段、事项和里程碑见项目计划表。"
BUSY = "【项目计划更新中 · "


def access():
    """和 mine 同一套认人办法。先核项目名单，再解析可能需要调用飞书的链接。"""
    path = conf_path()
    if not path:
        die("找不到 workflow/config.toml")
    manager = role_skills.project_roles(path.parent.parent).get("project-manager", {})
    if not isinstance(manager, dict) or manager.get("enabled", True) is not True:
        die("本项目未启用项目经理。成员可以请助理评估自己的工作。")
    try:
        cfg = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        die(f"读不了 {path}：{exc}")
    project, people = cfg.get("project", {}), cfg.get("people", {})
    leaders = project.get("leaders") if isinstance(project, dict) else None
    if not isinstance(leaders, list) or not leaders or not all(isinstance(x, str) and x.strip() for x in leaders):
        die("项目经理未启用。请在 workflow/config.toml 的 [project] 用 leaders 数组列出 [people] 中的一位或多位 Leader")
    if not isinstance(people, dict) or not set(leaders) <= people.keys():
        die("[project] leaders 的每个名字都要列在 [people] 里")
    aliases = {name: [ids] if isinstance(ids, str) else ids for name, ids in people.items()}
    if not all(isinstance(ids, list) and ids and all(isinstance(x, str) and x.strip() for x in ids) for ids in aliases.values()):
        die("[people] 要填写 git 姓名或邮箱")
    who = me(aliases)
    if who not in leaders:
        die(f"{who} 不在 [project] leaders 里，只有 Leader 能调用项目经理。共同计划可在飞书按本人权限查看")
    test = cfg.get("test", {})
    if not isinstance(test, dict) or not all(isinstance(test.get(k), str) and test[k].strip() for k in ("folder", "base")):
        die("项目规划需要 [test] folder 团队文件夹和 base 项目多维表格")
    try:
        zone = ZoneInfo(test.get("tz") or "Asia/Singapore")
    except (ZoneInfoNotFoundError, ValueError, TypeError):
        die("请核对 [test] tz 团队时区")
    owners = cfg.get("owners") or people
    if not isinstance(owners, dict):
        die("请核对 [owners] 团队称呼")
    return who, zone, list(owners), token(test["folder"], "folder"), test["base"]


def schema(tid, chains, owners):
    def select(names):
        return {"type": "select", "multiple": False, "options": [{"name": n} for n in names]}

    text = {"type": "text"}
    return {"名称": text, "类型": select(TYPES), "所属阶段": link(tid), "目标说明": text, "负责人": select(owners),
            **{k: {"type": "datetime", "style": {"format": "yyyy/MM/dd"}} for k in DATES},
            "状态": select(STATES), "关联链路": link(chains), "进展记录": text}


COLUMNS = tuple(schema(None, None, ()))


def table_ids(base):
    tables = find(lark("+table-list", "--base-token", base), "tables")
    if not isinstance(tables, list) or not tables:
        die("读不到项目多维表格的表清单")
    ids = {t["name"]: t["id"] for t in tables}
    if "链路" not in ids:
        die("现有项目多维表格中缺「链路」表，先核对 [test] base 和需求表")
    return ids


def init_views(base, tid, fields):
    args = ["--base-token", base, "--table-id", tid]
    vs = needs_views.views(base, tid)
    for name, kind in (("表格", "grid"), ("甘特图", "gantt")):
        v = next((v for v in vs if v["name"] == name), None)
        if v and v["type"] != kind:
            die(f"「{name}」已有同名的其他类型视图，请先核对")
        if v:
            continue
        if kind == "grid" and len(vs) == 1 and vs[0]["type"] == "grid":
            lark("+view-rename", *args, "--view-id", vs[0]["id"], "--name", name)
        else:
            lark("+view-create", *args, "--json", json.dumps({"name": name, "type": kind}))
    gantt = "甘特图"
    bar = needs_views.get(base, gantt, "timebar", tid) if any(v["name"] == gantt for v in vs) else None
    # 时间条可按列名设置，飞书读回的是字段 ID。
    by_id = {f["id"]: name for name, f in fields.items() if f.get("id")}
    if not bar or {k: by_id.get(v, v) for k, v in bar.items()} != BAR:
        needs_views.put(base, gantt, "timebar", BAR, tid)
    group = [{"field": "类型", "desc": False}]
    if needs_views.get(base, gantt, "group", tid) != group:
        needs_views.put(base, gantt, "group", {"group_config": group}, tid)


def plan_table(base, owners, init):
    ids = table_ids(base)
    tid = ids.get(TABLE)
    if not tid:
        if not init:
            return None
        # 先建有名称和三种类型的表，取得表 ID 后才能建指向本表的列。
        first = schema(None, ids["链路"], owners)
        cols = [{"name": k, **first[k]} for k in ("名称", "类型")]
        lark("+table-create", "--base-token", base, "--name", TABLE, "--fields", json.dumps(cols, ensure_ascii=False))
        tid = table_ids(base).get(TABLE) or die("新表还读不到，先重查，别重复建表")
    spec = schema(tid, ids["链路"], owners)
    args = ["--base-token", base, "--table-id", tid]
    # 飞书返回的字段数组没有固定顺序。表和字段从同一次响应读，按主字段 ID 认首列。
    detail = lark("+table-get", *args).get("data") or {}
    table = detail.get("table") or {}
    live = {f["name"]: f for f in detail.get("fields") or []}
    primary = table.get("primary_field")
    if (table.get("id") != tid or table.get("name") != TABLE or not primary
            or live.get("名称", {}).get("id") != primary or "类型" not in live):
        die("同名「项目计划」表的首列或类型列不符，请核对，未接管")
    for k, f in spec.items():
        if k not in live:
            continue
        actual = live[k]
        if (actual.get("type") != f["type"] or actual.get("multiple") and f["type"] == "select"
                or f["type"] == "link" and (actual.get("link_table") != f["link_table"] or actual.get("bidirectional"))
                or k in ("类型", "状态") and not {o["name"] for o in f["options"]} <= {o["name"] for o in actual.get("options") or []}):
            die(f"已有「{TABLE}」的「{k}」列不符，请先核对，不覆盖")
    missing = [{"name": k, **v} for k, v in spec.items() if k not in live]
    if missing:
        if not init:
            die("项目计划列不全，确认后用 init 接着补齐")
        lark("+field-create", *args, "--json", json.dumps(missing, ensure_ascii=False))
        plan_table(base, owners, False)  # 批量建列可能中途失败。
    if init:
        if "负责人" in live:
            with redirect_stdout(sys.stderr):  # 补选项的提示不混进 show 的 JSON。
                add_options(base, tid, owners, "负责人", seen=live["负责人"])
        init_views(base, tid, live)
    return tid


def document(folder, create=False):
    found = [f for f in files(folder) if f.get("name") == DOC]
    if not found:
        if not create:
            return None
        body = f"<title>项目规划</title><h1>目标、约束和取舍</h1><p>以最近确认的决定为准。</p><p>{READY}</p>"
        got = lark("+create", "--parent-token", folder, "--content", body, service="docs")
        if find(got, "warnings"):
            die(f"创建文档有提示，请先重查：{find(got, 'warnings')}")
        created = document(folder)
        if not created or created["document_id"] != find(got, "document_id"):
            die("无法核实新文档，先查看团队文件夹，不要重复创建")
        return created
    if len(found) != 1 or found[0].get("type") != "docx" or not found[0].get("token"):
        die("团队文件夹中「项目规划」重名或类型不符，请先核对")
    docid = found[0]["token"]
    doc = find(lark("+fetch", "--doc", docid, service="docs"), "document") or {}
    if doc.get("document_id") != docid or not doc.get("revision_id") or not isinstance(doc.get("content"), str):
        die("未完整读到项目规划文档，请核对文档和权限")
    return {**doc, "url": found[0].get("url")}


def paragraphs(doc):
    return [html.unescape(re.sub(r"<[^>]+>", "", p.replace("<br/>", "\n")))
            for p in re.findall(r"<p\b[^>]*>(.*?)</p>", doc["content"], re.S)]


def pending(doc):
    return [line for line in paragraphs(doc) if line.startswith(BUSY)]


def write_doc(folder, doc, text, replace=None):
    """带修订号改一个明确的句子或追加一段，读回核对。"""
    content = html.escape(text, quote=False).replace("\n", "<br/>")
    args = (["str_replace", "--pattern", replace, "--content", content] if replace
            else ["append", "--content", f"<p>{content}</p>"])
    result = lark("+update", "--doc", doc["document_id"], "--revision-id", str(doc["revision_id"]),
                  "--command", *args, service="docs")
    after = document(folder)
    if (not after or after["document_id"] != doc["document_id"] or after["revision_id"] == doc["revision_id"]
            or text not in paragraphs(after) or find(result, "warnings") or find(result, "result") in ("failed", "partial_success")):
        die("规划文档更新未核实，请重看文档，不要重复写")
    return after


def decision(folder, doc, note):
    if note in paragraphs(doc):
        die("项目规划已有这条决定，无需重复追加")
    write_doc(folder, doc, note)


@contextmanager
def editing(folder, doc, stamp):
    """Base 没有按旧值改一格的命令。各台机器先在同一文档上按修订号取得写权，持有到表格读回。"""
    marker = f"{BUSY}{stamp} · {secrets.token_hex(6)}】"
    lines = paragraphs(doc)
    if doc["content"].count(READY) != int(READY in lines):
        die("项目规划中有重复的计划表说明，请先核对")
    held = None
    try:
        held = write_doc(folder, doc, marker, READY if READY in lines else None)
        if pending(held) != [marker]:
            die("项目规划中有多处更新提示，请核对在途写入")
        yield
    finally:
        # 取得写权的请求可能送达后才断线。只恢复同一文档中本次生成的唯一标记。
        current = document(folder)
        if (current and current["document_id"] == doc["document_id"] and marker in paragraphs(current)
                and html.unescape(current["content"]).count(marker) == 1):
            write_doc(folder, current, READY, marker)
        elif held:
            die("本次更新提示已变化，请核对表格实际写入结果，未再改动文档")


def day(value, zone):
    if not value:
        return ""
    d = (datetime.fromtimestamp(value / 1000, timezone.utc) if isinstance(value, (int, float))
         else datetime.fromisoformat(value))
    if not d.tzinfo:
        d = d.replace(tzinfo=timezone.utc)
    # 和需求表一样，日期值为 UTC 零点，人在界面选的本地零点换到团队时区。
    utc = d.astimezone(timezone.utc)
    return (utc if (utc.hour, utc.minute) == (0, 0) else d.astimezone(zone)).date().isoformat()


def read(base, table, cols):
    manifest = {}
    rows = records(base, table, only=cols, raw=True, manifest=manifest)
    if missing := set(cols) - manifest["columns"].keys():
        die(f"{table} 读取不完整，缺列 {'、'.join(sorted(missing))}")
    return rows


def read_rows(base, tid, zone):
    rows = {}
    for r in read(base, tid, COLUMNS):
        rows[r["record_id"]] = {**{c: one(r.get(c)) for c in ("类型", "负责人", "状态")},
                               **{c: day(r.get(c), zone) for c in DATES},
                               **{c: sorted(x["id"] for x in r.get(c) or []) for c in ("所属阶段", "关联链路")},
                               **{c: r.get(c) or "" for c in ("名称", "目标说明", "进展记录")}}
    return rows


def read_chains(base):
    return {r["record_id"]: {k: r.get(k) or "" for k in ("编号", "链路")} for r in read(base, "链路", ["编号", "链路"])}


def numbers(text):
    return set(re.findall(r"NO\.\d+", text))


def references(base, ids):
    """只按目标说明里的编号追查，换版和退池后行 ID 会变。空列表或多条都留给项目经理核实。"""
    found = {key: [] for key in sorted(ids)}
    if not found:
        return {}
    for table in NEED_TABLES:
        facts = ["计划开始", "计划完成", "进度", "验收场景", "验收证据", "前置"]
        cols = ["编号", "需求", "状态", "链路", *facts] + (["版本", "排期", "节点"] if table == "版本" else [])
        for r in read(base, table, cols):
            if r.get("编号") in found and not r.get("节点"):
                found[r["编号"]].append({"表": table, "需求": r.get("需求"), "状态": one(r.get("状态")),
                                        "版本": one(r.get("版本")), "排期": one(r.get("排期")),
                                        **{c: r.get(c) for c in facts},
                                        "链路": sorted(x["id"] for x in r.get("链路") or [])})
    return found


def resolve(value, candidates, col):
    """链路认 S 编号，阶段认本表的阶段名或行 ID。飞书允许悬空关联，写前自己核。"""
    ids = set()
    for key in re.split("[,，]", value) if value else []:
        hits = [rid for rid, name in candidates.items() if key.strip() in (rid, name)]
        if not key.strip() or len(hits) != 1:
            die(f"「{col}」找不到唯一的「{key}」，请核对")
        ids.add(hits[0])
    return sorted(ids)


def changes(args, owners, rows, chains, stamp):
    old = {}
    if args.action == "set":
        old = rows.get(args.record_id) or die("计划行已不存在，请重新查看")
    patch = {}
    for entry in args.fields:
        col, sep, val = entry.partition("=")
        val = val.strip()
        if not sep or col in patch or col not in COLUMNS:
            die(f"请按 列名=值 填写，每列只写一次。请检查「{col}」")
        if col == "所属阶段":
            val = resolve(val, {k: r["名称"] for k, r in rows.items() if r["类型"] == "阶段"}, col)
        elif col == "关联链路":
            val = resolve(val, {k: v["编号"] for k, v in chains.items()}, col)
        elif col in DATES and val:
            try:
                if date.fromisoformat(val).isoformat() != val:
                    raise ValueError
            except ValueError:
                die(f"「{col}」要有效日期 YYYY-MM-DD")
        elif col == "负责人" and val and val not in owners:
            die("负责人请用团队称呼")
        patch[col] = val
    if not old:
        patch.setdefault("状态", "待讨论")
    row = {**old, **patch}
    if not row.get("名称") or row.get("类型") not in TYPES or row.get("状态") not in STATES:
        die("请核对名称、类型（阶段、计划事项、里程碑）和状态")
    if old and row["类型"] != old["类型"] and "阶段" in (row["类型"], old["类型"]):
        die("阶段行可能被其他事项引用，请保留原类型")
    if row["类型"] == "阶段" and row.get("所属阶段"):
        die("阶段行的所属阶段留空")
    if not old and any((r["类型"], r["名称"]) == (row["类型"], row["名称"]) for r in rows.values()):
        die("同类同名计划已存在，先核对该行，别重复添加")
    start, end = row.get("计划开始", ""), row.get("计划完成", "")
    if row["类型"] == "里程碑" and start != end:
        die("里程碑的计划开始和计划完成须为同一天，未定时两列都留空")
    if start and end and start > end:
        die("计划完成不能早于计划开始")
    note = patch.get("进展记录")
    if not note:
        die("请用 进展记录=… 写明本次进展、调整理由或完成依据，工具会保留原记录")
    line = f"{stamp} · {note}"
    history = old.get("进展记录", "")
    if f"\n{line}\n" in f"\n{history}\n":
        die("这条进展已记过，请重看计划")
    patch["进展记录"] = history + ("\n" if history else "") + line
    return patch


def history(base, tid, rid):
    """只核本次要改的行。两条足以确认本次编辑是否紧跟刚读过的版本。"""
    result = lark("+record-history-list", "--base-token", base, "--table-id", tid,
                  "--record-id", rid, "--page-size", "2")
    data = result.get("data") or {}
    for events in data.values():
        # lark-cli 1.0.100 起历史条目的字段叫 rev，旧版叫 version
        if isinstance(events, list) and all(isinstance(e, dict) and ("version" in e or "rev" in e) for e in events):
            return [e["version"] if "version" in e else e["rev"] for e in events]
    die(f"无法核实 {rid} 的记录历史，先查看飞书中的最新记录")


def save(base, tid, zone, rid, patch, before):
    values = {}
    for k, v in patch.items():
        if k in ("所属阶段", "关联链路"):
            v = [{"id": key} for key in v]
        elif k in ("类型", "负责人", "状态") and v:
            v = [v]
        values[k] = v or None
    action, body = (("update", {"update_records": {rid: values}}) if rid else ("create", {"create_records": [values]}))
    got = lark("+record-batch-" + action, "--base-token", base, "--table-id", tid, "--json", json.dumps(body, ensure_ascii=False))
    ids = find(got, "record_id_list")
    # batch-update 成功也可能只返回 ignored_fields。用原 ID 读回，不能只相信回执。
    if find(got, "ignored_fields") or (not rid and (not ids or len(ids) != 1)) or (rid and ids and ids != [rid]):
        die("未收到完整写入回执，请重读计划，不要直接重试")
    target = rid or ids[0]
    row = read_rows(base, tid, zone).get(target)
    if not row or any(row.get(k) != v for k, v in patch.items()):
        die("写后读回不符，请重读计划，核对哪些已经写入")
    if rid:
        after = history(base, tid, rid)
        for _ in range(5):  # 历史比写入晚一两秒才出现，还和写前一样就等一下再读
            if after != before:
                break
            time.sleep(1)
            after = history(base, tid, rid)
        if not after or after[1:2] != before[:1]:
            die(f"{rid} 已提交，但写入期间可能另有直接编辑。请核对飞书记录历史中的改前、改后值，勿重试或签收")
    return f"已核对 {target} {row['名称']} · {row['进展记录'].splitlines()[-1]}"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="action", required=True)
    sub.add_parser("show", help="只读共同文档、计划和链路")
    sub.add_parser("init", help="经 Leader 同意，建缺的文档、表和视图")
    for verb in ("add", "set", "decision"):
        cmd = sub.add_parser(verb)
        cmd.add_argument("seen", help="讨论依据的 show 核对码")
        if verb == "decision":
            cmd.add_argument("text", help="决定、理由和重看条件")
        else:
            if verb == "set":
                cmd.add_argument("record_id")
            cmd.add_argument("fields", nargs="+", metavar="列名=值")
    args = p.parse_args()
    who, zone, owners, folder, base_link = access()
    base = token(base_link, "base")
    doc = document(folder)
    busy = doc and pending(doc)
    if busy and args.action != "show":
        die("项目计划更新中，请稍后重新 show。若上次写入中断，请先核实其结果和文档中的更新提示")
    tid = plan_table(base, owners, args.action == "init")
    if args.action == "init" and not doc:
        doc = document(folder, create=True)
    chains = read_chains(base)
    rows = read_rows(base, tid, zone) if tid else {}
    refs = references(base, {key for r in rows.values() for key in numbers(r["目标说明"])})
    seen = snapshot(base, tid, doc, rows, chains, refs) if doc and tid else None
    if args.action in ("init", "show"):
        state = {"Leader": who, DOC: doc and doc["content"], "文档链接": doc and doc["url"], TABLE: rows if tid else None,
                 "计划表链接": tid and base_link.split("?")[0].split("#")[0] + "?table=" + tid, "链路": chains, "目标涉及的需求": refs}
        if busy:
            state["提示"] = "更新中，先核实进行中的写入，再重新查看"
        elif seen:
            state["核对码"] = seen
        else:
            state["缺少"] = [k for k in (DOC, TABLE) if state[k] is None]
        print(json.dumps(state, ensure_ascii=False, indent=2))
        return
    if not doc or not tid:
        die("缺少项目规划文档或项目计划表，经 Leader 同意后先 init")
    if args.seen != seen:
        die("讨论后规划、链路或相关需求有变化，请重新 show，对照变化重算影响")

    def recheck():
        # refs 保留讨论中的旧目标，也包括本次才提到的编号。先核依据，最后核即将写入的计划行。
        if references(base, refs) != refs or read_chains(base) != chains or read_rows(base, tid, zone) != rows:
            die("核查期间相关需求、链路或计划有变化，请重新 show，对照变化重算影响")

    stamp = f"{datetime.now(zone).date()} · {who}"
    if args.action == "decision":
        if not args.text.strip():
            die("决定内容不能为空")
        refs.update(references(base, numbers(args.text) - refs.keys()))
        recheck()
        decision(folder, doc, f"{stamp} · {args.text.strip()}")
        print("已读回核对项目规划中的决定")
    else:
        patch = changes(args, owners, rows, chains, stamp)
        rid = getattr(args, "record_id", None)
        scope = numbers(patch.get("目标说明", ""))
        refs.update(references(base, scope - refs.keys()))
        if scope and "关联链路" not in patch and not rows.get(rid, {}).get("关联链路"):
            # 明确给了关联（包括清空）照人说的。没有现成关联，每个需求都唯一指向一条已知链路才自动补。
            needs = [refs[key] for key in scope]
            if all(len(v) == 1 and len(v[0]["链路"]) == 1 and v[0]["链路"][0] in chains for v in needs):
                patch["关联链路"] = sorted({v[0]["链路"][0] for v in needs})
        with editing(folder, doc, stamp):
            before = history(base, tid, rid) if rid else []
            recheck()
            result = save(base, tid, zone, rid, patch, before)
        print(result)


def snapshot(base, tid, doc, rows, chains, refs):
    state = [base, tid, doc["document_id"], doc["revision_id"], rows, chains, refs]
    return hashlib.sha256(json.dumps(state, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


if __name__ == "__main__":
    main()
