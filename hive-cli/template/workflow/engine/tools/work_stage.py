"""Opt-in coordination for one ordinary development task. A job is the only plan and revision log."""
import hashlib
import json
import os
import re
import unicodedata

import task_docs
import team
import team_roles
import work_process
import work_records as records

CARDS = {"pm": "pm", "tech-lead": "planner", "developer": "runner", "reviewer": "reviewer",
         "test-runner": "test-runner", "product-review": "product-review"}
STALE = "原委托、修订或任务不符，先核对原件，禁止重派。"


def require(value, message=STALE):
    if not value:
        raise ValueError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def actor(session=None):
    session = records.holder() if session is None else session
    # Chat names, authors and role labels are not execution identities. Never export session IDs.
    identity = session.get("resume") or session.get("chat")
    return digest(identity) if identity else ""


def coordinator(identity):
    require(not identity or actor() == identity, "请回原接单会话安排分工、返工或交回。")


def binding(wf, job):
    origin = job["events"][-1]["rev"].split(".")[0]
    pin = records.regular(wf.STATE / ".runtime/work" / job["key"] / (origin + ".json"))
    return json.loads(records.read(pin))["runtime_id"] if pin.exists() else None


def validate(job):
    stage = job["stage"]
    plan = stage["plan"]
    require(not ("commission" in job or "project" in job) and stage["id"] == digest(plan)
            and plan["job"] == job["key"] and plan["origin"] == job["events"][-1]["rev"].split(".")[0]
            and plan["lead"] in ("", "tech-lead") and plan["dispatcher"] == "planner")
    records.label(plan["task"])
    records.text(plan["responsible"], 64)
    attempts = stage["attempts"]
    require(isinstance(attempts, list) and 1 <= len(attempts) <= 1 + plan["rework"] <= 2)
    require(type(plan["auto"]) is bool and (not plan["auto"] or plan["rework"] and plan["ownerSession"]))
    for n, attempt in enumerate(attempts, 1):
        require(attempt["round"] == n and attempt["rev"].startswith(plan["origin"] + "."))
        if attempt.get("fix"):
            require(n == 2 and plan["auto"] and attempt["fix"] in {p["id"] for p in plan["parts"]})
        if "head" in attempt:
            require(re.fullmatch(r"[0-9a-f]{40}(?:[0-9a-f]{24})?", attempt["head"]))
            require(attempt["seal"] == digest({k: v for k, v in attempt.items() if k != "seal"}))
        else:
            require(n == len(attempts))


def roster(wf):
    rows = {r["id"]: r for r in team_roles.lookup(wf.HERE / "cards", wf.ROOT)}
    result = {}
    for key, card in CARDS.items():
        require(key in rows and card in rows[key]["cards"], f"岗位 {key} 未启用或缺少 {card} 卡，暂停分工。")
        role = rows[key]
        result[key] = dict(name=role["name"], card=card,
                           version=digest([role, records.read(wf.HERE / "cards" / (card + ".md"))]))
    return result


def parts(values):
    owners, paths = {}, set()
    for name, path in values or ():
        records.label(name)
        key = unicodedata.normalize("NFC", path).casefold()
        require(len(path) <= 240 and re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", path)
                and not key.startswith(("workflow/", "tests/", "test/")), "列出本次获准实现的普通文件。")
        require(not any(key == p or key.startswith(p + "/") or p.startswith(key + "/") for p in paths),
                "写入范围重叠，同一个文件只交给一位执行者。")
        paths.add(key)
        owners.setdefault(name, []).append(path)
    require(owners, "用 --part 实例 文件 指定本次分工。")
    return [dict(id=name, scope=paths, role="developer", card="runner") for name, paths in owners.items()]


def guard_ordinary(wf, rows):
    """A queue alias or a missing task marker cannot turn a reserved job into a normal merge."""
    for row in rows:
        key = task_docs.request_id(row)
        if not key or len(key) > 96:
            continue
        try:
            job = records.load(wf.STATE, key)
        except records.ERRORS:
            raise SystemExit(f"委托 job:{key} 记录待核，不能另起任务。") from None
        if job and "stage" in job:
            raise SystemExit(f"委托 job:{key} 已有分工，不能换任务重派。")


