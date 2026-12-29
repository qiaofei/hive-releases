"""Per-checkout, per-branch knowledge handoffs. Never execute a report or approve its contents."""
from contextlib import contextmanager
import datetime
import difflib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

EVENTS = {"setup": "接入", "self": "自检", "delivery": "交付", "retro": "复盘", "release": "收版", "manual": "主动提出"}
ACTIONS = {"add": "新增", "update": "修改", "merge": "合并", "trim": "精简", "archive": "归档", "delete": "删除"}
OUTCOMES = {"updated": "已更新", "unchanged": "无需修改", "withdrawn": "已撤回"}
MAX_BYTES = 1024 * 1024
MAX_RECORDS = 300
SENSITIVE = re.compile(r"授权|权限|敏感|争议|冲突|待定|尚未|假设|不确定|底线|越权|隐私|真实账号|密钥|密码|删除|移除|已确认|批准|上线|发布|"
                       r"决策|审批|业务规则|验收|生产|外发|禁止|不得|个人数据|令牌|凭据|账号|回滚|主分支|"
                       r"permit|consent|authorization|permission|conflict|secret|password|deploy|retire|delete|"
                       r"credential|token|private.key|approval|production|rollback|policy|must not", re.I)


class Error(ValueError):
    """Safe to show to the caller."""


def require(ok, message):
    if not ok:
        raise Error(message)


def key(text):
    return hashlib.sha256(text.encode()).hexdigest()


def now():
    return datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")


def line(value, limit=200):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit and value.isprintable()
            and "|" not in value and not re.search(r"(?i)(?:https?://|(?:password|token|secret|口令|密钥|密码)\s*[=:：])", value),
            "请用简短单行文字，不含竖线、网址、凭据或私人资料。证据可写提交号、决策号或项目内路径。")
    return value.strip()


def item_id(topic, operation, change):
    return key(json.dumps([topic, operation, " ".join(change.split())], ensure_ascii=False))[:20]


def make(topic, operation, change, evidence, event):
    require(operation in ACTIONS and event in EVENTS, "请核对建议的动作和来源。")
    topic, change, evidence = line(topic, 20), line(change), line(evidence, 160)
    return dict(id=item_id(topic, operation, change), topic=topic, operation=operation,
                change=change, evidence=evidence, event=event)


def marker(item):
    return "知识变更 | " + " | ".join(item[name] for name in ("topic", "operation", "change", "evidence"))


def markers(body, topics):
    """Read only intentional, plain lines in the result section of a finished report."""
    if not re.match(r"^status:\s*done\s*$", body.partition("\n")[0]):
        return
    clean = re.sub(r"<!--.*?-->|```.*?```|~~~.*?~~~", "", body, flags=re.S)
    match = re.search(r"(?ms)^## 做成了什么[ \t]*\r?\n(.*?)(?=^## |\Z)", clean)
    for raw in match[1].splitlines() if match else []:
        fields = [s.strip() for s in raw.strip().removeprefix("- ").split("|")]
        if len(fields) == 5 and fields[0] == "知识变更" and fields[1] in topics:
            try:
                yield make(*fields[1:], "delivery")
            except Error:
                continue


def standard(lib, topic):
    row = next((row for row in lib.standards if row["id"] == topic and row["status"] != "不适用"), None)
    require(row, "请选择当前项目适用的团队规范或产品原型。")
    return row


def fingerprint(lib, topic):
    row = next((i for i in lib.standards if i["id"] == topic), {})
    path = row.get("source", "")
    parts = [path, lib.fingerprints.get(path)]
    if topic == "prototype":
        parts.extend((i["source"], lib.fingerprints.get(i["source"])) for i in lib.prototypes)
    return key(json.dumps(parts, sort_keys=True))


def suggested(item, lib, source=""):
    if not source:
        standard(lib, item["topic"])
    return {**item, "events": [item["event"]], "sources": [source] if source else [],
            "proof": [item["evidence"]], "state": "open", "opened": now(),
            "before": fingerprint(lib, item["topic"])}


