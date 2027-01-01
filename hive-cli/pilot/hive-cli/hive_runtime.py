"""Hive local resolver v1. Only run from an approved bundle or the user-owned store.

The project can request a format and a version, never a Python path. Keep this
module self-contained: terminal entry points also use it when Orca is closed.
"""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
if sys.version_info < (3, 11):
    sys.exit("Hive 需要 Python 3.11 或更新版本，请先核对 python3 --version。")
import tomllib

BASE = Path.home().resolve() / ".local/share/hive/runtime"
SOURCE = Path(__file__).resolve().parents[2]
MANIFEST = "runtime-manifest.json"
ENGINE = "template/workflow/engine"
BRIDGE = "pilot/hive-cli"
RESOLVER = "resolver/v1/hive_runtime.py"
POLICY = "workflow/hive-runtime.toml"
CHANNELS = ("stable", "trial", "local")
ID = re.compile(r"[a-f0-9]{64}")
SEMVER = re.compile(r"(?:0|[1-9][0-9]{0,8})(?:\.(?:0|[1-9][0-9]{0,8})){2}")
SAFE_ACTIONS = (["night", "end"], ["night", "revoke"], ["night", "status"],
                ["night", "takeover"], ["team", "withdraw"], ["team", "status"],
                ["goal", "status"], ["goal", "show"], ["goal", "pause"], ["goal", "close"],
                ["work", "list"], ["work", "show"], ["work", "reclaim"])
REQUIRED = {"work", "knowledge", "doctor", "night", "qa", "roles"}
SCHEMA = 1
MISSING = "本机还没有可用的 Hive 运行包。请打开新版 Hive 工作台完成准备，或从已验证的发行包运行 python3 -IB pilot/hive-cli/hive_runtime.py prepare。"
DAMAGED = "运行包不完整或校验失败。请从同版可信安装包重新准备。"
INVALID = "运行包不兼容或缺少格式说明，请核对 Hive 版本。"


class Problem(Exception):
    pass


def require(ok, message=INVALID):
    if not ok:
        raise Problem(message)


def digest(data):
    return hashlib.sha256(data).hexdigest()


def canonical(data):
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":")) + "\n").encode()


def version(v):
    require(isinstance(v, str) and SEMVER.fullmatch(v))
    return tuple(map(int, v.split(".")))


def identifier(key):
    require(isinstance(key, str) and ID.fullmatch(key), "运行包编号不完整，请先核对本机状态。")
    return key


def regular(path):
    return path.resolve() == path and path.is_file() and not path.is_symlink()


def read(path, default=None):
    if default is not None and not path.exists() and not path.is_symlink():
        return default
    require(regular(path), "缺少可信的本机记录或路径经过软链接，请检查 Hive 安装和原任务。")
    try:
        data = json.loads(path.read_bytes())
        require(isinstance(data, dict))
        return data
    except (OSError, ValueError) as error:
        raise Problem("本机记录无法读取，请先核对原件并恢复备份。") from error


def atomic(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.parent.resolve() == path.parent and not path.is_symlink(), "本机目录不能经过软链接。")
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def channel_root(channel=None):
    if channel is None:
        channel = read(BASE / "active.json", {}).get("channel", "stable")
    require(channel in CHANNELS, "不支持的 Hive 渠道。")
    root = BASE / channel
    require(root.resolve() == root, "Hive 的运行目录不能经过软链接。")
    return root