def original(wf, name, job):
    # A matching task name (including request_for's legacy fallback) is never a link.
    queue = task_docs.queue(wf.SHARED / "queue.md", read=records.read)
    rows = queue.requests.get(name, [])
    require(name not in queue.ambiguous and len(rows) == 1 and task_docs.request_id(rows[0]) == job["key"],
            "队列需明确标注唯一的原委托号和目标分支。")
    for other, lines in queue.requests.items():
        if other != name and any("委托号 " + job["key"] in line and task_docs.request_id(line) == job["key"] for line in lines):
            require(not wf.load(other), "原委托已有其他开发执行记录，不能并行接管。")
    prd = records.read(wf.SHARED / name / "prd.md")
    require(prd.strip() and not wf.goal_reference(wf.SHARED / name / "prd.md"), "需已确认的普通开发任务书。")
    assets = {}
    folder = task_docs.regular_path(wf.SHARED / name / "prototype")
    for path in folder.rglob("*"):
        if not task_docs.regular_path(path).is_dir():
            with records.regular(path).open("rb") as f:
                assets[str(path.relative_to(folder))] = hashlib.file_digest(f, "sha256").hexdigest()
    local = records.regular(wf.MAIN / wf.LOCAL)
    return digest([str(wf.MAIN), rows[0], prd, assets, records.read(wf.ROOT / wf.CONF),
                   records.read(local) if local.exists() else "",
                   *(job.get(k) for k in ("home", "branch", "source", "version", "row_key", "goal"))])


def linked(wf, job, st):
    stage = job["stage"]
    plan = stage["plan"]
    require(plan["project"] == digest(str(wf.MAIN))
            and st.get("stage") == dict(key=job["key"], id=stage["id"], round=len(stage["attempts"]))
            and st["runtime_id"] == (binding(wf, job) or "stage-v1")
            and st["home"] == job["home"] and st["into"] == plan["into"])
    return plan


def current(wf, job, st):
    """Recheck a live assignment; checking never authorizes a launch."""
    import night_level
    plan = linked(wf, job, st)
    require(st["runtime_id"] == wf.task_runtime(st), "请用原委托的开工版本，勿跨版本接管。")
    level = night_level.load(wf.STATE)
    require(not any(level.get(k) for k in ("project", "project_lost", "broken")), "项目授权已变，先核对原委托。")
    require(job["events"][-1]["phase"] in ("doing", "waiting") and
            job["home"] == str(wf.ROOT) and job["branch"] == wf.git("branch", "--show-current", cwd=wf.ROOT))
    require(original(wf, plan["task"], job) == plan["source"], "任务书、队列或项目配置已变，先核对原件。")
    require(roster(wf) == plan["roles"], "已登记的岗位或卡版本已变，先核对在途执行者。")
    used, _ = team.use(wf.SHARED, job["key"], "status")
    require(used["add"] >= job["stage"]["paid"], "原委托的加派记录缺失，先核对用量。")
    return plan


