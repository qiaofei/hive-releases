"""当班助理的表快照。只有明确授权且完整核实的代接动作可以写表。"""
from collections import Counter
from functools import cache
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
from zoneinfo import ZoneInfo

import night_assist
import work_records
import autonomy
import lark_cache
import night_level as levels
from lark_common import items, lark, plain, records, throttled, token
from needs_identity import TOOK, folks, inbox, me, one, person, state, thisver
from needs_notify import login
from records_common import conf, die, split_mods

# 未读到列与格子为空的含义不同。特别是前置、任务和处理去向，不能缺列放行。
REQUIRED = {
    "版本": "编号 版本 排期 节点 状态 负责人 需求 模块 验收场景 来源 前置 任务 PR 进度",
    "需求池": "编号 状态 来源",
    "Bug与优化": "编号 归属 所属版本 原话 处理状态 处理去向 任务 需求",
    "待办": "编号 负责人 状态",
    "调研": "编号 负责人 状态",
    "沟通": "编号 状态 给谁 类型 提出人 内容 回复",
}


def digest(value):
    return sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def identity(wf):
    test, owners, people = conf()
    if not test.get("base"):
        die("当班助理需要 workflow/config.toml 的 [test] base 和 [people]")
    who = person(owners, me(people))
    base = token(test["base"], "base", timeout=30)
    account, label = login(timeout=30)
    origin = wf.git("remote", "get-url", "origin", check=False)
    return base, who, digest([str(wf.MAIN), origin, base, who, account]), dict(name=label, open_id=account)


def look(base, last):
    """先问各张表改没改。问不到照旧整张读，限流了就停，别接着读。"""
    try:
        last.look(lark("+table-list", "--base-token", base, timeout=30))
    except (SystemExit, OSError, subprocess.TimeoutExpired) as exc:
        if throttled(exc):
            die(f"表清单没读到：{exc}")


