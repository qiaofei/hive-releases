"""First install only. Build Hive in an empty repo, then add the approved files.

The signed-in workspace supplies no executable, install path or table tooling.
Rebuild the plan on confirmation, including changes to the selected branch and
the existing project documents. No checkout, staging, commit or network access.
"""
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
from tempfile import TemporaryDirectory

sys.path.insert(0, str(Path(__file__).resolve().parent))
import hive_runtime as rt
import managed

HOME = Path(__file__).resolve().parents[2]
ENGINE = HOME / "template/workflow/engine"
ROOT = Path.cwd()
CONFIG = "workflow/config.toml"
IGNORE = ".gitignore"
STALE = "分支、引擎或待写文件已变化，请刷新并重新预览。"
GIT = ["git", "--no-optional-locks", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false"]
ENV = {k: v for k, v in os.environ.items() if not k.startswith("GIT_") and k not in ("BASH_ENV", "ENV")}
ENV.update(GIT_TERMINAL_PROMPT="0", GIT_NO_LAZY_FETCH="1", WF_SKIP_TABLE_INIT="1", WF_SKIP_KNOWLEDGE_INIT="1")


class Stop(Exception):
    pass


def require(ok, message=STALE):
    if not ok:
        raise Stop(message)


def run(args, cwd=ROOT, *, allow_missing=False):
    proc = subprocess.run(args, stdin=subprocess.DEVNULL, capture_output=True, timeout=45, cwd=cwd, env=ENV)
    require(proc.returncode == 0 or (allow_missing and proc.returncode == 1),
            "无法核对 Git 工作区或生成内置引擎，请检查 Git、Python 3.11 和插件安装。")
    return os.fsdecode(proc.stdout).rstrip("\n")


def checkout(req):
    top, common, lock = run([*GIT, "rev-parse", "--path-format=absolute", "--show-toplevel",
                             "--git-common-dir", "--git-path", "index.lock"]).splitlines()
    branch = run([*GIT, "branch", "--show-current"])
    require(Path(top).resolve() == ROOT and req.get("repo") == "git:" + str(Path(common).resolve())
            and branch and req.get("branch") == branch and not branch.startswith(("hive/task-", "hive/check-")))
    head = run([*GIT, "rev-parse", "-q", "--verify", "HEAD"], allow_missing=True)
    return branch, head, Path(lock)


def target(name):
    p = ROOT / name
    require(p.is_relative_to(ROOT) and p.resolve() == p and not p.is_symlink(),
            f"请先核对 {name}，安装不会沿链接写入。")
    return p


def existing(name):
    p = target(name)
    if not p.exists():
        return None
    require(p.is_file() and p.stat().st_size < 4 * 1024 * 1024, f"请先核对已有的 {name}。")
    return p.read_bytes()


def bundle(*, blank=False):
    """Only the trusted install.sh runs, never in the destination."""
    with TemporaryDirectory(prefix="hive-init-") as folder:
        stage = Path(folder)
        run([*GIT, "init", "-q", "--template="], stage)
        if not blank and target("workflow/proposals").is_dir():
            (stage / "workflow/proposals").mkdir(parents=True)
        before = None if blank else existing(IGNORE)
        if before is not None:
            (stage / IGNORE).write_bytes(before)
        run(["bash", str(ENGINE / "install.sh"), str(stage)], stage)
        files = {}
        for base in [IGNORE, "workflow", ".agents", ".claude"]:
            root = stage / base
            for path in ([root] if base == IGNORE else root.rglob("*")):
                require(not path.is_symlink(), "请核对内置引擎中的链接。")
                if path.is_file():
                    name = path.relative_to(stage).as_posix()
                    files[name] = (path.read_bytes(), path.stat().st_mode & 0o777)
        version = (HOME / "VERSION").read_text().strip()
        local = (HOME / ".git").exists()
        if not local:
            files["workflow/engine/VERSION"] = (f"{version} plugin\n".encode(), 0o644)
        return files, before, version, local


def plan(req):
    branch, head, lock = checkout(req)
    require(not target("workflow/engine").exists() and not target("workflow/lead").exists(),
            "发现不完整或旧版 Hive。请先核对 workflow/engine 和项目配置，首次安装不会覆盖它。")
    # Discover existing material in the actual project, not in the blank build.
    sys.path.insert(0, str(ENGINE / "tools"))
    import knowledge
    try:
        library = knowledge.Library(ROOT, req.get("directory"), req.get("reference"), req.get("ui"))
        docs = library.initial_files()
        require(library.options_raw is None or knowledge.OPTIONS not in docs,
                "项目已有团队规范设置。请先沿用，接入后在知识库中更改。")
    except knowledge.Problem as exc:
        raise Stop(str(exc)) from None
    require(not library.task_copy, "任务副本不能安装 Hive，请选择日常开发工作区。")
    warnings = list(dict.fromkeys(library.issues)) if library.partial else []
    files, before, version, local = bundle()
    shared = req.get("managed") is True
    require(not target(rt.POLICY).exists(), "已有共享入口配置，请先核对原项目。")
    if shared:
        files = managed.project_files(files)
    kept = set()
    config = existing(CONFIG)
    if config is not None:
        import tomllib
        try:
            tomllib.loads(config.decode())
        except ValueError:
            warnings.append("项目配置无法解析，会保留原文。接入后请用「配环境与飞书」核对配置。")
    for name in list(files):
        if name.startswith((".agents/", ".claude/")):
            folder = "/".join(name.split("/")[:3])
            if target(folder).exists():
                require(folder.split("/")[-1] not in ("hive", "wf", "qa-inc"),
                        f"已有 {folder}，请先核对原入口。首次安装不会替换它。")
                kept.add(folder)
                del files[name]
        elif (name == CONFIG and config is not None) or (name == "workflow/samples/README.md" and target(name).is_file()):
            kept.add(name)
            del files[name]
    ignore = files[IGNORE][0]
    require(ignore.startswith(before or b""))
    if ignore == before:
        del files[IGNORE]
    elif before is not None:
        require(target(IGNORE).stat().st_nlink == 1, "请先核对 .gitignore 的硬链接。")

    kept.update(item["source"] for item in library.catalog if not item["source"].startswith("https://"))
    if library.exists:
        kept.add(knowledge.INDEX)
    if library.setting is not None:
        kept.add(knowledge.SETTING)
    if library.options_raw is not None:
        kept.add(knowledge.OPTIONS)
    for name, body in docs.items():
        require(name not in files and (name in (knowledge.SETTING, knowledge.OPTIONS) or name in library.targets))
        files[name] = (body.encode(), 0o644)

    # A missing file that belongs to HEAD or the index may be a deletion in
    # progress, a sparse checkout, or a submodule. Leave all three alone.
    roots = ["--", IGNORE, "workflow", ".claude", ".agents", ":(literal)" + library.directory]
    tracked = set(run([*GIT, "ls-files", "-z", *roots]).split("\0"))
    if head:
        tracked.update(run([*GIT, "ls-tree", "-rz", "--name-only", head, *roots]).split("\0"))
    digest = hashlib.sha256()
    if shared:
        digest.update(rt.manifest(HOME)[0].encode())
    digest.update(json.dumps([str(ROOT), req["repo"], branch, head, sorted(kept), local, library.stamp]).encode())
    for name in sorted(files):
        path = target(name)
        data, mode = files[name]
        if name != IGNORE or before is None:
            require(not path.exists() and not any(x.as_posix() in tracked for x in [Path(name), *Path(name).parents]),
                    f"已有同名文件或 Git 正在跟踪 {name}，请先核对。")
            require(all(not (ROOT / p).exists() or (ROOT / p).is_dir() for p in Path(name).parents),
                    f"请先检查 {name} 的上层目录。")
        digest.update(json.dumps([name, mode, len(data)]).encode())
        digest.update(data)
    if before is not None:
        digest.update(b"ignore\0" + before)
    if config is not None:
        digest.update(b"config\0" + config)
    additions = ignore[len(before or b""):].decode().strip()
    info = dict(stamp=digest.hexdigest(), version=version, managed=shared, development=local, unborn=not head, partial=library.partial,
                directory=library.directory, configured=library.setting is not None,
                reference=library.ref_setting, ui=library.ui, optionsSet=library.options_raw is not None,
                standards=[row["title"] for row in library.standards],
                files=sorted(files), knowledge=sorted(docs), kept=sorted(kept), ignore=additions, warnings=warnings)
    return info, files, before, config, (branch, head, lock)


def install(req, files, before, config, expected):
    """Create exclusively, with Git checkout excluded, and keep .gitignore append-only."""
    added, made = {}, []
    lock = expected[-1]
    try:
        hold = lock.open("xb")
    except FileExistsError:
        raise Stop("Git 正在处理此工作区。请稍后刷新并重试。") from None
    try:
        require(checkout(req) == expected and existing(CONFIG) == config)
        for name in sorted(files, key=lambda n: (n == IGNORE, n == "workflow/engine/wf", n)):
            path = target(name)
            data, mode = files[name]
            if name == IGNORE and before is not None:
                # Last operation. Never rewrite the user's existing lines.
                fd = os.open(path, os.O_RDWR | os.O_APPEND | os.O_NOFOLLOW)
                with os.fdopen(fd, "r+b") as f:
                    st = os.fstat(fd)
                    require(stat.S_ISREG(st.st_mode) and st.st_nlink == 1 and f.read() == before)
                    f.write(data[len(before):])
                continue
            for folder in reversed(path.relative_to(ROOT).parents[:-1]):
                dest = target(str(folder))
                if not dest.exists():
                    dest.mkdir()
                    made.append(dest)
            with target(name).open("xb") as out:
                added[name] = os.fstat(out.fileno())
                out.write(data)
                os.fchmod(out.fileno(), mode)
    except BaseException:
        # Do not remove anyone else's changes, even if they arrived during a failed install.
        for name, created in reversed(added.items()):
            try:
                path = target(name)
                if os.path.samestat(path.lstat(), created) and path.read_bytes() == files[name][0]:
                    path.unlink()
            except (OSError, Stop):
                pass
        for folder in reversed(made):
            try:
                target(str(folder.relative_to(ROOT))).rmdir()
            except (OSError, Stop):
                pass
        raise
    finally:
        try:
            if os.path.samestat(os.fstat(hold.fileno()), lock.lstat()):
                lock.unlink()
        finally:
            hold.close()


def main(req):
    require(sys.version_info >= (3, 11), "请安装 Python 3.11 或更新版本。")
    require(not (os.getenv("WF_TASK") or os.getenv("WF_NIGHT")), "请在日常开发工作区接入项目。")
    require(req.get("op") in ("onboard-preview", "onboard-install"))
    info, files, before, config, expected = plan(req)
    if req["op"] == "onboard-preview":
        return info
    require(req.get("confirm") is True and req.get("stamp") == info["stamp"])
    if info["managed"]:
        channel = req.get("channel", "stable")
        require(rt.prepare(channel)["active"], "本机正在使用其他渠道，请核对运行包后再接入。")
    install(req, files, before, config, expected)
    approved = {name: hashlib.sha256(data).hexdigest() for name, (data, _) in files.items()}
    if config is not None:
        approved[CONFIG] = hashlib.sha256(config).hexdigest()
    return {"approved": approved}


def standalone():
    req = dict(op="onboard-preview", repo="git:" + str(Path(run([*GIT, "rev-parse", "--git-common-dir"])).resolve()),
               branch=run([*GIT, "branch", "--show-current"]), managed=True, channel=rt.channel_root().name)
    preview = main(req)
    if "--preview" in sys.argv:
        print(json.dumps(preview, ensure_ascii=False, indent=2))
    else:
        main({**req, "op": "onboard-install", "stamp": preview["stamp"], "confirm": True})
        print("已接入 Hive 共享引擎。请核对 git diff 和新增的入口，在项目根运行 workflow/engine/wf doctor。")


if __name__ == "__main__":
    if sys.argv[1:2] == ["--managed"]:
        try:
            standalone()
        except (rt.Problem, Stop) as exc:
            sys.exit(str(exc))
        sys.exit()
    try:
        reply = dict(ok=True, **main(json.load(sys.stdin)))
    except (rt.Problem, Stop) as exc:
        reply = dict(ok=False, error=str(exc))
    except PermissionError:
        reply = dict(ok=False, error="工作区中有文件或目录不可写。请核对本地权限和现有改动后刷新。")
    except (Exception, SystemExit):
        reply = dict(ok=False, error="未能完成接入。请检查仓库权限、原文档和本地改动，再刷新项目列表。")
    print(json.dumps(reply, ensure_ascii=False))