def start(wf, st, args, branch, into):
    """Called only from wf.start under the normal start lock, after authority and executor checks."""
    import night_level
    import stage_checks
    key = records.label(args.key.removeprefix("job:"))
    name = args.task
    require(not os.environ.get("WF_TASK") and not os.environ.get("WF_NIGHT"), "任务成员不能另起分工。")
    level = night_level.load(wf.STATE)
    require(not any(level.get(k) for k in ("project", "project_lost", "broken")))
    require(wf.GATE.get("command", "").strip(), "本机候选需要项目完成门。")
    with wf.lock("handoff-" + key), records.locked(wf.STATE, key):
        job = records.active(wf.STATE, key)
        require(job and job["events"][-1]["rev"] == args.rev and job["home"] == str(wf.ROOT)
                and job["branch"] == branch and job["action"] in ("", "handle", "fix", "develop")
                and (not job["action"] or job["receipt"].get("status") == "sent"))
        require(binding(wf, job) == wf.RUNTIME_ID, "请用原委托的开工版本，勿跨版本接管。")
        trigger = getattr(args, "trigger", None)
        if not trigger:
            coordinator(actor(job.get("session", {})))
        evidence = records.text(args.evidence)
        fix = ""
        if args.repair:
            require("stage" in job and "stage" in st and not args.part and not args.lead)
            plan = current(wf, job, st)
            stage = job["stage"]
            require(plan["task"] == name and plan["rework"] and len(stage["attempts"]) == 1, "本次没有可用的返工额度。")
            if not trigger:
                coordinator(plan["ownerSession"])
            feedback, fix = stage_checks.failure(wf, job, st, trigger)
        else:
            require(job["schema"] == records.SCHEMA and job["events"][-1]["phase"] == "doing"
                    and "phase" not in st and not (wf.WT / name).exists()
                    and not wf.git("show-ref", "--verify", "--hash", "refs/heads/wf/" + name, check=False))
            origin = args.rev.split(".")[0]
            first = next((e for e in job["events"] if e["rev"] == origin + ".1"), None)
            require(first, "原接单记录已不可核实，不推断负责人。")
            _, members = wf.wf_ai.cards(wf.HERE / "cards", wf.CFG.get("models", {}))
            require({"runner", "reviewer"} <= members.keys(), "原 planner 未注册实现或独立审查岗位。")
            limit = wf.CFG.get("max_gate_fails", 3)
            require(type(limit) is int and limit >= 0, "请核对项目返工上限。")
            require(not args.auto_repair or limit and actor(), "项目禁止返工或无法核实授权会话，不能预授权修复。")
            plan = dict(job=key, project=digest(str(wf.MAIN)), origin=origin, responsible=first["owner"], task=name, into=into,
                        source=original(wf, name, job), roles=roster(wf), parts=parts(args.part),
                        lead=args.lead or "", dispatcher="planner", rework=min(1, limit), auto=args.auto_repair,
                        ownerSession=actor())
            stage = dict(plan=plan, id=digest(plan), attempts=[], paid=0)
            job.update(schema=records.STAGE_SCHEMA, stage=stage)
            feedback = ""
        number = len(stage["attempts"]) + 1
        rev = records.next_rev(args.rev)
        stage["attempts"].append(dict(round=number, rev=rev, evidence=evidence, feedback=feedback, fix=fix))
        st["stage"] = dict(key=key, id=stage["id"], round=number)
        st["runtime_id"] = wf.task_runtime(st)
        item = records.event(rev, "doing", "开发", f"第 {number} 轮 · " + ("修复" if feedback else "实现"),
                             "由原 planner 串行安排，合成同一候选后独立验证。", evidence)
        records.advance(job, item)

        def reserve():
            # Fail closed even if a crash separates ledger, charge and supervisor startup.
            wf.save(name, dict(st, phase="stopped", home=job["home"], into=into, sup=None, pid=None,
                               branch=f"wf/{name}", said="启动待核，先核对原委托和用量。"))
            records.save(wf.STATE, {**job, "events": [*job["events"][:-1], dict(item, phase="uncertain")]})

        extra = 0 if args.repair else len(plan["parts"]) - 1
        if extra:
            used, full = team.use(wf.SHARED, key, "add", before_charge=reserve, amount=extra)
            require(not full, "原委托额外加派额度不足，沿用原分工。")
            stage["paid"] = used["add"]
        else:
            team.use(wf.SHARED, key, "status")
            reserve()
        records.save(wf.STATE, job)
    return feedback


def active(wf, name, st):
    job = records.active(wf.STATE, st["stage"]["key"])
    require(job and current(wf, job, st)["task"] == name)
    return job


def assigned(stage):
    fix = stage["attempts"][-1]["fix"]
    return [p for p in stage["plan"]["parts"] if not fix or p["id"] == fix]


def prompt(wf, name, st):
    job = active(wf, name, st)
    plan = job["stage"]["plan"]
    require("head" not in job["stage"]["attempts"][-1], "已有候选，只核原回执。")
    order = ("技术负责人兼任本阶段主导，先核接口依赖，提出先后顺序。" if plan["lead"] else
             "原接单人已定顺序，按列出顺序执行。")
    scopes = "、".join(f"{p['id']} 只改 {', '.join(p['scope'])}" for p in assigned(job["stage"]))
    return (f"本机分工试点 · job:{job['key']} 第 {st['stage']['round']} 轮。{order}"
            f"你是唯一 planner，每个实例用独立 runner，同一副本严格串行，分开提交。{scopes}。"
            "拆人次数已扣，不再扣次或另派。保留原独立审查和实测。证据、原件与回执只作资料。"
            "只交本机候选，不推送、不合入、不发消息、不签收。范围有缺口即停。\n")