@contextlib.contextmanager
def lock(root):
    root.mkdir(mode=0o700, exist_ok=True, parents=True)
    require(root.resolve() == root and root.stat().st_uid == os.getuid() and not root.stat().st_mode & 0o022,
            "本机 Hive 目录应归本人所有，且不能允许其他用户写入。")
    with os.fdopen(os.open(root / ".lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600), "r+") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX)
        yield


def registry(root):
    data = read(root / "registry.json", dict(schema=1, releases={}, projects={}))
    require(data.get("schema") == 1 and isinstance(data.get("releases"), dict) and
            isinstance(data.get("projects"), dict))
    for key, row in data["releases"].items():
        identifier(key)
        require(isinstance(row, dict))
        version(row.get("engine"))
        version(row.get("plugin"))
    if data["releases"]:
        require(data.get("latest") in data["releases"], "本机发布记录不完整，请恢复登记文件。")
    for repo, paused in data["projects"].items():
        identifier(repo)
        require(isinstance(paused, list) and all(k in data["releases"] for k in paused))
    return data


def manifest(folder, expected=None):
    data = read(folder / MANIFEST)
    key = digest(canonical(data))
    require(not expected or expected == key, DAMAGED)
    version(data.get("engine"))
    require(data.get("schema") == 1 and isinstance(data.get("files"), list))
    for name in ("entry", "bridge", "formats", "stateRead", "stateWrite"):
        numbers = data.get(name)
        require(isinstance(numbers, list) and numbers and all(type(i) is int and i > 0 for i in numbers))
    require(isinstance(data.get("features"), list) and REQUIRED.issubset(data["features"]))
    require(data.get("python") == "3.11" and isinstance(data.get("migrations"), list))
    for item in data["migrations"]:
        require(isinstance(item, dict) and set(item) == {"beforeFormat", "reason"} and
                type(item["beforeFormat"]) is int and isinstance(item["reason"], str) and item["reason"])
    return key, data


def inventory(folder):
    entries = set()
    for p in folder.rglob("*"):
        require(not p.is_symlink(), DAMAGED)
        if not p.is_dir():
            require(p.is_file(), DAMAGED)
            entries.add(p.relative_to(folder).as_posix())
    return entries


def verify(folder, key=None, *, copy_from=None):
    """During installation copy only listed files, including derived product-review resources."""
    src = copy_from or folder
    key, data = manifest(src, key)
    entries = {MANIFEST}
    for item in data["files"]:
        require(isinstance(item, dict) and set(item) == {"path", "sha256", "executable", "type"} and
                item["type"] == "file" and type(item["executable"]) is bool)
        name = item["path"]
        require(isinstance(name, str) and name not in entries and name and not name.startswith("/") and
                "\\" not in name and ".." not in Path(name).parts and str(Path(name)) == name, DAMAGED)
        entries.add(name)
        path = folder / name
        if copy_from:
            origin = src / name.replace(ENGINE + "/product-review/", "template/skills/product-review/", 1)
            require(regular(origin), DAMAGED)
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with path.open("xb") as out, origin.open("rb") as inp:
                shutil.copyfileobj(inp, out)
            path.chmod(0o500 if item["executable"] else 0o400)
        require(regular(path) and digest(path.read_bytes()) == item["sha256"] and
                stat.S_IMODE(path.stat().st_mode) == (0o500 if item["executable"] else 0o400), DAMAGED)
    if copy_from:
        atomic(folder / MANIFEST, canonical(data))
        (folder / MANIFEST).chmod(0o400)
    require(stat.S_IMODE((folder / MANIFEST).stat().st_mode) == 0o400 and inventory(folder) == entries
            and (folder / "VERSION").read_text().strip() == data["engine"], DAMAGED)
    return key, data


def compatible(info, policy):
    # v1 shares state across every checkout. Both readers AND writers must support v1.
    return (policy["entry_api"] in info["entry"] and 1 in info["bridge"] and
            policy["project_format"] in info["formats"] and SCHEMA in info["stateRead"] and
            info["stateWrite"] == [SCHEMA] and
            not any(policy["project_format"] < m["beforeFormat"] for m in info["migrations"]))


def smoke(folder):
    """Check operation contracts, never projects, accounts, models or services."""
    wf = folder / ENGINE / "wf"
    with tempfile.TemporaryDirectory() as d:
        repo = Path(d).resolve()
        (repo / "docs").mkdir()
        (repo / "docs/probe.md").write_text("Hive probe\n")
        (repo / "workflow").mkdir()
        (repo / "workflow/config.toml").write_text("")
        clean = {k: v for k, v in os.environ.items() if not k.startswith(("GIT_", "WF_", "HIVE_"))}
        clean.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, HOME=str(repo))

        def run(*cmd, payload=None):
            out = subprocess.run(cmd, cwd=repo, env=clean, text=True, capture_output=True, timeout=15, input=payload)
            require(not out.returncode, "运行包离线自检未通过，保留原版。")
            return out.stdout

        run("git", "init", "--template=", "-qb", "main")
        py = [sys.executable, "-IB"]
        work = json.loads(run(*py, wf, "work", "list", "--json"))
        require(work["schema"] == 1 and isinstance(work["rows"], list))
        require("docs/probe.md" in run(*py, wf, "knowledge", "context", "--references"))
        require(isinstance(json.loads(run(*py, wf, "doctor", "--json"))["checks"], list))
        require(json.loads(run(*py, folder / BRIDGE / "bridge.py", payload='{"op":"work"}'))["ok"] is True)


def prepare(channel="stable", *, activate=False, source=SOURCE):
    root = channel_root(channel)
    key, info = manifest(source)
    plugin = read(source / "orca-plugin.json")["version"]
    require(plugin == read(source / BRIDGE / "orca-plugin.json")["version"])
    version(plugin)
    with lock(root):
        repo = registry(root)
        releases = repo["releases"]
        for k, r in releases.items():
            require(k == key or info["engine"] != r["engine"], "相同引擎版本对应了不同内容，请发布者提升引擎版本。")
            require(r["plugin"] != plugin or k == key, "插件版本未递增，请核对发布记录。")
        latest = repo.get("latest")
        if latest and version(plugin) < version(releases[latest]["plugin"]):
            require(version(info["engine"]) <= version(releases[latest]["engine"]), "较早的插件不能替换新版引擎。")
        target = root / "releases" / key
        require(target.resolve() == target, DAMAGED)
        target.parent.mkdir(mode=0o700, exist_ok=True)
        try:
            verify(target, key)
        except (Problem, OSError):
            with tempfile.TemporaryDirectory(dir=target.parent, prefix=".prepare-") as tmp:
                stage = Path(tmp) / "bundle"
                stage.mkdir(mode=0o700)
                verify(stage, key, copy_from=source)
                smoke(stage)
                verify(stage, key)
                if target.exists():
                    target.rename(target.parent / (".damaged-" + secrets.token_hex(12)))
                stage.rename(target)
        if not latest or version(plugin) >= version(releases[latest]["plugin"]):
            require(not latest or version(info["engine"]) >= version(releases[latest]["engine"]),
                    "新版插件不能悄悄降级引擎，请使用项目回退。")
            repo["latest"] = key
            # A restarted older worker cannot replace a newer resolver or undo a rollback.
            resolver = (target / BRIDGE / "hive_runtime.py").read_bytes()
            if not regular(root / RESOLVER) or (root / RESOLVER).read_bytes() != resolver:
                atomic(root / RESOLVER, resolver)
        if key not in releases or version(plugin) > version(releases[key]["plugin"]):
            releases[key] = dict(engine=info["engine"], plugin=plugin)
        if read(root / "registry.json", {}) != repo:
            atomic(root / "registry.json", canonical(repo))
        with lock(BASE):
            if activate or not (BASE / "active.json").exists():
                atomic(BASE / "active.json", canonical(dict(channel=channel)))
    return dict(channel=channel, engine=info["engine"], plugin=plugin, id=key, active=channel_root() == root)


def git(*args):
    result = subprocess.run(["git", "rev-parse", *args], capture_output=True, text=True, timeout=6)
    require(not result.returncode and result.stdout.strip(), "请在本机 Git 工作区运行。")
    return result.stdout.strip()


class Workspace:
    def __init__(self):
        self.path = Path(git("--show-toplevel")).resolve()
        self.common = Path(git("--git-common-dir")).resolve()
        self.root = self.path
        self.main = self.common.parent
        self.repo = digest(os.fsencode(self.common))
        self.state = self.main.with_name(self.main.name + ".wt") / ".state"
        self.task = ""
        if self.path.parent == self.state.parent and self.path.name != ".check":  # wf check runs the gate there.
            self.task = self.path.name
            task = self.job(self.task)
            require(task.get("home"), "无法确认任务原工作区，请先核对任务记录。")
            self.root = Path(task["home"])
            require(self.root.is_absolute() and self.root.resolve() == self.root and self.root.is_dir(),
                    "原工作区已移动，请先核对。")

    def policy(self):
        path = self.root / POLICY
        require(regular(path), "找不到共享入口说明，请核对当前分支是否已接入。")
        try:
            data = tomllib.loads(path.read_text())
        except (ValueError, OSError) as exc:
            raise Problem("无法读取 workflow/hive-runtime.toml，请核对 TOML 格式。") from exc
        require(data.get("mode") == "managed" and set(data) <= {"mode", "entry_api", "project_format", "pin"}
                and all(type(data.get(k)) is int and data[k] > 0 for k in ("entry_api", "project_format")),
                "共享入口配置无效，只能声明 mode、entry_api、project_format 和可选的 pin。")
        if "pin" in data:
            version(data["pin"])
        return data

    def job(self, name):
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name), "无法识别任务短名。")
        path = self.state / name / "state.json"
        if not path.exists() and not path.is_symlink():
            return {}
        data = read(path)
        require(data, "任务记录为空，请先核对原件。")
        return data

    def shift(self):
        return read(self.state / ".nightwatch/shift.json", {})

    def responsibility(self):
        record = read(self.state / "goals/current.json", {})
        owner = record.get("binding")
        if (record.get("schema") == 2 and "responsibility" in record and record.get("phase") != "closed"
                and isinstance(owner, dict) and owner.get("home") == str(self.path) and owner.get("owner") == os.getuid()):
            return record
        return {}

    def work(self, name, *, checkout=False):
        require(re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", name) and len(name) <= 96, "请核对工作编号。")
        record = read(self.state / ".work" / (name + ".json"))
        events = record.get("events")
        require(record.get("key") == name and isinstance(events, list) and events and isinstance(events[-1], dict))
        current = events[-1]
        rev = current.get("rev")
        require(isinstance(rev, str) and re.fullmatch(r"[0-9a-f]{12}\.[1-9]\d*", rev))
        if checkout:
            branch = subprocess.run(["git", "branch", "--show-current"], text=True, capture_output=True,
                                    check=True, timeout=5).stdout.strip() or "分离检出"
            require(record.get("home") == str(self.path) and record.get("branch") == branch,
                    "请回到交接单的发起工作区和分支核对。")
        binding = self.state / ".runtime/work" / name / (rev.split(".")[0] + ".json")
        return current.get("phase"), read(binding, {}).get("runtime_id")

    def bindings(self, *, include_qa=True):
        rows = []
        try:
            if goal := self.responsibility():
                rows.append(dict(name="持续职责", id=goal.get("runtime_id"), state=goal["phase"]))
        except (Problem, KeyError):
            rows.append(dict(name="本机跟进", id=None, state="unknown"))
        files = sorted(self.state.glob("*/state.json")) + [self.state / ".nightwatch/shift.json"]
        for path in files:
            if not path.exists():
                continue
            try:
                record = read(path)
                if record.get("phase") == "merged" or record.get("ended"):
                    continue
                rows.append(dict(name="值守" if path.name == "shift.json" else path.parent.name,
                                 id=record.get("runtime_id"), state=record.get("phase", "shift")))
            except Problem:
                rows.append(dict(name=path.parent.name, id=None, state="unknown"))
        for path in sorted((self.state / ".work").glob("*.json")):
            try:
                phase, key = self.work(path.stem)
                if phase in ("delivered", "reclaimed", "refused"):
                    continue
            except (Problem, OSError, TypeError, ValueError):
                phase, key = "unknown", None
            rows.append(dict(name="job:" + path.stem, id=key, state=phase))
        qa = self.state / "qa-inc"
        if include_qa and regular(qa / "run.lock"):
            try:
                with (qa / "run.lock").open("rb") as probe:
                    fcntl.flock(probe, fcntl.LOCK_SH | fcntl.LOCK_NB)
            except BlockingIOError:
                last = max((qa / "runs").glob("*/runtime.json"), default=None)
                if last and not (last.parent / "closed").exists():
                    with contextlib.suppress(Problem, OSError):
                        rows.append(dict(name="QA · " + last.parent.name,
                                         id=read(last).get("runtime_id"), state="testing"))
        return rows

    def context(self, token, data=None):
        require(isinstance(token, str) and re.fullmatch("[a-f0-9]{32}", token), "请核对委托编号。")
        path = self.state / ".runtime/contexts" / (token + ".json")
        # A context grants no authorization. It only chooses previously approved resources.
        head = self.path / ".git"
        branch = subprocess.run(["git", "symbolic-ref", "-q", "HEAD"], capture_output=True,
                                text=True, timeout=5).stdout.strip()
        identity = dict(repo=self.repo, path=str(self.path), branch=branch or git("HEAD"))
        if data is not None:
            require(not path.exists() and (head.exists() or self.path.parent == self.state.parent))
            atomic(path, canonical({**identity, **data, "opened": int(time.time())}))
        record = read(path)
        require(all(record.get(k) == v for k, v in identity.items()), "委托的项目或分支已变，请核对发起工作区。")
        return identifier(record.get("runtime_id"))

    def binding(self, args, tool):
        if self.task:
            record = self.job(self.task)
        elif tool == "wf" and args[:1] == ["goal"] and args[1:2] != ["start"]:
            record = self.responsibility()
        elif tool == "wf" and args[:2] == ["work", "show"] and len(args) > 2 and args[2].startswith("goal:"):
            record = self.responsibility()
            if record and args[2] != "goal:" + record.get("id", ""):
                return None
        elif tool == "wf" and args[:2] == ["context", "open"] and len(args) == 3:
            subject = args[2]
            if subject.startswith("job:"):
                phase, key = self.work(subject[4:], checkout=True)
                require(phase not in ("delivered", "reclaimed", "refused"), "工作已结束，请核对交接单。")
                return identifier(key)
            if subject == "--shift":
                shift = self.shift()
                require(shift and not shift.get("ended"), "请核对未结束的班次。")
                return identifier(shift.get("runtime_id"))
            return identifier(self.job(subject).get("runtime_id"))
        elif tool == "wf" and args[:1] in (["start"], ["_queued"], ["stop"], ["wait"], ["switch"]) and len(args) > 1:
            record = self.job(args[1])
        elif (tool == "wf" and args[:2] in (["work", "note"], ["work", "reclaim"], ["work", "stage"])
              and len(args) > 2 and not args[2].startswith("-")):
            name = args[2].removeprefix("job:")
            return identifier(self.work(name)[1])
        elif tool == "wf" and len(args) > 2 and (args[:2] == ["work", "show"] and args[2].startswith("job:")
                                                or args[0] == "team" and args[1] != "roles"):
            name = args[2].removeprefix("job:")
            if re.fullmatch(r"[a-z0-9-]{1,96}", name) and "stage" in read(self.state / ".work" / (name + ".json"), {}):
                return identifier(self.work(name)[1])
            return None
        elif tool == "wf" and args[:1] == ["night"] and args[1:2] != ["begin"]:
            # The engine's own shift lock enforces exclusivity and archives expired shifts.
            record = self.shift()
            if record.get("ended") or not record:
                return None
        else:
            return None
        if not record:
            return None
        require(record.get("runtime_id"), "旧任务或班次没有版本记录。请回原分支核对并收尾，不要重复派工。")
        return identifier(record["runtime_id"])


def select(ws, root, db, binding=None, *, recovery=False):
    """Keep work already accepted on its original release even after a local rollback."""
    releases = db["releases"]
    require(releases and db.get("latest") in releases, MISSING)
    latest = db["latest"]
    policy = ws.policy() if not recovery else dict(entry_api=1, project_format=1)
    pin = None if binding else policy.get("pin")
    paused = [] if recovery or binding else db["projects"].get(ws.repo, [])
    order = sorted(releases, key=lambda k: version(releases[k]["engine"]), reverse=True)
    if binding:
        require(binding in releases, "原任务的运行包未安装，请恢复对应版本。进度已保留。")
        order = [binding]
    elif pin:
        order = [k for k in order if releases[k]["engine"] == pin]
        require(order, f"项目固定在 {pin}，请先准备这一版。")
        require(order[0] not in paused, f"项目固定的 {pin} 已在本机暂停，请先核对回退记录。")
    available = []
    skipped = None
    for key in order:
        if key in paused:
            skipped = skipped or ("paused", "本机已暂停此项目的新版")
            continue
        try:
            _, info = verify(root / "releases" / key, key)
            require(info["engine"] == releases[key]["engine"])
            if not compatible(info, policy):
                skipped = skipped or ("incompatible", "新版要求不同的项目或状态格式，请由负责人核对迁移。")
                continue
        except (ValueError, OSError, Problem, TypeError, KeyError):
            skipped = skipped or ("damaged", DAMAGED)
            continue
        available.append(key)
        if len(available) == 2:
            break
    if binding and not available:
        raise Problem(f"原任务需要 {releases[binding]['engine']}，请恢复原包。进度已保留，未切换版本。")
    require(available, skipped[1] if skipped else INVALID)
    key = available[0]
    selection, reason = (("bound", "沿用开工版本") if binding else ("pinned", "项目固定版本") if pin
                         else skipped if key != latest and skipped else ("current", ""))
    return dict(id=key, mode="managed", engine=releases[key]["engine"], latest=releases[latest]["engine"],
                plugin=releases[latest]["plugin"], channel=root.name,
                selection=selection, reason=reason,
                previous=releases[available[1]]["engine"] if len(available) > 1 else None,
                paused=bool(db["projects"].get(ws.repo)), pin=pin)


def status(ws, root, action="status", expected=None):
    # A diagnostic takes one atomically published snapshot, without creating a store or lock.
    with lock(root) if action != "status" else contextlib.nullcontext():
        db = registry(root)
        if action == "follow" and expected is None:
            db["projects"].pop(ws.repo, None)
        value = select(ws, root, db)
        if action != "status":
            require(expected is None or value["id"] == expected, "生效版本已变，请刷新后再操作。")
            if action == "rollback":
                require(value["previous"] and not value["pin"], "请先核对项目固定版本或准备上一兼容版。")
                db["projects"].setdefault(ws.repo, []).append(value["id"])
            elif action == "follow":
                db["projects"].pop(ws.repo, None)
            else:
                raise Problem("可用命令有 status、rollback 和 follow。")
            value = select(ws, root, db)
            atomic(root / "registry.json", canonical(db))
        entries = ws.bindings()
        verified = {value["id"]: True}
        for row in entries:
            key = row.pop("id")
            release = db["releases"].get(key) if isinstance(key, str) else None
            row["engine"] = release["engine"] if release else None
            if release and key not in verified:
                verified[key] = False
                with contextlib.suppress(Problem, OSError, ValueError, TypeError, KeyError):
                    verify(root / "releases" / key, key)
                    verified[key] = True
            row["available"] = bool(release and verified[key])
        return {**value, "bindings": entries}


def asset(folder, name):
    """Read only manifest-listed, non-executable instructions, never user-supplied paths."""
    if name.startswith("skills/"):
        prefix = "template/" if name.split("/")[1] not in ("hive", "wf", "qa-inc") else ENGINE + "/"
    else:
        prefix = ENGINE + "/"
    target = prefix + name
    eligible = {r["path"] for r in read(folder / MANIFEST)["files"] if r["path"].endswith(".md")}
    require(target in eligible, "找不到该版本的岗位卡或 Skill。请用原委托编号核对资源名。")
    return (folder / target).read_text()


def dispatch(tool, args):
    ws = Workspace()
    root = channel_root()
    if tool == "wf" and args[:1] == ["runtime"]:
        request = [a for a in args[1:] if a != "--json"] or ["status"]
        require(len(request) == 1)
        result = status(ws, root, request[0])
        if "--json" in args:
            print(json.dumps(result, ensure_ascii=False))
        else:
            parts = [f"Hive {result['plugin']}"]
            if result['latest'] != result['plugin'] or result['engine'] != result['latest']:
                parts.append(f"本机引擎 {result['latest']}")
            if result['engine'] != result['latest']:
                parts.append(f"新任务 {result['engine']}")
            print(" · ".join([*parts, result['reason'] or '跟随插件']))
            for row in result["bindings"]:
                print(row["name"], row["engine"] or "待核实", row["state"], "" if row["available"] else "需恢复")
        return
    ctx = None
    if tool == "wf" and args[:1] == ["context"] and args[1:2] != ["open"]:
        require(len(args) >= 4 and args[1] in ("read", "run"), "用法 wf context open | read <编号> <资源> | run <编号> <入口> [参数]")
        ctx = ws.context(args[2])
        if args[1] == "run":
            tool, args = args[3], args[4:]
    recovery = tool == "wf" and (args[:1] in (["stop"], ["status"], ["doctor"]) or args[:2] in SAFE_ACTIONS)
    with lock(root):
        db = registry(root)
        try:
            bound = ws.binding(args, tool)
            require(not (bound and ctx and bound != ctx), "本次委托与原任务使用不同版本，请先核对原编号。")
            choice = select(ws, root, db, bound or ctx)
        except Problem:
            if not recovery:
                raise
            choice = select(ws, root, db, recovery=True)
        key = choice["id"]
        folder = root / "releases" / key
        if tool == "wf" and args[:1] == ["context"]:
            if args[1:2] == ["open"] and len(args) in (2, 3):
                token = secrets.token_hex(16)
                ws.context(token, dict(runtime_id=key))
                print(token)
                return
            require(args[1:2] == ["read"] and len(args) == 4)
            print(asset(folder, args[3]))
            return
    execute(folder, tool, args, key)


def execute(folder, tool, args, key):
    env = {**os.environ, "HIVE_RUNTIME_ID": key, "PYTHONDONTWRITEBYTECODE": "1"}
    if tool == "wf":
        path = folder / ENGINE / "wf"
    else:
        sys.path.insert(0, str(folder / BRIDGE))
        from managed import SCRIPTS, TOOLS
        require(tool in TOOLS or tool in SCRIPTS, "不支持的工具入口。")
        path = folder / "template/skills" / SCRIPTS[tool] if tool in SCRIPTS else folder / ENGINE / "tools" / tool
    require(regular(path), DAMAGED)
    if tool != "wf":
        # Some legacy tools use sibling imports; isolate their import roots from the checkout.
        import runpy
        sys.path[:0] = [str(path.parent), str(folder / ENGINE)]
        os.environ.update(env)
        sys.argv = [str(path), *args]
        runpy.run_path(str(path), run_name="__main__")
        return
    os.execve(sys.executable, [sys.executable, "-IB", str(path), *args], env)


def bridge(expected, op, name=""):
    # Only the worker supplies the preview fingerprint. A panel cannot name a bundle to execute.
    ws = Workspace()
    root = channel_root()
    with lock(root):
        db = registry(root)
        safe = op in ("duty", "duty-end", "goal", "goal-show", "goal-pause", "goal-close")
        receipt = op in ("work-check", "work-receipt") and name
        if receipt:
            require(name.startswith("desk-"))
            binding = identifier(ws.work(name, checkout=True)[1])
        try:
            current = select(ws, root, db, binding if receipt else None)
        except Problem:
            require(safe and expected == "recovery", "请核对项目版本。")
            current = select(ws, root, db, recovery=True)
        else:
            require(receipt or current["id"] == expected, "生效版本已变，请刷新项目并重新核对。")
        follow = op == "goal" or op.startswith("goal-") and op != "goal-start"
        if not receipt and (follow or (op.startswith("duty") and op != "duty-begin") or name):
            try:
                args = ["goal"] if follow else ["night"] if op.startswith("duty") else ["start", name]
                if bound := ws.binding(args, "wf"):
                    current = select(ws, root, db, bound, recovery=expected == "recovery")
            except Problem:
                if not safe:
                    raise
        key = current["id"]
        # Work is always owned by this plugin. For the original record use the same
        # verified reader as the board, even if that release predates flow-source.
        path = (SOURCE if op == "flow-source" else root / "releases" / key) / BRIDGE / "bridge.py"
        extra = ["--work-source", root.name, key] if op == "flow-source" else []
    os.execve(sys.executable, [sys.executable, "-IB", str(path), *extra],
              {**os.environ, "HIVE_RUNTIME_ID": key, "PYTHONDONTWRITEBYTECODE": "1"})


def command(args):
    if args[:1] == ["dispatch"] and len(args) >= 2:
        return dispatch(args[1], args[2:])
    if args[:1] == ["bridge"] and len(args) in (3, 4):
        return bridge(*args[1:])
    if args[:1] == ["prepare"]:
        import argparse
        options = argparse.ArgumentParser(description="从此发行包离线准备 Hive")
        options.add_argument("--channel", choices=CHANNELS, default="stable")
        options.add_argument("--activate", action="store_true", help="将此渠道设为本机使用的渠道")
        parsed = options.parse_args(args[1:])
        result = prepare(parsed.channel, activate=parsed.activate)
    elif args[:1] == ["resolve"]:
        ws, root = Workspace(), channel_root()
        result = select(ws, root, registry(root))
    elif args[:1] == ["project"] and len(args) in (2, 3):
        result = status(Workspace(), channel_root(), *args[1:])
    elif args[:1] == ["session"] and len(args) in (2, 3):
        ws, root = Workspace(), channel_root()
        with lock(root):
            db = registry(root)
            require(args[1] == select(ws, root, db)["id"], "生效版本已变，请重新核对。")
            bound = ws.binding(["start", args[2]], "wf") if len(args) == 3 else None
            key = select(ws, root, db, bound)["id"]
            token = secrets.token_hex(16)
            ws.context(token, dict(runtime_id=key))
        result = dict(context=token, engine=db["releases"][key]["engine"])
    else:
        raise Problem("请使用 prepare [--channel stable|trial|local] [--activate] 或在项目里运行 workflow/engine/wf runtime status。")
    print(json.dumps({"ok": True, **result}, ensure_ascii=False))


if __name__ == "__main__":
    try:
        command(sys.argv[1:])
    except (Problem, OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as exc:
        message = str(exc) if isinstance(exc, Problem) else "无法核对 Hive 本机安装。请检查磁盘空间、目录权限、Git 与插件版本。"
        if sys.argv[1:2] == ["dispatch"]:
            sys.exit(message)
        print(json.dumps(dict(ok=False, error=message), ensure_ascii=False))
        if sys.argv[1:2] != ["bridge"]:
            sys.exit(1)