def combine(rows, new):
    """Do not re-open a closed finding for the same evidence, even after a retry."""
    old = rows.get(new["id"])
    if old:
        added = any(proof not in old["proof"] for proof in new["proof"])
        for k in ("proof", "sources", "events"):
            old[k] = list(dict.fromkeys(old[k] + new[k]))[-12:]
        if old["state"] == "open" or not added:
            return False
        old.update(state="open", opened=now(), before=new["before"])
        old.pop("closed", None)
        old.pop("reason", None)
        return True
    rows[new["id"]] = new
    return True


def requires_owner(item, doc):
    # A manually recorded conflict need not have any machine-detected issues.
    return (doc.get("status") == "有冲突"
            or item["operation"] not in ("update", "trim")
            or item["topic"] in ("product", "domain", "quality", "prototype")
            or bool(SENSITIVE.search(" ".join([item["change"], *item.get("proof", [item["evidence"]])]))))


def identity(lib):
    # Git supplies the actual worktree administration directory. Never use a
    # project file to authorize a write. Re-check the active branch on save.
    if not lib.git_lock or lib.branch in ("", "HEAD") or lib.task_copy:
        return None
    folder = Path(lib.git_lock).parent
    if not folder.is_absolute() or folder.is_symlink() or not folder.is_dir():
        return None
    return folder / ("hive-knowledge-" + key(str(lib.root) + "\n" + lib.branch)[:32] + ".json")


def scope(lib):
    # Changing the selected originals or directory calls for a new opt-in.
    return key(json.dumps([lib.directory, lib.reference, lib.ui, [
        (row["id"], row["source"]) for row in lib.standards if row["id"] in {"design", "env", "architecture"}
    ]], ensure_ascii=False))


def authorized(lib, state):
    return state["routine"] and state.get("scope") == scope(lib)