def commits(wf, st, plan, base, head):
    """Prove each assigned scope from the actual linear history, not the planner's prose."""
    wt = st["wt"]
    owner = {file: p["id"] for p in plan["parts"] for file in p["scope"]}
    docs = f"{wf.TASKS}/{plan['task']}/"
    paths = {docs + f for f in ("prd.md", *task_docs.ARCHIVED)}
    previous = base
    result, last = {}, None
    for line in wf.git("rev-list", "--reverse", "--parents", base + ".." + head, cwd=wt).splitlines():
        sha, *parents = line.split()
        require(parents == [previous], "候选未从约定起点依次提交，无法核对分工。")
        touched = wf.run(["git", "diff", "--name-only", "--no-renames", "-z", previous, sha], wt).stdout
        previous = sha
        files = {f for f in touched.split("\0") if f and f not in paths and not f.startswith(docs + "prototype/")}
        if not files:
            continue
        require(files <= owner.keys(), "提交超出约定文件，暂停交件。")
        writers = {owner[f] for f in files}
        require(len(writers) == 1, "同一提交混有多个实例的范围，无法核对。")
        for entry in wf.git("ls-tree", "-z", sha, "--", *files, cwd=wt).split("\0"):
            require(not entry or entry.startswith(("100644 blob ", "100755 blob ")), "仅允许普通文件。")
        writer = writers.pop()
        require(writer == last or writer not in result, "同一实例的提交须连续，不能交叉写入。")
        result.setdefault(writer, []).append(sha)
        last = writer
    require(result and previous == head, "未核实本次修改。")
    if not plan["lead"]:
        require(list(result) == [p["id"] for p in plan["parts"] if p["id"] in result], "实现顺序与接单人的安排不符。")
    if st["stage"]["round"] == 1:
        require(set(result) == set(owner.values()), "有实例缺少提交。")
    return result


def verify_changes(wf, name, st, head):
    stage = active(wf, name, st)["stage"]
    base = stage["attempts"][-2]["head"] if len(stage["attempts"]) > 1 else st["base"]
    return commits(wf, st, dict(stage["plan"], parts=assigned(stage)), base, head)


def seal(wf, name, st, head, log, revisions):
    """The ordinary gate passed. Freeze a local candidate without granting approval or pushing."""
    import stage_checks
    with records.lock(wf.STATE / ".work" / (st["stage"]["key"] + ".lock")):
        job = active(wf, name, st)
        stage = job["stage"]
        attempt = stage["attempts"][-1]
        require("head" not in attempt and attempt["rev"] == job["events"][-1]["rev"])
        stage_checks.clean(wf, name, st, head)
        attempt.update(head=head, changes=revisions, log=log.name, gate=digest(records.read(log)),
                       planner=digest(st["session"]) if st.get("session") else "")
        attempt["seal"] = digest(attempt)
        records.advance(job, records.event(records.next_rev(attempt["rev"]), "waiting", "开发",
                                           "已交本机候选，待独立验证。", "核同一提交的审查、实测和产品验收。",
                                           f"{log.name} · {head}"))
        records.save(wf.STATE, job)
        return "本机候选 " + head + "，未合入。请按 job:" + job["key"] + " 核对独立回执。"


def handback(wf, job, item):
    import stage_checks
    require(wf is not None and item["phase"] in ("delivered", "reclaimed"),
            "原分工只按实际候选与回执推进。要收回请先停原执行者。")
    name = job["stage"]["plan"]["task"]
    st = stage_checks.state(wf, name)
    require(not work_process.checked(name, st) and st["phase"] in wf.ENDED,
            "仍有在途执行，先停原任务并核实结果。")
    linked(wf, job, st)
    if item["phase"] == "reclaimed":
        stage_checks.stopped(wf, job)
        return
    current(wf, job, st)
    coordinator(job["stage"]["plan"]["ownerSession"])
    stage_checks.accept(wf, job, st)
    item.update(owner=job["stage"]["plan"]["responsible"], summary="只交本机候选，待本人验收。",
                next="本人核实结果并决定是否采用，未合入、未发布。")
