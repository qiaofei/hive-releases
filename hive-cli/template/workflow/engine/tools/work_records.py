"""Local owner checkpoints. A record never grants permission to execute a task."""
from contextlib import contextmanager, nullcontext
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
import re
import secrets
import stat
import time

if __package__:  # The workbench imports the identity helpers here, never the project's tools.
    from . import task_docs
else:
    import task_docs

SCHEMA = 1
PROJECT_SCHEMA = 2  # Older plugins must not overwrite or re-dispatch a project record.
STAGE_SCHEMA = 3  # Only jobs with an explicit, revision-bound development plan.
MAX_HISTORY = 40
LOCATOR = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.:/-]{0,191}")
NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
PHASES = {"dispatch": "启动待核", "doing": "办理中", "waiting": "等条件", "decision": "等本人决定",
          "blocked": "受阻", "uncertain": "结果待核", "delivered": "已交回", "reclaimed": "本人已接回",
          "refused": "未启动"}
CLOSED = {"delivered", "reclaimed", "refused"}
ACTIONS = {"handle": ("助理", "跟进"), "develop": ("产品经理", "开发"), "fix": ("产品经理", "修复"),
           "explore": ("产品经理", "探索"), "test": ("测试负责人", "复测")}
ERRORS = (ValueError, KeyError, TypeError, AttributeError, OSError, RuntimeError, OverflowError, SystemExit)


def holder():
    """The chat this command runs in, and the id its own tool resumes it by. Agents export both to their shells."""
    found = {agent: os.environ.get(name, "") for agent, name in
             (("claude", "CLAUDE_CODE_SESSION_ID"), ("codex", "CODEX_THREAD_ID"))}
    found = {agent: value for agent, value in found.items() if LOCATOR.fullmatch(value)}
    chat = os.environ.get("ORCA_AGENT_SESSION_ID", "")
    session = {"chat": chat} if LOCATOR.fullmatch(chat) else {}
    if len(found) == 1:  # One tool started from another sees both ids. Never guess whose session it is.
        (session["agent"], session["resume"]), = found.items()
    return session


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def text(value, limit=360):
    if not isinstance(value, str) or not value.strip() or not value.isprintable() or len(value) > limit:
        raise ValueError(f"请填写一行可共享的文字，最多 {limit} 字。")
    return value.strip()


def label(key):
    if not isinstance(key, str) or not NAME.fullmatch(key) or len(key) > 96:
        raise ValueError("工作编号只用小写字母、数字和中间的短横线，最多 96 字。")
    return key


def identity(base, table, ref, rid):
    """Workspaces, sessions and mutable row digests must not split a booking."""
    if table in ("版本", "需求池"):
        parts = [base, "需求", ref]
    elif table == "local":
        parts = ["local", label(ref)]
    else:
        parts = [base, table, rid]
    if not all(isinstance(v, str) and v for v in parts):
        raise ValueError("无法核实工作来源")
    return "desk-" + hashlib.sha256(json.dumps(parts, ensure_ascii=False).encode()).hexdigest()[:20]


def row_identity(base, table, rid):
    """Requirements keep their number across tables and may also be renumbered in place."""
    return identity(base, "原行/" + table, "", rid) if table in ("版本", "需求池") else ""


def regular(path):
    path = task_docs.regular_path(path)
    try:
        mode = path.lstat().st_mode
    except FileNotFoundError:
        return path
    if not stat.S_ISREG(mode):
        raise ValueError("原件不是普通文件")
    return path


def read(path, limit=2_000_000):
    with regular(path).open("rb") as file:
        raw = file.read(limit + 1)
    if len(raw) > limit:
        raise ValueError("原件过大，需单独核对")
    return raw.decode("utf-8")


def file(state, key):
    return regular(state / ".work" / (label(key) + ".json"))


