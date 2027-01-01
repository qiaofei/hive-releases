"""One decision per commission. A decision cannot sign, open a PR, merge or send a message.

The adapters supply observed facts, never permissions copied from prompts. Later levels
can suggest another direction. The first pilot executes only confirmed local candidates.
"""
import hashlib
import json
import os
import re

TAKE, WAY = 2, 3
ENTRIES = ("chat", "desk", "cli", "watch")
BLOCKS = {
    "refused": "已拒绝、退回或接回，保留原决定。",
    "uncertain": "启动或回执不明，先对账，不重发。",
    "existing": "已有委托，查原进度，勿重复办理。",
    "readonly": "这次只读，查证后交回。",
    "missing": "缺少当前原件、版本、验收条件或授权，先核实。",
    "exhausted": "本次预算已用完，交回已有结果。",
}
ACTIONS = {
    "inspect": "只查证，等明确点名。",
    "plan": "L2 先给方案，等本人确认。认可做法不改变等级，不启动开发，不主动要求给整个项目升档。",
    "repair": "有复现和原行为依据，可做局部可逆修复。",
    "candidate": "按已确认需求自行选做法，独立检查后只交本机候选。",
    "triage": "归类，核对是否值得建议。",
    "suggest": "核实后给建议，尚未确认开发。",
    "record": "保留线索，不扩范围。",
    "research": "查证线索，暂不改变方向。",
}


def substantive(value):
    return isinstance(value, str) and value.strip().casefold() not in ("", "-", "待定", "待确认", "无", "tbd", "todo")


def options(context):
    """Pure. A grade never grants permission to send, enrol or change scope."""
    level = context.get("level")
    if type(level) is not int or not 1 <= level <= WAY or context.get("entry") not in ENTRIES:
        return dict(action="missing", reason=BLOCKS["missing"], run=False)
    for flag, why in BLOCKS.items():
        if context.get(flag):
            return dict(action=flag, reason=why, run=False)
    kind = context.get("kind")
    if kind == "bug":
        action = "inspect"
        if level >= TAKE and context.get("reproduced") and context.get("reversible"):
            action = "repair" if level == WAY else "plan"
    elif kind == "confirmed":
        action = "candidate" if level >= WAY else "plan" if level >= TAKE else "inspect"
    elif kind == "suggestion":
        action = "suggest" if level >= TAKE else "triage"
    elif kind == "outside":
        action = "research" if level >= TAKE else "record"
    else:
        return dict(action="missing", reason=BLOCKS["missing"], run=False)
    return dict(action=action, reason=ACTIONS[action],
                run=action == "candidate" and context.get("enrolled") is True)


def shift_policy(policy, level):
    """Keep existing shift limits, including item-specific grants and channel vetoes."""
    # A shift is never an implicit grant to send, start development or claim
    # another person's work. Old tickets retain their own item-level evidence.
    if type(level) is not int or not 1 <= level <= WAY:
        level = 1
    if level < WAY:
        return dict(tiers=1, no_bugs=True, no_replies=True, allowed=policy.get("allowed", {}), level=level)
    return {**policy, "level": level}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, allow_nan=False).encode()).hexdigest()


def principal(wf):
    """Local identity and repository binding, not proof of the person at the keyboard."""
    who = wf.git("var", "GIT_AUTHOR_IDENT", cwd=wf.ROOT, check=False).rsplit(" ", 2)[0]
    if not who or "<" not in who or not who.endswith(">"):
        raise ValueError("无法核对本机 Git 身份。")
    return digest([str(wf.MAIN), os.getuid(), who, wf.repo.origin()])


def operator(wf):
    if "WF_TASK" in os.environ or "WF_NIGHT" in os.environ or wf.ROOT.parent == wf.WT.resolve():
        raise ValueError("请回发起检出办理。成员不能代改授权或另派开发。")


def binding(wf):
    """Only a committed project profile may define runnable files and checks."""
    import work_records as records
    import tomllib
    operator(wf)
    path = records.regular(wf.ROOT / wf.CONF)
    raw = records.read(path)
    committed = wf.run(["git", "show", "HEAD:" + wf.CONF], wf.ROOT, check=False)
    if committed.returncode or committed.stdout != raw or not tomllib.loads(raw).get("autonomy"):
        raise ValueError("请先核实已提交的项目 [autonomy] 范围与验收脚本。")
    config = tomllib.loads(raw)["autonomy"]
    if not isinstance(config, dict):
        raise ValueError("项目 [autonomy] 格式不符。")
    local, check = config.get("local", {}), config.get("accept")
    if (not isinstance(local, dict) or not isinstance(check, str)
            or any(records.label(k) != k for k in local)):
        raise ValueError("请核实本地原单与验收程序。")
    # An already authorised project cannot silently acquire a new local brief or a
    # different acceptance program while keeping exactly the same file names.
    versions = []
    for relative in [check, *local.values()]:
        if not isinstance(relative, str) or not re.fullmatch(r"\w[\w.-]*(?:/\w[\w.-]*)*", relative):
            raise ValueError("项目原单和验收程序需要仓内常规路径。")
        versions.append(wf.git("rev-parse", "--verify", "HEAD:" + relative, cwd=wf.ROOT))
    return digest([principal(wf), str(wf.ROOT), raw, versions])


def enrolled(wf, setting):
    grant = setting.get("project")
    if not grant or setting.get("broken") or not re.fullmatch("[0-9a-f]{32}", grant.get("revision", "")):
        raise ValueError("项目未明确启用自主交付，旧值守等级不扩大授权。")
    if binding(wf) != grant["binding"]:
        raise ValueError("发起检出、项目配置或本人身份已变，原项目授权失效。")
    return grant["revision"]
