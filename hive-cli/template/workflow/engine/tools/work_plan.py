"""Work contracts shared by the panel, the dispatcher and Agent handovers."""
from datetime import datetime, timezone
from pathlib import PurePosixPath
import re
from urllib.parse import urlparse

from work_roles import EXCLUDED, LABELS, TOOLS
from work_store import token

PHASES = {"waiting": "等条件", "ready": "待接手", "reserved": "核对启动", "running": "在办",
          "uncertain": "待核实", "returned": "已交回", "void": "已撤下"}
LIVE = ("reserved", "running", "uncertain")
MAX_STEPS = 16
MAX_CALLS = 12


def require(value, message):
    if not value:
        raise ValueError(message)
    return value


def string(value, length=600, *, optional=False, label="内容"):
    require(isinstance(value, str), f"{label}需要文字")
    text = value.strip().replace("\r\n", "\n")
    require((text or optional) and len(text) <= length and all(c.isprintable() or c in "\n\t" for c in text),
            f"请核对{label}，最多 {length} 字，勿含控制字符")
    return text


def strings(items, limit=8, length=400):
    require(isinstance(items, list) and len(items) <= limit, f"最多填写 {limit} 项")
    return [string(value, length) for value in items]


def code(value):
    require(isinstance(value, str) and re.fullmatch(r"[a-z][a-z0-9-]{0,39}", value), "无效的步骤或岗位代号")
    return value


def role(card, roles):
    name = code(card)
    require(name in roles and name not in EXCLUDED, f"「{LABELS.get(name, name)}」当前不能直接接单，请核对岗位。")
    return name


def path(value):
    ref = string(value, 320, label="项目文件")
    parts = ref.split("/")
    require(not PurePosixPath(ref).is_absolute() and not any(not part or part.startswith(".") for part in parts)
            and not any(c in ref for c in "\n\t\\:") and "config.local.toml" not in parts,
            "请用当前项目内的普通相对路径，不能指向隐藏文件或个人配置。")
    return ref


def artifact(value):
    require(isinstance(value, dict), "交付物需填写名称和位置")
    ref = string(value.get("ref"), 700, label="交付物位置")
    kind = value.get("type", "link" if ref.startswith("https://") else "file")
    require(kind in ("link", "file", "image", "document", "commit", "report", "text"), "请核对交付物类型")
    require(not any(c in ref for c in "\n\t"), "交付物位置不能换行")
    if "://" in ref or kind == "link":
        link = urlparse(ref)
        require(link.scheme == "https" and link.hostname and not link.username and not link.password, "请提供可共享的 HTTPS 链接")
    return dict(type=kind, title=string(value.get("title", ref[:96]), 120), ref=ref,
                version=string(value.get("version", ""), 128, optional=True),
                scope=string(value.get("scope", ""), 96, optional=True))


def delivery(data):
    artifacts = data.get("artifacts", [])
    require(isinstance(artifacts, list) and len(artifacts) <= 8, "每步最多交回 8 份交付物")
    verification = data.get("verification", "")
    if isinstance(verification, str):
        verification = {"summary": verification}
    require(isinstance(verification, dict), "请核对验证结果")
    proof = {k: string(verification.get(k, ""), size, optional=True)
             for k, size in (("summary", 800), ("evidence", 500), ("version", 128))}
    return dict(summary=string(data.get("summary"), 1600, label="交件摘要"), artifacts=list(map(artifact, artifacts)),
                verification=proof, gaps=strings(data.get("gaps", [])))


def step(key, kind, target, goal, requires, **more):
    return dict(id=code(key), kind=kind, target=target, goal=goal, requires=requires, request=token(),
                phase="waiting", attempt=1, **more)


def decision(work, value, before, *, answer="", actor=""):
    item = {"question": value} if isinstance(value, str) else value
    require(isinstance(item, dict), "请核对问题")
    others = [s for s in work["steps"] if s["kind"] == "decision"]
    question = string(item.get("question"), label="待决问题")
    require(len(others) < 24 and not any(s["goal"] == question and s["phase"] != "void" for s in others),
            "这个问题已登记或已达到单件问题上限，请核对先前的答复。")
    # Revising a proposal keeps answered questions even when an earlier one was removed.
    work["questionSeq"] = 1 + max([work.get("questionSeq", 0)] + [int(s["id"][2:]) for s in others])
    result = step("q-" + str(work["questionSeq"]), "decision", actor or "human", question, [],
                  options=strings(item.get("options", []), 5, 180),
                  suggestion=string(item.get("suggestion", ""), 400, optional=True), before=before)
    if answer:
        result.update(phase="returned", output=dict(answer=string(answer, 800, label="答复"), by=actor))
    else:
        for key in before:
            target = find(work, key)
            require(target["kind"] != "decision" and target["phase"] in ("waiting", "ready"), "问题只能关联尚未开始的步骤")
            target["requires"].append(result["id"])
    work["steps"].append(result)
    return result