def read(base, table, columns=None, last=None):
    try:
        manifest = {}
        kept = last and last.get(table)
        rows, manifest = kept or (records(base, table, raw=True, manifest=manifest), manifest)
        if missing := set(REQUIRED[table].split()) - manifest["columns"].keys():
            die("缺列 " + "、".join(sorted(missing)))
        if last and not kept:
            last.put(table, rows, manifest)
        if columns is not None:
            columns[table] = set(manifest["columns"])
        return rows
    except (SystemExit, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        die(f"{table} 没读全：{exc}")


def version(rows):
    current = thisver(rows)
    if len(current) != 1 or any(one(r.get("排期")) == "本版" and not one(r.get("版本")) for r in rows):
        return ""
    return current[0]


def author_columns(base):
    # 列名可以随意起，来源文字也能改。只认系统字段类型和飞书用户 ID。
    fields = items(lark("+field-list", "--base-token", base, "--table-id", "版本", timeout=30))
    return {f["type"]: f["name"] for f in fields if f.get("type") in ("created_by", "updated_by")}


def direct(row, columns, rules, ver):
    mods = row.get("模块")
    if not rules or not isinstance(mods, list) or len(mods) != 1 or not ver:
        return False
    for source, module, cycle in rules:
        if mods != [module] or ver != cycle:
            continue
        for kind in ("created_by", "updated_by"):
            users = row.get(columns.get(kind))
            if not (isinstance(users, list) and len(users) == 1
                    and isinstance(users[0], dict) and users[0].get("id") == source):
                break
        else:
            return True
    return False


def references(value):
    return re.split(r"[\s,，、;；]+", plain(value).strip()) if plain(value).strip() else []


def dependencies(wf, row, index, tip):
    """旧调用方只读第一条理由，未阻塞时返回空串。"""
    causes = dependency_blockers(wf, row, index, tip)
    return causes[0]["reason"] if causes else ""


def dependency_blockers(wf, row, index, tip):
    """保留所有未满足的前置。不能看到第一个待合任务就漏掉后面的未知编号。"""
    blocked = []
    for key in references(row.get("前置")):
        prior = index.get(key)
        if not prior or key == row["编号"] or one(prior.get("状态")) not in ("待测试", "待验收", "已验收"):
            blocked.append(dict(code="unconfirmed", key=key, reason=f"前置 {key} 未唯一确认交付"))
            continue
        tasks = references(prior.get("任务"))
        if not tasks and one(prior.get("状态")) == "已验收":
            continue  # 不经 Hive 做的没有任务名。本人收过就算交付，代码到没到位开工核对时看
        if not tip or not tasks:
            blocked.append(dict(code="unknown", key=key, reason=f"无法核实前置 {key} 的交付起点或任务"))
            continue
        for task in tasks:
            if not wf.repo.contains_task(tip, task, preview=True):
                blocked.append(dict(code="dependency", key=key, record=prior.get("record_id"), task=task,
                                    reason=f"前置 {key} 的 {task} 还没进入开发起点，或原交付已变化"))
    return blocked


def ends(wf, into):
    """开发起点，和远端那一头（要用时才去取）。从 main 起的项目两头都是最新的 origin/main，取不到就给空。
    别的项目拿远端只看合没合，取不到时看上次取到的，免得合过的又说成没合。"""
    main = wf.PR_STAGE in (3, 4)

    @cache
    def remote():
        fresh = wf.repo.fetch(into)
        return wf.git("rev-parse", "--verify", "-q", f"refs/remotes/origin/{into}", check=False) if fresh or not main else ""
    return remote() if main else wf.git("rev-parse", "--verify", "-q", "HEAD", cwd=wf.ROOT, check=False), remote


def decide(wf, kind, row, ver, policy, index, tip, remote, columns, me_key, blockers):
    """先核独立操作授权。值守接 Work 另核范围，不能复用写表、代回或开发权限。"""
    allowed = policy.get("this")  # 本人在本班点名批过这一条
    level = policy.get("level") or 0
    if kind == "沟通":
        if state("沟通", row) != "开着" or one(row.get("类型")) != "提问" or folks(row.get("给谁")) != {me_key}:
            return "draft", "只看或对方已回，查证后拟跟进，不发送、不置已读"
        if (policy.get("no_replies") or not policy.get("replies")) and not allowed:
            return "draft", "L1 只拟回复，本人点头才发" if level == 1 else "本人关了直接回，查证并拟回复"
        return "reply", "能用项目原件查实的直接回；要承诺、排期或取舍的拟草稿交本人批"
    if kind in ("待办", "调研"):
        if not policy.get("personal") and not allowed:
            return "follow", "只列出来，本人点名才动手"
        return "prepare", "准备材料，保留待交付或待确认事项"
    if not ver:
        return "hold", "没有唯一本版"
    if one(row.get("版本" if kind == "需求" else "所属版本")) != ver:
        return "hold", "不在本版"
    others = {v.casefold() for v in split_mods(plain(row.get("归属")))} - {me_key} if kind == "bug" else set()
    if policy.get("verification") and not others and (step := levels.check(wf, kind, row, tip, remote, blockers)):
        return step
    if plain(row.get("任务")).strip() or plain(row.get("PR")).strip():
        return "follow", "已有任务或 PR，查证进度，不重复开工"
    if kind == "bug":
        if one(row.get("处理状态")) not in ("新", "重开"):
            return "follow", "只核进度或复测"
        if one(row.get("处理去向")) not in ("", "AI直接修") or not plain(row.get("原话")).strip():
            return "hold", "需核实修复范围或处理去向"
        if (policy.get("no_bugs") or not policy.get("bugs")) and not allowed:
            return "inspect", "仅查证、复现，本人点名才修"
        if others and not allowed:
            return "inspect", f"和 {'、'.join(sorted(others))} 共有归属，仅查证、复现；要修先请本人批"
        return "verify", "复现、找到原行为依据、确认只做局部可逆修复后才可开工"
    status = one(row.get("状态"))
    if status not in ("待确认", "已确认"):
        return "follow", "核对进度、阻塞或验收，沿用原任务"
    if status == "已确认" and policy.get("project_hold"):
        return "hold", "项目授权、检出或检查条件待核，先暂停开发"
    if not all(autonomy.substantive(plain(row.get(field))) for field in ("需求", "验收场景")):
        return "hold", "需求或验收场景缺失"
    if status == "待确认":
        if allowed or direct(row, columns, policy.get("accept"), ver):
            return "accept", "本人批过或来源与模块符合代接授权。核范围后单独代接，再判断开发权"
        return "hold", "待本人确认，缺代接授权或未核实来源、全部模块和版本"
    # The same grade decision as chat and the workbench. Existing shift limits
    # can narrow it and a separate one-item grant retains its original meaning.
    choice = autonomy.options(dict(entry="watch", level=level, kind="confirmed"))
    go = (policy.get("needs") and (not level or choice["action"] == "candidate")) or allowed
    if not go and not policy.get("project") and not policy.get("needs"):
        return "inspect", "已确认，未授权开发，要做先请本人批"
    blockers.extend(dependency_blockers(wf, row, index, tip))
    if blockers:
        if not go:
            blockers.append(dict(code="permission", reason="开工还需本人点头"))
        return "hold", "；".join(b["reason"] for b in blockers)
    if not go:
        return "plan", "已确认。先写方案，要定的一次问清，本人点头再开工"
    if policy.get("project"):
        if choice["action"] != "candidate":
            return "plan", choice["reason"]
        if policy.get("assist") is False:
            return "plan", "协同班和旧班只核实原件、准备做法，不自动交办项目开发"
        return "verify", "已确认，核实项目范围与独立验收后，只交本机候选"
    return "verify", "已确认，核实验收完整、交互取舍及可撤回性后可开工到 PR"


def automatic(scope, kind, key, row, action, ver, fields, me_key):
    """Only unambiguous, unstarted originals. This never grants an external action."""
    if action in ("hold", "verify", "reply", "assist", "accept") or row.get("任务") or row.get("PR"):
        return ""
    if (kind == "待办" and "todo" in scope and
            night_assist.screen(kind, row, key, True, fields[kind])[0] == "assist"):
        return "todo"
    if (kind == "沟通" and "question" in scope and re.fullmatch(r"R-\d+", key)
            and state(kind, row) == "开着" and one(row.get("类型")) == "提问"
            and folks(row.get("给谁")) == {me_key} and not row.get("回复")
            and autonomy.substantive(plain(row.get("内容")))):
        return "question"
    if (kind == "bug" and "bug" in scope and action == "inspect" and ver
            and one(row.get("所属版本")) == ver and one(row.get("处理状态")) == "新"
            and one(row.get("处理去向")) == "AI直接修" and one(row.get("严重度")) == "低"
            and not row.get("需求") and {v.casefold() for v in split_mods(plain(row.get("归属")))} == {me_key}):
        return "bug"
    return ""


def snapshot(wf, binding, policy, scope, *, checking=None, kind=None, cached=False):
    """cached：定时查表用，没变的表沿用上次读到的。动手前复核、预览都不用。"""
    base, who, actual, account = identity(wf)
    if actual != binding:
        die("项目、表格或本人身份变了，停止沿用本班授权")
    if "tiers" not in policy:  # 15.15.0 前开的班照旧：修 bug 要另授权，提问只拟草稿，不因升级扩权
        policy = {**policy, "no_bugs": not policy.get("bugs"), "no_replies": True}
    setting = levels.load(wf.STATE)
    can_enqueue = (policy.get("auto") and not scope["readonly"] and setting["level"] in (2, 3)
                   and not setting.get("broken") and setting["scope"])
    scope_keys = set(setting["scope"]) if can_enqueue else set()
    if policy.get("no_bugs"):
        scope_keys.discard("bug")
    policy = levels.limit(policy, setting["level"])
    project = setting.get("project")
    if project:
        policy["project"] = True
        if not policy.get("works") and setting["level"] == levels.WAY:
            policy["needs"] = True
        if not checking and (not scope["only"] or "需求" in scope["only"]):
            import commission_source
            try:
                commission_source.project(wf, setting)
            except (*work_records.ERRORS, subprocess.SubprocessError):
                policy["project_hold"] = True
    elif setting.get("project_lost"):
        policy["project_hold"] = True
    me_key = who.casefold()
    test, _, _ = conf()
    tables = {"需求": "版本", "待办": "待办", "沟通": "沟通", "调研": "调研"}
    if Path(test.get("tool", "")).name == "records-lark.py":
        tables["bug"] = "Bug与优化"
    kinds = scope["only"]
    if checking:
        # 复核一条时只查本版、依赖及对应表，不能借此放宽本班范围。
        selected = kind or ("bug" if checking.startswith("bug:") else "需求")
        if kinds and selected not in kinds:
            die("不在本班范围")
        kinds = [selected]
    # 需求和 bug 要核本版、重号及已有需求接手情况。只盯待办、沟通或调研时不依赖这两张表。
    check_version = not kinds or "需求" in kinds or "bug" in kinds
    fields = {}
    last = lark_cache.Cache(wf.STATE, base, account["open_id"]) if cached else None
    if last:
        look(base, last)
    have = {kind: read(base, table, fields, last) for kind, table in tables.items()
            if not kinds or kind in kinds or kind == "需求" and check_version}
    needs = have.get("需求", [])
    pool = read(base, "需求池", last=last) if check_version else []
    if last:
        last.save()
    ver = version(needs)
    notes = ["没有唯一本版，暂停代接和开发"] if check_version and not ver else []
    if "bug" not in tables and (not kinds or "bug" in kinds):
        notes.append("未配置 records-lark.py，不查 bug")
    elif not scope["ids"]:
        # 带上编号，接班时不用再翻表找。排好序，读回顺序变了 wait 不会白醒；空编号只算条数。
        loose = [plain(r.get("编号")).strip() for r in have.get("bug", ())
                 if not plain(r.get("归属")).strip() and one(r.get("处理状态")) in ("", "新", "重开")]
        named = ["bug:" + n for n in sorted(filter(None, loose), key=lambda n: (not n.isdecimal(), n.zfill(12)))]
        if loose:
            notes.append(f"另有 {len(loose)} 条未分配的 bug（{'、'.join(named[:10]) or '没有编号'}{' 等' if len(named) > 10 else ''}），不自动认领")
    counts = Counter(r.get("编号") for r in needs + pool if not r.get("节点"))
    index = {r["编号"]: r for r in needs if not r.get("节点") and r.get("编号") and counts[r["编号"]] == 1}
    columns = author_columns(base) if policy.get("accept") and (not kinds or "需求" in kinds) else {}
    if policy.get("accept") and (not kinds or "需求" in kinds) and len(columns) != 2:
        notes.append("版本表缺少系统创建人或最后修改人，不能核实直接来源，暂停代接")
    if scope["readonly"]:
        policy = {}
    level = policy.get("level") or 0
    own = [r for r in needs if me_key in folks(r.get("负责人")) and one(r.get("排期")) == "本版"]
    # 前置交付了没有、做完的合了没有，对着开发起点看。都没有就不去取远端。
    asks = any(r.get("前置") for r in own) and (policy.get("needs") or policy.get("allowed") or level >= levels.TAKE)
    done = level >= levels.TAKE and (any(one(r.get("状态")) in levels.DONE for r in own)
                                     or any(one(r.get("处理状态")) in levels.DONE for r in have.get("bug", ())))
    into = wf.target(wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False))
    tip, remote = ends(wf, into) if asks or done else ("", str)
    linked = {int(n) for r in needs + pool if not r.get("节点") and one(r.get("状态")) not in ("不做", "已验收")
              for n in TOOK.findall(plain(r.get("来源")))}
    work = {}
    for kind, rows in have.items():
        if kinds and kind not in kinds:
            continue
        assist = kind in night_assist.FIELDS and policy.get("assist") and policy.get("personal") and level == levels.WAY
        numbers = Counter(plain(r.get("编号")).strip() for r in rows) if assist or scope_keys or kind == "bug" else {}
        blank = 0
        for r in rows:
            if kind == "需求" and (r.get("节点") or one(r.get("排期")) != "本版" or one(r.get("状态")) in ("已验收", "不做")):
                continue
            if kind == "待办" and state("待办", r) in ("已完成", "已取消"):
                continue
            if kind == "调研" and one(r.get("状态")) != "待调研":
                continue
            if kind == "沟通":
                if not inbox(r, me_key):
                    continue
            elif kind == "bug":
                if one(r.get("处理状态")) in ("已修", "不修"):
                    continue
                # 和别人共有的也列出（跟 mine 一致），修不修由 decide 分到要本人批。
                if me_key not in {v.casefold() for v in split_mods(plain(r.get("归属")))}:
                    continue
            elif folks(r.get("负责人")) != {me_key}:
                continue
            number = plain(r.get("编号")).strip()
            key = "bug:" + number if kind == "bug" else number
            if scope["ids"] and key not in scope["ids"]:
                continue
            if not number:  # 一行没编号，不能让整轮查表作废
                blank += 1
                continue
            if key in work or kind == "需求" and number not in index or kind == "bug" and numbers[number] != 1:
                die(f"{kind} 编号重复 {key}，核对后再查")
            grant = policy.get("allowed", {}).get(key)
            # 只认批时那一行、那个状态：批了代接，代接成已确认后开发要另批。
            mine = {**policy, "this": True} if (grant and grant["record"] == r["record_id"]
                                                and grant.get("status", "") == one(r.get("状态"))) else policy
            blockers = []
            action, reason = decide(wf, kind, r, ver, mine, index, tip, remote, columns, me_key, blockers)
            if assist:
                action, reason = night_assist.screen(kind, r, key, numbers[key] == 1, fields[kind])
            if kind == "需求" and not re.fullmatch(r"NO\.\d+", key) or kind == "bug" and not number.isdecimal():
                action, reason = "hold", "需核对原始编号"
            delegated = kind == "bug" and number.isdecimal() and int(number) in linked
            if delegated:
                action, reason = "follow", "已有需求接手这条 bug，先核实原委托"
            category = ""
            if scope["readonly"]:
                action, reason = "inspect", "本班只读"
            elif scope_keys and not delegated and mine is policy and numbers[number] == 1:
                category = automatic(scope_keys, kind, key, r, action, ver, fields, me_key)
                if category:
                    action = "enqueue"
                    reason = "交给项目助理先拟方案，等本人确认" if level == 2 else "交给项目助理在授权范围内办理"

            deps = [index.get(ref) for ref in references(r.get("前置"))] if kind == "需求" else []
            # 沟通、待办、调研不看本版，动手前也只重读自己那张表。把本版算进去，查全表的班一条都回不出去。
            evidence = [kind, r, deps, action, reason, ver if kind in ("需求", "bug") else ""]
            if kind == "需求" and project and one(r.get("状态")) == "已确认":
                # Lowering and then restoring a grade requires a fresh scan, even
                # when the visible row and the recommended action look identical.
                evidence.append(project["revision"])
            revision = digest(evidence)[:20]
            work[key] = dict(kind=kind, rev=revision, action=action, reason=reason, row=r,
                             work_row=work_records.row_identity(base, tables[kind], r["record_id"]),
                             work_key=work_records.identity(base, tables[kind], key, r["record_id"]))
            if category:
                work[key]["category"] = category
            if delegated:
                work[key]["linked"] = True
            if blockers:
                work[key]["blockers"] = blockers
            if deps:
                # 前置从待测走到验收允许，原行、交付或可用性变了要重核。
                work[key]["prerequisites"] = digest([
                    dep and [dep.get("record_id"), dep.get("任务"), dep.get("PR"),
                             one(dep.get("状态")) in ("待测试", "待验收", "已验收")] for dep in deps])
            if action == "verify" and deps:
                work[key]["dependencies"] = [task for dep in deps if dep for task in references(dep.get("任务"))]
            if action == "verify" and level:  # 只用来排先后，不进 rev：别的事变了，不算这一条变了
                waiting = sum(key in references(n.get("前置")) and one(n.get("排期")) == "本版"
                              and one(n.get("状态")) in ("待确认", "已确认", "阻塞") for n in needs)
                work[key]["facts"] = levels.facts(r, waiting, ZoneInfo(test.get("tz") or "Asia/Singapore"),
                                                  mine.get("this", False))
        if blank:
            notes.append(f"{kind}有 {blank} 行没编号，没看。补上编号才看得到")
    return work, ver, notes