def validate(data, key):
    if (not isinstance(data, dict) or type(data.get("schema")) is not int
            or data["schema"] not in (SCHEMA, PROJECT_SCHEMA, STAGE_SCHEMA)
            or data.get("key") != key):
        raise ValueError("记录版本不支持或编号不符")
    text(data["goal"])
    text(data["home"], 4096)
    text(data["branch"], 1024)
    if data["action"] not in (*ACTIONS, "", "chat") or key.startswith("desk-") != bool(data["action"]):
        raise ValueError("工作来源不明")
    if "row_key" in data and (data["action"] not in ACTIONS or not re.fullmatch(r"desk-[0-9a-f]{20}", data["row_key"])):
        raise ValueError("工作原行标识异常")
    if data["schema"] == PROJECT_SCHEMA and "commission" not in data and "project" not in data:
        raise ValueError("项目交接单缺少原委托。")
    if "commission" in data or "project" in data:
        if data["action"] != "develop" or not data.get("row_key"):
            raise ValueError("项目委托缺少原行。")
    if "project" in data:
        if not re.fullmatch("[0-9a-f]{32}", data["project"]) or not re.fullmatch(r"NO\.\d+", data["number"]):
            raise ValueError("项目委托凭据异常。")
        text(data["record"])
    if "commission" in data:
        link = data["commission"]
        label(link["task"])
        if not re.fullmatch("[0-9a-f]{64}", link["hash"]) or not re.fullmatch("[0-9a-f]{40}(?:[0-9a-f]{24})?", link["base"]):
            raise ValueError("原委托、版本或范围未核实。")
    for field in ("source", "version"):
        if data[field] != "":
            text(data[field])
    if not isinstance(data["events"], list) or not 1 <= len(data["events"]) <= MAX_HISTORY:
        raise ValueError("事件缺失")
    if not isinstance(data["receipt"], dict) or data["receipt"].get("status") not in (None, "sent", "unknown", "refused"):
        raise ValueError("启动回执异常")
    if "launching" in data and datetime.fromisoformat(data["launching"]).tzinfo is None:
        raise ValueError("发起时间异常")
    if receipt := data["receipt"]:
        if not receipt.get("status") or datetime.fromisoformat(receipt["at"]).tzinfo is None:
            raise ValueError("启动回执异常")
        for locator in ("chat", "terminal", "operation"):
            if locator in receipt and not LOCATOR.fullmatch(receipt[locator]):
                raise ValueError("回执定位信息异常")
    session = data.get("session", {})
    if (not isinstance(session, dict) or session.get("agent") not in (None, "claude", "codex")
            or not all(isinstance(v, str) and LOCATOR.fullmatch(v) for v in session.values())):
        raise ValueError("会话定位信息异常")
    previous = None
    for event in data["events"]:
        if event["phase"] not in PHASES or not re.fullmatch(r"[a-f0-9]{12}\.[1-9]\d*", event["rev"]):
            raise ValueError("修订号异常")
        if datetime.fromisoformat(event["at"]).tzinfo is None:
            raise ValueError("时间缺少时区")
        if previous:
            if previous["phase"] in CLOSED:
                if not event["rev"].endswith(".1") or previous["rev"].split(".")[0] == event["rev"].split(".")[0]:
                    raise ValueError("轮次异常")
            elif event["rev"] != next_rev(previous["rev"]):
                raise ValueError("修订不连续")
        previous = event
        text(event["owner"], 64)
        text(event["summary"])
        text(event["next"])
        for field in ("evidence", "why"):
            if event.get(field):
                text(event[field])
    if (data["schema"] == STAGE_SCHEMA) != ("stage" in data):
        raise ValueError("阶段分工与记录版本不符。")
    if "stage" in data:
        import work_stage
        work_stage.validate(data)
    return data


def load(state, key):
    try:
        path = file(state, key)
        if not path.exists():
            return None
        return validate(json.loads(read(path)), key)
    except ERRORS as exc:
        raise ValueError(f"工作 {key} 的记录异常或版本不支持，先核实原件，禁止重派。") from exc


def save(state, data):
    key = data["key"]
    validate(data, key)
    path = file(state, key)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    task_docs.replace_bytes(path, json.dumps(data, ensure_ascii=False, indent=2).encode())