def find(work, name):
    return require(next((s for s in work["steps"] if s["id"] == name), None), "未找到对应步骤，请刷新。")


def next_steps(work, items, roles, *, after="", questions=None):
    """Dependencies must point backwards. Explicit [] starts an independent branch."""
    require(isinstance(items, list) and 1 <= len(items) <= MAX_STEPS, f"请编排 1 至 {MAX_STEPS} 步")
    keys = [s["id"] for s in work["steps"] if s["kind"] != "decision"]
    require(len(keys) + len(items) <= MAX_STEPS + 1, "步骤太多，请先拆小这份委托。")
    created = []
    for i, item in enumerate(items):
        require(isinstance(item, dict), "步骤必须是对象")
        kind = item.get("kind", "agent")
        require(kind in ("agent", "tool", "record"), "请选岗位、内置工具或已有执行记录。需要拍板请用问题。")
        key = code(item.get("id", ("p-" if after else "s-") + str(i+1)))
        require(key not in keys and not key.startswith("q-") and key != "proposal", "步骤编号重复或占用了保留编号")
        needs = strings(item.get("requires", keys[-1:]), MAX_STEPS, 40)
        require(len(needs) == len(set(needs)) and all(k in keys for k in needs), "前置步骤必须已列在前面，且不能重复")
        if after and after not in needs and not needs:
            needs.append(after)
        target = item.get("target", work["responsible"])
        extra = dict(doneWhen=string(item.get("doneWhen", work["doneWhen"]), 600, optional=True),
                     inputs=strings(item.get("inputs", [])))
        if kind == "agent":
            role(target, roles)
            if item.get("checkOnly") is True:
                extra["checkOnly"] = True
            elif item.get("testOnly") is True:
                extra["testOnly"] = True
            extra["inherit"] = [key for key in ("target", "goal", "doneWhen") if key not in item]
        elif kind == "record":
            extra["record"] = string(item.get("record"), 220, label="执行记录编号")
            extra["cycle"] = string(item.get("cycle", ""), 192, optional=True, label="执行轮次")
            target = extra["record"].partition(":")[0]
            require(target in ("job", "dev", "team", "test", "goal", "night", "qa", "pr", "upgrade"),
                    "只可关联已有专业执行记录")
        else:
            require(target in TOOLS, "不支持这个工具")
            if target == "file":
                extra["path"] = path(item.get("path"))
            elif target == "timer":
                value = datetime.fromisoformat(string(item.get("at"), 48))
                require(value.tzinfo, "时间要带时区")
                extra["at"] = value.astimezone(timezone.utc).isoformat(timespec="seconds")
            elif target == "document":
                require(needs, "整理文档需要前面的交件")
                extra["resource"] = work["id"] + "/" + key
        default = TOOLS.get(target) if kind == "tool" else "" if kind == "record" else work["goal"]
        goal = string(item.get("goal", default), 1600, optional=kind == "record", label="步骤目标")
        work["steps"].append(step(key, kind, target, goal, needs, **extra))
        keys.append(key)
        created.append(key)
    # The last step signs off the whole delivery. It must see all branches.
    last = find(work, created[-1])
    for k in created[:-1]:
        if k not in last["requires"] and not any(k in find(work, t)["requires"] for t in created[1:]):
            last["requires"].append(k)
    work["final"] = last["id"]
    questions = [] if questions is None else questions
    require(isinstance(questions, list) and len(questions) <= 8, "一次最多提出 8 个问题")
    for q in questions:
        before = q.get("before", created[:1]) if isinstance(q, dict) else created[:1]
        require(isinstance(before, list) and before and all(k in created for k in before), "请指明哪一步需要答复")
        decision(work, q, list(dict.fromkeys(before)))