def read_state(path):
    fresh = dict(version=1, routine=False, records={})
    if not path or not os.path.lexists(path):
        return fresh
    problem = "文档维护记录无法读取。原件未改，已暂停日常维护。"
    try:
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_size <= MAX_BYTES and info.st_nlink == 1, problem)
        with open(path, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as stream:
            data = json.loads(stream.read(MAX_BYTES + 1))
        require(data["version"] == 1 and type(data["routine"]) is bool and type(data["records"]) is dict, problem)
        for ident, row in data["records"].items():
            parsed = make(*(row[k] for k in ("topic", "operation", "change", "evidence", "event")))
            require(parsed["id"] == ident == row["id"] and row["state"] in ["open", *OUTCOMES]
                    and all(type(row[k]) is list and all(isinstance(x, str) for x in row[k])
                            for k in ("events", "sources", "proof"))
                    and all(e in EVENTS for e in row["events"])
                    and all(isinstance(row[k], str) for k in ("opened", "before")), problem)
        require(not data["routine"] or isinstance(data.get("scope"), str), problem)
        return data
    except (ValueError, KeyError, TypeError, OSError, OverflowError, RecursionError):
        raise Error(problem) from None


def stamp(state):
    return key(json.dumps(state, sort_keys=True, ensure_ascii=False))


@contextmanager
def locked(lib, kb, expected=None):
    path = identity(lib)
    require(path and not kb.restricted() and not lib.read_only, "请在已选分支的日常工作区维护，本次只读。")
    # Serialize our own writers before attempting Git's fail-fast index lock.
    # Other deliveries wait their turn. An actual Git operation still wins.
    fd = os.open(path.parent, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        with kb.checkout_guard(lib):
            require(kb.checkout(lib.root) == (lib.git_lock, lib.branch, False), kb.OUTDATED)
            state = read_state(path)
            before = stamp(state)
            require(expected is None or expected == before, "维护清单已经变化，请重新检查。")
            yield state
            if stamp(state) == before:
                return
            rows = state["records"]
            while len(rows) > MAX_RECORDS:
                done = [i for i in rows if rows[i]["state"] != "open"]
                require(done, "待处理建议过多，请先核对已有记录。")
                del rows[min(done, key=lambda i: rows[i].get("closed", ""))]
            raw = (json.dumps(state, ensure_ascii=False, sort_keys=True) + "\n").encode()
            require(len(raw) <= MAX_BYTES, "请先整理已有文档维护记录。")
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                temp = Path(out.name)
                out.write(raw)
            try:
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
    finally:
        os.close(fd)


def view(lib, history=False):
    path = identity(lib)
    try:
        state = read_state(path)
    except (Error, OSError) as e:
        return dict(available=False, routine=False, pending=[], history=[], stamp="", warning=str(e))
    pending, closed = [], []
    eligible = path is not None and not lib.read_only
    for row in state["records"].values():
        doc = next((i for i in lib.standards if i["id"] == row["topic"]), {})
        item = dict(row, title=doc.get("title", row["topic"]), action=ACTIONS[row["operation"]],
                    triggers=[EVENTS[e] for e in row["events"]], owner=doc.get("owner", "文档管理员"),
                    needsOwner=requires_owner(row, doc), changed=row["before"] != fingerprint(lib, row["topic"]))
        (pending if row["state"] == "open" else closed).append(item)
    pending.sort(key=lambda r: r["opened"])
    closed.sort(key=lambda r: r.get("closed", ""), reverse=True)
    return dict(available=eligible, routine=bool(eligible and authorized(lib, state)), stamp=stamp(state),
                pending=pending, history=closed[:30] if history else [], warning="")


def add(lib, kb, item):
    new = suggested(item, lib)
    with locked(lib, kb) as state:
        added = combine(state["records"], new)
    return dict(id=item["id"], added=added, report=marker(item))


def record_delivery(lib, kb, name, body):
    active = {r["id"] for r in lib.standards if r["status"] != "不适用"}
    rows = [suggested(item, lib, line(name, 100)) for item in markers(body, active)]
    if not rows:
        return 0
    require(len(rows) <= 20, "本次交付建议较多，请由文档管理员核对原报告。")
    with locked(lib, kb) as state:
        return sum(combine(state["records"], new) for new in rows)


def routine(lib, kb, allowed, expected):
    require(type(allowed) is bool and isinstance(expected, str) and expected, "请先检查当前分支的维护设置。")
    with locked(lib, kb, expected) as state:
        require(kb.Library(lib.root).stamp == lib.stamp, kb.OUTDATED)
        state["routine"] = allowed
        state["scope"] = scope(lib) if allowed else ""
        state["authorization"] = os.urandom(16).hex()
    return dict(routine=allowed)


def resolve(lib, kb, ident, result, reason, expected):
    require(result in OUTCOMES and re.fullmatch(r"[0-9a-f]{20}", ident or ""), "请核对维护项和处理结果。")
    why = line(reason)
    with locked(lib, kb, expected) as state:
        row = state["records"].get(ident)
        require(row and row["state"] == "open", "此建议已处理或不存在。")
        if result == "updated":
            require(row["before"] != fingerprint(lib, row["topic"]), "未发现原件变更，请先核对；原件已准确时选无需修改。")
        row.update(state=result, reason=why, closed=now())
    return dict(id=ident, result=OUTCOMES[result], reason=why)


# No pathname comes from a report. Routine writes require a local opt-in,
# a single known passage and an exact preview token. The change remains in Git
# for review. Domain decisions, deletion and remote updates have no write path.
def revise(lib, kb, args):
    ident = args.ident
    old, new = line(args.before, 360), line(args.after, 360)
    proof = line(args.basis, 160)
    require(old != new and not any(x in old + new for x in ("<!--", "-->", "```", "](http")), "请选择一个明确的正文改动。")
    current = read_state(identity(lib))
    row = current["records"].get(ident)
    require(row and row["state"] == "open", "请先核对待办编号。")
    doc = standard(lib, row["topic"])
    source = doc["source"]
    names = {"env": ("env", "environment"), "architecture": ("architecture",), "design": ("design",)}
    allowed_files = {f"{lib.directory}/{key}.md" for key in names.get(row["topic"], ())}
    if row["topic"] in names:
        allowed_files.add(f"workflow/{row['topic']}.md")
    require(not any(i["id"] != row["topic"] and i["source"] == source for i in lib.items.values()),
            "多项规范共用同一原件，请由相关负责人核对后处理。")
    require(source and doc["kind"] == "document" and source in allowed_files and not lib.read_only
            and not lib.partial and not doc["issues"] and not lib.task_copy, "原件需领域负责人核对，只交建议。")
    before = kb.text_file(lib.root, source)
    require(before.count(old) == 1, "请提供当前原件中只出现一次的原文。")
    prefix = before[:before.index(old)]
    fence = None
    for boundary in re.finditer(r"(?m)^ {0,3}(`{3,}|~{3,})[^\n]*", prefix):
        if fence is None:
            fence = boundary[1]
        elif boundary[1].startswith(fence) and boundary[0].strip() == boundary[1]:
            fence = None
    line_before = next(text for text in before.splitlines() if old in text)
    line_after = line_before.replace(old, new, 1)
    require(not fence and before.strip() != old and not any(text.lstrip().startswith(("#", "```", "~~~", "---", "<"))
                                              for text in (line_before, line_after)),
            "只支持普通正文的局部修改，整份替换、标题或代码块请另行核对。")
    after = before.replace(old, new, 1)
    require(not kb.incomplete(after) and not kb.broken_links(lib.root, source, after)
            and not kb.contradictions(after, lib.signals) and len(after.encode()) <= MAX_BYTES, "改动会留下内容缺口或失效引用。")
    require(fingerprint(lib, row["topic"]) == row["before"] and key(before) == lib.fingerprints.get(source),
            "建议产生后原件已经变化，请重新核对。")
    diff = "".join(difflib.unified_diff(before.splitlines(True), after.splitlines(True), source, source, n=1))
    reason = ""
    if not authorized(lib, current):
        reason = "本分支的当前规范范围没有启用日常维护。"
    elif requires_owner(row, doc) or SENSITIVE.search(line_before + line_after + proof):
        reason = "该建议、整行原文或修订涉及需负责人核对的内容。"
    elif proof not in row["proof"]:
        reason = "请核对并使用这条建议已登记的依据。"
    ready = not reason
    token = key(json.dumps([lib.stamp, ident, source, key(after), proof, stamp(current)]))
    result = dict(source=source, diff=diff, applied=False, preview=token if ready else "", basis=proof, reason=reason)
    if not args.apply:
        return result
    require(ready and token == args.apply, "请核对授权、变更范围、登记依据和预览码。未写入。")
    with locked(lib, kb, stamp(current)) as state:
        require(kb.Library(lib.root).stamp == lib.stamp, kb.OUTDATED)
        target = kb.safe_file(lib.root, source)
        require(target.stat().st_nlink == 1 and target.stat().st_mode & 0o222, "请核对原件权限和硬链接。")
        with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as out:
            tmp = Path(out.name)
            out.write(after.encode())
        try:
            tmp.chmod(stat.S_IMODE(target.stat().st_mode) & 0o777)
            require(kb.text_file(lib.root, source) == before, kb.OUTDATED)
            os.replace(tmp, target)
        finally:
            tmp.unlink(missing_ok=True)
        require(kb.text_file(lib.root, source) == after, "未能核实写入，请先读回原件。")
        state["records"][ident].update(state="updated", reason=proof, closed=now())
    return dict(result, applied=True, preview="")


def arguments(commands, topics):
    def action(name, help_text):
        parser = commands.add_parser(name, help=help_text)
        parser.add_argument("--json", action="store_true")
        return parser

    review = action("review", "按接入、自检、交付、复盘或收版只读核对，查看待办和处理记录")
    review.add_argument("--event", choices=EVENTS, default="manual")
    review.add_argument("--base")
    review.add_argument("--note", default="")
    propose = action("suggest", "登记一条有依据的文档变更建议，或只生成交付报告用的一行")
    propose.add_argument("topic", choices=topics)
    propose.add_argument("--operation", choices=ACTIONS, default="update")
    propose.add_argument("--change", required=True)
    propose.add_argument("--evidence", required=True)
    propose.add_argument("--event", choices=EVENTS, default="self")
    propose.add_argument("--report", action="store_true", help="只输出标记，不写维护清单")
    done = action("resolve", "文档管理员核对原件后记录处理依据，不代签")
    done.add_argument("ident")
    done.add_argument("--result", required=True, choices=OUTCOMES)
    done.add_argument("--reason", required=True)
    change = action("revise", "预览已核准的局部日常修订，带同一预览码才写本地原件")
    change.add_argument("ident")
    change.add_argument("--before", required=True)
    change.add_argument("--after", required=True)
    change.add_argument("--basis", required=True)
    change.add_argument("--apply", metavar="预览码")


QUESTIONS = {
    "setup": "核对适用规范、缺项、同主题原件、冲突与责任人。空模板不算完成。",
    "self": "这次有新的长期约定、过时说明或会误导下一位同事的遗漏吗？只恢复既有行为就不登记。",
    "delivery": "对照最终差异、产品决定、验收证据与版本。只有确有长期变化才在报告留下建议。",
    "retro": "区分缺失、过时、冲突、反复纠正和已写未读。核上轮效果；已写未读优先检查流程或岗位卡。",
    "release": "核本版留项、范围、废弃功能和原型版本。先归档、保留去向，涉及争议或删除交负责人。",
    "manual": "核对原件、依据和适用版本。项目事实与待验证的设想分开记录。",
}


def command(lib, kb, args, impact):
    if args.action == "suggest":
        item = make(args.topic, args.operation, args.change, args.evidence, args.event)
        standard(lib, item["topic"])
        if args.report:
            return dict(id=item["id"], report=marker(item), readOnly=True)
        return add(lib, kb, item)
    if args.action == "resolve":
        return resolve(lib, kb, args.ident, args.result, args.reason, view(lib)["stamp"])
    if args.action == "revise":
        return revise(lib, kb, args)
    result = view(lib, history=args.event in {"release", "retro", "manual"})
    hints = impact(lib.root, args.base, args.note) if args.base or args.note or args.event in {"delivery", "self"} else {}
    gaps = [row for row in lib.standards if row["status"] not in {"已确认", "不适用", "有原型"}
            or row["issues"]]
    return dict(result, event=args.event, question=QUESTIONS[args.event], attention=gaps, impact=hints.get("items", []),
                issues=[*lib.issues, *lib.ref_issues], directory=lib.directory, reference=lib.reference,
                branch=lib.branch, readOnly=lib.read_only, coordinator="documents")


def location(row):
    if row.get("candidates"):
        return f"有 {len(row['candidates'])} 份候选原件，请核对版本"
    if row["source"] == "prototype":
        return "wf knowledge show prototype"
    if not row["source"] and row.get("status") == "无法访问":
        return "请核对共享范围"
    return row["source"] or ("建议位置 " + row.get("target", ""))


def display(data, action):
    if action == "suggest":
        if data.get("readOnly"):
            print(data["report"])
        else:
            print("已交文档管理员" if data["added"] else "已有记录，已合并依据", data["id"])
    elif action == "resolve":
        print(data["id"], data["result"], data["reason"])
    elif action == "revise":
        print(data["diff"])
        print("已更新本地原件，未提交、未核实签字。" if data["applied"] else
              "预览码 " + data["preview"] if data["preview"] else "仅建议，未写入。" + data["reason"])
    else:
        print(EVENTS[data["event"]], "· 文档管理员 ·", "日常维护已启用" if data["routine"] else "仅建议")
        print(data["question"])
        for note in [*data["issues"], data["warning"]]:
            if note:
                print("·", note)
        for row in data["attention"]:
            print("-", row["title"], row["status"], "·", row["owner"], "·", location(row))
        for row in data["impact"]:
            print("复核线索", row["title"], "·", "、".join(row["files"] + row["signals"]))
        print("待处理", len(data["pending"]))
        for row in [*data["pending"], *data["history"]]:
            print(row["id"], row["title"], row["action"], row["change"], "·", "、".join(row["proof"]),
                  "·", row["owner"], OUTCOMES.get(row["state"], "需负责人核实" if row["needsOwner"] else "待核"),
                  row.get("reason", ""))
