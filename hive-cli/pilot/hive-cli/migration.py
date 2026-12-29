"""One-time migration of a clean, selected checkout. No pull, checkout, staging or commit."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hive_runtime as rt
import managed
from onboarding import GIT, ROOT, HOME, Stop, bundle, checkout, existing, require, run, target

INDEX = Path(__file__).with_name("legacy-files.json")
VERSION = "workflow/engine/VERSION"
STALE = "迁移范围或分支已变，未继续。请重新预览。"
PREFIXES = ("workflow/engine/", ".agents/skills/", ".claude/skills/")


def fingerprint(data, mode):
    return ("x" if mode & 0o111 else "-") + hashlib.sha256(data).hexdigest()


def snapshot(name):
    path = target(name)
    data = existing(name)
    if data is None:
        return None
    info = path.stat()
    require(info.st_nlink == 1 and stat.S_ISREG(info.st_mode), "请先核对文件链接 " + name)
    return data, stat.S_IMODE(info.st_mode)


def activity(ws):
    if ws.bindings(include_qa=False):
        return "还有未收尾的任务、交接单、班次或持续职责。请在原分支收尾后再迁移。"
    return ""


@contextlib.contextmanager
def quiet(ws, *, writing=False):
    # Previews never create state. Confirmation also excludes first use of these tools.
    with contextlib.ExitStack() as stack:
        for name in ("start.lock", "nightwatch.lock", "check.lock", "qa-inc/run.lock", "goal.lock"):
            path = ws.state / name
            require(path.resolve() == path and not path.is_symlink(), "请核对任务锁路径。")
            if not path.exists():
                if not writing:
                    continue
                path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            else:
                require(rt.regular(path), "请核对任务锁。")
            stream = stack.enter_context(path.open("ab" if writing else "rb"))
            try:
                fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise Stop("本机有任务、自检或增量测试正在运行，请等本轮结束。") from None
        yield


def candidates():
    for prefix in PREFIXES:
        root = target(prefix)
        for path in root.rglob("*"):
            require(not path.is_symlink(), "发现软链接，请先核对 " + path.relative_to(ROOT).as_posix())
            if path.is_file() and "__pycache__" not in path.parts and path.name != ".DS_Store":
                yield path.relative_to(ROOT).as_posix()


def references(custom):
    # Only return filenames. Avoid printing project contents, tokens and command lines.
    names = run([*GIT, "grep", "-Ilz", "-E", r"workflow/engine/|(\.agents|\.claude)/skills/",
                 "--", "."], allow_missing=True).split("\0")
    refs = {}
    for name in names:
        if not name or (name.startswith(PREFIXES) and name not in custom):
            continue
        path = target(name)
        require(path.stat().st_size <= 4_000_000, "请先核对大文件中的引擎引用 " + name)
        refs[name] = path.read_bytes()
    return refs


def plan(req, ws):
    branch, head, lock = checkout(req)
    require(head and not ws.task and ROOT == ws.root and not target(rt.POLICY).exists(), "请在旧项目的日常分支预览。")
    blockers = []
    if branch in ("main", "master"):
        blockers.append("请先建立迁移分支，在该分支预览。")
    if run([*GIT, "status", "--porcelain", "--untracked-files=all"]):
        blockers.append("工作区或暂存区有未提交改动，请先收好再重新预览。")
    if issue := activity(ws):
        blockers.append(issue)
    version_file = snapshot(VERSION)
    require(version_file, "旧引擎没有版本说明，不能确认文件归属。")
    line = version_file[0].decode().strip()
    version = line.split(" ")[0]
    known = rt.read(INDEX)
    current = (HOME / "VERSION").read_text().strip()
    catalog = {}
    if version == current:
        catalog = bundle()[0]
    elif version not in known["source"]:
        blockers.append("未收录这个版本的标准文件清单，项目保持原样。")
    if not re.fullmatch(r"[0-9]+\.[0-9]+\.[0-9]+ (?:[0-9a-f]{7,40}(?:\+改动)?|plugin|\?)", line) or version_file[1] & 0o111:
        blockers.append("版本文件有额外改动，请核实原件。")
    files = managed.entries()
    entries = run([*GIT, "ls-files", "-v", "-z", "--", *PREFIXES, "workflow/config.toml", rt.POLICY])
    tracked = {row[2:] for row in entries.split("\0") if row}
    if any(row and not row.startswith("H ") for row in entries.split("\0")):
        blockers.append("检测到稀疏检出或被 Git 跳过的文件，请使用完整的迁移工作区。")
    original, kept, verified = {}, set(), set()
    for name in sorted(candidates()):
        data, mode = original[name] = snapshot(name)
        neutral = re.sub(r"^\.(agents|claude)/skills/", "skills/", name)
        if name == VERSION:
            match = True
        elif catalog:
            match = name in catalog and fingerprint(*catalog[name]) == fingerprint(data, mode)
        else:
            match = version in known["files"].get(neutral, {}).get(fingerprint(data, mode), [])
        if name.startswith((".agents/", ".claude/")):
            folder = "/".join(name.split("/")[:3])
            if folder.split("/")[-1] not in ("hive", "wf", "qa-inc"):
                marker = folder + "/.installed-by-workflow"
                match = match and marker in tracked and target(marker).is_file()
        if match and name in tracked:
            verified.add(name)
        else:
            kept.add(name)

    # A custom package belongs to the project as a whole. Never rewrite only its front door.
    for prefix in (".agents/skills/", ".claude/skills/"):
        for folder in {"/".join(s.split("/")[:3]) for s in kept if s.startswith(prefix)}:
            if folder.split("/")[-1] in ("hive", "wf", "qa-inc"):
                continue
            for name in list(files):
                if name.startswith(folder + "/"):
                    del files[name]
            kept.update(n for n in original if n.startswith(folder + "/"))
    for name in sorted(kept.intersection(files)):
        blockers.append(name + " 不是已核实的标准入口，请保留原件并先由负责人处理。")
    require("workflow/engine/wf" in original and "workflow/engine/tools/needs-lark.py" in original,
            "原入口不完整，无法验证恢复路径。")
    for name in files:
        target(name)
        require(name in original or (not target(name).exists() and name not in tracked),
                "存在冲突路径，请核对 " + name)
    refs = references(kept)
    # Follow explicit project-relative references transitively without interpreting scripts.
    pending = list(refs.values())
    remaining = verified - set(files) - {VERSION}
    while pending:
        body = pending.pop()
        matches = {name for name in remaining if name.encode() in body}
        kept.update(matches)
        remaining.difference_update(matches)
        pending.extend(original[name][0] for name in matches)
    removed = sorted(verified - kept - set(files))
    writes = {k: v for k, v in files.items() if k not in kept and original.get(k) != v}
    cfg = existing("workflow/config.toml")
    require(cfg is not None, "请先核对项目配置。")
    stamp = rt.digest(rt.canonical([req["repo"], str(ROOT), branch, head, rt.digest(cfg), rt.manifest(HOME)[0],
        {n: [fingerprint(*v), v[1]] for n, v in original.items()},
        {n: fingerprint(*v) for n, v in writes.items()}, removed, sorted(kept),
        {n: rt.digest(v) for n, v in refs.items()}, blockers]))
    preview = dict(branch=branch, version=version, target=current, stamp=stamp, write=sorted(writes),
                   remove=removed, kept=sorted(kept), references=sorted(refs), blockers=blockers)
    return preview, writes, original, lock


def put(path, value):
    if value is None:
        path.unlink()
        return
    data, mode = value
    path.parent.mkdir(parents=True, exist_ok=True)
    require(path.parent.resolve() == path.parent, STALE)
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            os.fchmod(stream.fileno(), mode)
            os.fsync(stream.fileno())
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def apply(req, ws, expected):
    _, _, index = checkout(req)
    try:
        guard = index.open("xb")
    except FileExistsError:
        raise Stop("Git 正在操作这个工作区。请稍后重新预览。") from None
    touched = []
    try:
        with quiet(ws, writing=True):
            preview, writes, originals, _ = plan(req, ws)
            require(not preview["blockers"] and expected == preview["stamp"], STALE)
            order = sorted({**dict.fromkeys(preview["remove"]), **writes},
                           key=lambda n: (n == rt.POLICY, n == "workflow/engine/wf", n))
            for name in order:
                require(snapshot(name) == originals.get(name), STALE)
                value = writes.get(name)
                put(target(name), value)
                touched.append((name, originals.get(name), value))
            require(not activity(ws), STALE)
            require(all(snapshot(n) == v for n, _, v in touched), STALE)
            rt.select(ws, rt.channel_root(), rt.registry(rt.channel_root()))
            return dict(changed=len(touched), branch=preview["branch"])
    except BaseException:
        conflicts = []
        for name, original, value in reversed(touched):
            try:
                require(snapshot(name) == value)
                put(target(name), original)
            except (Stop, OSError):
                conflicts.append(name)
        if conflicts:
            raise Stop("有文件在恢复时又变了。请对照 Git 原件核实 " + "、".join(conflicts[:3])) from None
        raise
    finally:
        with guard:
            if os.path.samestat(os.fstat(guard.fileno()), index.lstat()):
                index.unlink()


def main(req):
    require(not os.getenv("WF_TASK") and not os.getenv("WF_NIGHT"))
    ws = rt.Workspace()
    if req.get("op") == "migration-preview":
        with quiet(ws):
            return plan(req, ws)[0]
    require(req.get("op") == "migration-apply" and req.get("confirm") is True and req.get("stamp"))
    require(rt.prepare(req.get("channel", "stable"))["active"], "请先核对本机渠道。")
    return apply(req, ws, req["stamp"])


if __name__ == "__main__":
    try:
        if sys.argv[1:] != ["--worker"]:
            import argparse
            cli = argparse.ArgumentParser(description="在目标项目根目录运行，默认只读预览。")
            cli.add_argument("--preview", action="store_true", help="核对当前分支迁移范围")
            cli.add_argument("--apply", metavar="STAMP", help="按已核对的预览指纹迁移")
            args = cli.parse_args()
            if args.preview and args.apply is not None:
                cli.error("--preview 和 --apply 不能一起使用")
            stamp = args.apply
            request = dict(op="migration-apply" if stamp else "migration-preview", stamp=stamp, confirm=bool(stamp),
                           branch=run([*GIT, "branch", "--show-current"]), channel=rt.channel_root().name,
                           repo="git:" + str(rt.Workspace().common))
        else:
            request = json.load(sys.stdin)
        result = dict(ok=True, **main(request))
    except (Stop, rt.Problem) as error:
        result = dict(ok=False, error=str(error))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError):
        result = dict(ok=False, error="无法核对项目原件和权限。请检查 Git 状态后再预览。")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if sys.argv[1:] != ["--worker"] and not result["ok"]:
        sys.exit(1)