@contextmanager
def lock(path):
    # Same files and lock order as wf. Never wait indefinitely behind a Git operation.
    path = regular(path)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    end = time.monotonic() + 4
    with path.open("a") as handle:
        while True:
            try:
                fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if time.monotonic() >= end:
                    raise ValueError("任务正在变更，尚未记录本次操作。请稍后核对。")
                time.sleep(0.05)
        yield


def locked(state, key):
    if os.environ.get("WF_NIGHT") or os.environ.get("WF_TASK"):
        raise ValueError("任务内的成员只读，工作记录由原接单人维护。")
    return lock(file(state, key).with_suffix(".lock"))


def active(state, key):
    data = load(state, key)
    return data if data and data["events"][-1]["phase"] not in CLOSED else None


def compatibility_claim(wf, work, *, release=False):
    """A pre-15.33 shift only understands job files. Give it a non-executable
    pointer while the Work owns this source. Never take over an existing job."""
    key, ref = label(work["sourceKey"]), work["id"]
    with locked(wf.STATE, key):
        old = load(wf.STATE, key)
        if old and old.get("flowRef") == ref:
            if (len(old["events"]) != 1 or old["events"][0]["phase"] != "doing"
                    or old["receipt"] or old.get("session") or old.get("launching")):
                raise ValueError("旧版占用记录有变化，请先核对原委托，勿重派。")
            if release:
                if prior := old.get("previous"):
                    save(wf.STATE, validate(prior, key))
                else:
                    file(wf.STATE, key).unlink()
            return
        if release:
            return
        if old and (old["events"][-1]["phase"] not in CLOSED or
                    any(k in old for k in ("flowRef", "project", "commission", "stage"))):
            raise ValueError("旧引擎已有委托，请核实原执行者后再继续。")
        name = "Work " + ref
        pointer = dict(schema=SCHEMA, key=key, goal=name, action="handle", source=work["source"]["ref"],
                       version=work["source"]["version"], home=work["home"], branch="Work", receipt={},
                       events=[event(secrets.token_hex(6) + ".1", "doing", "工作台", name,
                                     "在新版工作台查看。请勿从旧版接回、交件或重复派工。")],
                       flowRef=ref, previous=old)
        if row := work.get("workRow"):
            pointer["row_key"] = row
        save(wf.STATE, pointer)


class Desk:
    """A short-lived lookup for a single scan or locked launch. Never reuse after a write."""
    def __init__(self, state):
        self.state = state
        self.rows = None
        self.work_claims = None
        self.unknown = ""

    def _occupied(self, key):
        data = load(self.state, key)
        # Handing back a candidate or reclaiming a commission is not permission
        # to replay the original under a new name. The event window is bounded.
        if data and ("commission" in data or "project" in data or "stage" in data or data["events"][-1]["phase"] not in CLOSED):
            return data
        return None

    def claim(self, key, row_key=""):
        # A professional booking remains the sole authority for its own execution.
        # Its Work continues holding the source after the booking hands back.
        direct = self._occupied(key)
        if direct and "flowRef" not in direct:
            return direct
        if self.work_claims is None:
            import work_store
            self.work_claims = work_store.claims(self.state)
        if current := self.work_claims.get(key) or self.work_claims.get(row_key):
            raise ValueError(f"已有 Work {current} 跟进这份原件，请先核对，勿重复交办。")
        if direct or not row_key:
            return direct
        if self.rows is None:
            self.rows = {}
            try:
                self._index()
            except ERRORS:
                self.unknown = "无法核对工作台原行，请先查原委托，禁止重派。"
        for other in self.rows.get(row_key, ()):
            if claim := self._occupied(other):
                return claim
        if self.unknown:
            raise ValueError(self.unknown)
        return None

    def _index(self):
        # Only match rows here. Re-open and validate the matching job before using it.
        folder = task_docs.regular_path(self.state / ".work")
        if not folder.exists():
            return
        for path in sorted(folder.iterdir()):
            if not re.fullmatch(r"desk-[0-9a-f]{20}\.json", path.name):
                continue
            try:
                data = json.loads(read(path))
                if "row_key" not in data and data["schema"] in (SCHEMA, STAGE_SCHEMA):
                    continue  # Older bookings only carry the requirement number.
                if not re.fullmatch(r"desk-[0-9a-f]{20}", data["row_key"]):
                    raise ValueError
                self.rows.setdefault(data["row_key"], []).append(path.stem)
            except ERRORS:
                self.unknown = f"工作 {path.stem} 的来源无法核对，请查原委托，禁止重派。"


def event(rev, phase, owner, summary, next_step, evidence="", why=""):
    return dict(at=now(), rev=rev, phase=phase, owner=text(owner, 64), summary=text(summary),
                next=text(next_step), evidence=text(evidence) if evidence else "", why=text(why) if why else "")


def begin(wf, key, goal, owner, next_step, *, action="", source="", version="", evidence="", row_key="",
          commission=None, project=None, number=None, record=None):
    """Caller holds the dispatch locks where necessary. Old rounds remain in the local history."""
    if key.startswith("desk-") != bool(action):
        raise ValueError("desk- 是工作台保留的工作编号。")
    with locked(wf.STATE, key):
        existing = load(wf.STATE, key)
        if existing and (not action or "commission" in existing or "project" in existing or "stage" in existing
                         or existing["events"][-1]["phase"] not in CLOSED):
            raise ValueError(f"已有工作 job:{key}，请查「进行中」或 wf work show job:{key}，不要重复派工。")
        rev = secrets.token_hex(6) + ".1"
        events = existing["events"] if existing else []
        phase = "dispatch" if action and not commission else "doing"
        events.append(event(rev, phase, owner, ("已登记交办 · " if action else "开始 · ") + text(goal, 320),
                            next_step, evidence))
        branch = wf.git("symbolic-ref", "--short", "-q", "HEAD", cwd=wf.ROOT, check=False)
        data = dict(schema=SCHEMA, key=key, goal=goal, action=action, source=source, version=version,
                    home=str(wf.ROOT), branch=branch or "分离检出", events=events[-MAX_HISTORY:], receipt={})
        if row_key:
            data["row_key"] = row_key
        if project or commission:
            data["schema"] = PROJECT_SCHEMA
        if project:
            data.update(project=project, number=number, record=record)
        if commission:
            data["commission"] = commission
        if getattr(wf, "RUNTIME_ID", None):
            # Keep the original work schema and revisions readable to other branches.
            # Publish a separate immutable binding before the booking becomes visible.
            binding = regular(wf.STATE / ".runtime/work" / key / (rev.split(".")[0] + ".json"))
            binding.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            task_docs.replace_bytes(binding, json.dumps(dict(runtime_id=wf.RUNTIME_ID)).encode())
        if (not action or commission) and (session := holder()):  # The workbench books for a chat that is not open yet.
            data["session"] = session
        save(wf.STATE, data)
        return dict(key=key, rev=rev)


def next_rev(rev):
    token, index = rev.split(".")
    return f"{token}.{int(index) + 1}"


def receipt_stamp(data):
    fields = [data["events"][-1]["rev"], data.get("launching"), data["receipt"], data.get("session", {}).get("terminal")]
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:24]


def launching(state, key, rev, *, project=None):
    # Single-use authorization for the plugin call. A missing receipt never releases the claim.
    with locked(state, key):
        data = active(state, key)
        if (not data or "launching" in data or data["receipt"] or data["events"][-1]["phase"] != "dispatch"
                or data["events"][-1]["rev"] != rev):
            raise ValueError("委托已变化，已停止启动。请核对交接单。")
        if data.get("action") == "develop" and data.get("project") != project:
            raise ValueError("项目授权发生变化，原委托未启动。请回原单核对。")
        data["launching"] = now()
        save(state, data)
    return {}


def advance(data, item):
    data["events"] = [*data["events"], item][-MAX_HISTORY:]


def note(state, key, rev, phase, summary, next_step, *, owner="", evidence="", why="", reconcile=False, seen=None,
         wf=None):
    if phase not in PHASES or phase in ("dispatch", "refused"):
        raise ValueError("不支持该进展状态")
    staged = "stage" in (load(state, key) or {})
    with lock(state / ("handoff-" + key + ".lock")) if staged else nullcontext(), locked(state, key):
        data = active(state, key)
        if not data or (last := data["events"][-1])["rev"] != rev:
            raise ValueError("工作已变化或本轮已结束，请重读交接单并核对原执行者。")
        if "flowRef" in data:
            raise ValueError("请从原 Work 办理，旧版指引不能单独操作。")
        if "project" in data and phase == "delivered":
            raise ValueError("交回项目候选需要原执行者核验。")
        if "commission" in data and phase not in ("decision", "blocked", "reclaimed", "uncertain"):
            raise ValueError("已接入项目交付，只能由原执行者核验证据后交回，不能手填通过或重派。")
        # A live recipient can attest to receiving its own dispatch. For all other unknown
        # outcomes a new piece of evidence must explicitly resolve the uncertainty.
        pending = last["phase"] == "dispatch" and data["receipt"].get("status") != "sent"
        if last["phase"] == "uncertain" or pending and phase != "doing":
            if not reconcile or not evidence:
                raise ValueError("结果不明，需先对账并带 --reconcile 和 --evidence 写明依据。")
        if (phase in CLOSED or pending or owner and owner != last["owner"]) and not evidence:
            raise ValueError("交接、交回或接回需提供 --evidence 原件位置或核对依据。")
        if phase == "reclaimed":
            if not reconcile or seen is not None and seen != receipt_stamp(data):
                raise ValueError("请重新核对交接单中的在途执行者和最新回执。")
            if data.get("launching") and not data["receipt"] and time.time() - datetime.fromisoformat(data["launching"]).timestamp() < 90:
                raise ValueError("刚发出启动请求，请等待回执，稍后核实是否已停。")
        item = event(next_rev(rev), phase, owner or last["owner"], summary, next_step, evidence, why)
        if "stage" in data:
            import work_stage
            work_stage.handback(wf, data, item)
        advance(data, item)
        if phase != "reclaimed" and (session := holder()):  # Whoever keeps the record is the one to go back to.
            data["session"] = session
        save(state, data)
        return dict(key=key, rev=item["rev"])


def resumed(state, key, rev, terminal):
    """The person opened the closed chat again in a terminal. Same work, same round, nothing is dispatched."""
    if not isinstance(terminal, str) or not LOCATOR.fullmatch(terminal):
        raise ValueError("终端编号异常")
    with locked(state, key):
        data = load(state, key)
        if not data or data["events"][-1]["rev"] != rev or not data.get("session", {}).get("resume"):
            raise ValueError("工作已变化，请刷新后核对。")
        data["session"] = {**{k: data["session"][k] for k in ("agent", "resume")}, "terminal": terminal}
        save(state, data)
    return {}


def receipt(state, key, rev, status, locator=None, *, checked=False):
    if status not in ("sent", "unknown", "refused"):
        raise ValueError("无法识别启动结果")
    with locked(state, key):
        data = active(state, key)
        if not data or "commission" in data or not data["action"]:
            raise ValueError("交办已结束或已接回，请查原会话。")
        last = data["events"][-1]
        if rev != last["rev"].split(".")[0] + ".1" or data["receipt"]:
            raise ValueError("启动回执已变化，请查原会话。")
        if status == "refused" and checked != bool(data.get("launching")):
            raise ValueError("已有启动请求，不能按未发出处理。请核对原会话。")
        info = {k: v for k, v in (locator or {}).items() if k in ("chat", "terminal", "operation")
                and isinstance(v, str) and LOCATOR.fullmatch(v)}
        data["receipt"] = dict(status=status, at=now(), **info)
        if status == "refused" and last["phase"] == "dispatch":
            data["events"].append(event(next_rev(rev), "refused", last["owner"], "已核实未启动", "重新核对原单再交办"))
            data["events"] = data["events"][-MAX_HISTORY:]
        save(state, data)
        return dict(key=key, rev=data["events"][-1]["rev"])
