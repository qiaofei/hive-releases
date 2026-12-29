"""Read-only readiness checks. Never run project commands or include tool output in a finding."""
import argparse
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tomllib
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from wf_check import gate_id
from wf_delivery import repo_selector
from hive_schema import REQUIRED

STATES = {"ok": "通过", "limited": "受限", "blocked": "阻塞", "unknown": "未确认", "off": "未启用"}
GATE_HINT = "先核对项目脚本，再手动运行 workflow/engine/wf check。它可能安装依赖、运行测试和启动服务。"
RETRY = "检查网络后重新检测。"
LOCAL = "仍可查看本地任务和知识库。"


def probe(*cmd, timeout=5):
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "GIT_TERMINAL_PROMPT": "0",
           "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_LAZY_FETCH": "1", "LARKSUITE_CLI_NO_UPDATE_NOTIFIER": "1",
           "LARKSUITE_CLI_NO_SKILLS_NOTIFIER": "1"}
    try:
        return subprocess.run(cmd, capture_output=True, stdin=subprocess.DEVNULL, timeout=timeout,
                              text=True, errors="replace", env=env)
    except (OSError, subprocess.TimeoutExpired):
        return None


def git(*args):
    p = probe("git", "-c", "core.fsmonitor=false", *args)
    return p.stdout.strip() if p and p.returncode == 0 else ""


def regular(p):
    return p.is_file() and not p.is_symlink() and p.resolve() == p


def config(p):
    if not regular(p) or p.stat().st_size > 2_000_000:
        raise ValueError()
    return tomllib.loads(p.read_text())


def gate(state, cfg):
    if not str(cfg.get("gate", {}).get("command") or "").strip():
        return ("blocked", "没有配置项目检查命令。", "在 workflow/config.toml 中填写 [gate] command。", "项目负责人")
    path = state / "gate.json"
    if not path.exists():
        return ("blocked", "本机尚无通过记录。", GATE_HINT)
    try:
        data = json.loads(path.read_text()) if regular(path) else None
        if not isinstance(data, dict) or type(data.get("minutes")) not in (int, float):
            return ("unknown", "无法核实本机通过记录。", GATE_HINT)
        if data.get("inputs") == gate_id(cfg):
            return ("ok", "本机曾通过当前检查配置。")
        return ("limited", "本机曾通过，当前检查配置还未核实。", GATE_HINT)
    except (OSError, ValueError):
        return ("unknown", "检查记录无法读取。", GATE_HINT)


def lark_login():
    result = probe("lark-cli", "auth", "status")
    if result is not None:
        try:
            data = json.loads(result.stdout, strict=False)
            identities = data.get("identities", data.get("data", {}).get("identities"))
            if isinstance(identities, dict):
                user = identities.get("user") or {}
                if not result.returncode:
                    who = user.get("openId")
                    if isinstance(who, str) and who and user.get("available") is not False:
                        return ("ok", "已登录用户身份，未验证写入权限。"), who
                    return ("blocked", "飞书未登录用户身份。", "请在终端运行 lark-cli auth login 后重新检测。"), None
        except (ValueError, AttributeError):
            pass
    return ("unknown", "暂时无法确认飞书身份。", "运行 lark-cli auth status 核对，再重新检测。"), None


def tables(address):
    """Read schema metadata only. Never load records, initialize tables, or assume write access."""
    token = address.path.strip("/").split("/")[-1]
    denied = ("blocked", "飞书拒绝读取表结构。", "核对当前成员的读取权限。", "表格管理员")
    pending = ("unknown", "暂时无法确认表结构。", RETRY)
    if os.getenv("WF_NIGHT"):
        return ("unknown", "值守任务副本不能直接读取飞书。", "回到发起工作区重新检测。")

    def metadata(op, *args):
        result = probe("lark-cli", "base", op, "--base-token", token, *args, "--as", "user", timeout=5)
        if result is None:
            return None
        try:
            value = json.loads(result.stdout or "{}")
            if result.returncode or value.get("ok") is not True:
                if re.search(r"permission denied|forbidden|权限不足|无权访问", result.stderr + result.stdout, re.I):
                    raise PermissionError()
                return None
            if value.get("identity", "user") != "user":
                return None
            data = value.get("data") or {}
            if data.get("has_more") or data.get("base_token", token) != token:
                return None
            rows = data.get("tables" if op == "+table-list" else "fields")
            if isinstance(rows, list) and data.get("total") == len(rows):
                return rows
        except (ValueError, TypeError, AttributeError):
            return None

    try:
        rows = metadata("+table-list")
        if rows is None:
            return pending
        ids = {}
        for row in rows:
            if row.get("name") in REQUIRED:
                if row["name"] in ids or not re.fullmatch("tbl[a-zA-Z0-9]+", row.get("id", "")):
                    return pending
                ids[row["name"]] = row["id"]
        missing = [name for name in REQUIRED if name not in ids]
        if missing:
            return ("limited", "未读到" + "、".join(missing) + "表。", "核对表名、共享范围与读取权限。", "项目负责人")
        # Keep a hard limit on the number of CLI processes. Stop early on throttling.
        missing = []
        for name, columns in REQUIRED.items():
            fields = metadata("+field-list", "--table-id", ids[name])
            if fields is None:
                return pending
            seen = {row.get("name") for row in fields}
            missing.extend(name + " / " + key for key in columns if key not in seen)
        if missing:
            return ("limited", "未读到字段 " + "、".join(missing[:5]) + "。", "核对表结构和字段权限。", "项目负责人")
        return ("ok", "所需表和字段可见，未验证原单读写权限。")
    except PermissionError:
        return denied
    except (AttributeError, TypeError, ValueError):
        return pending


def lark_checks(address):
    login, account = lark_login()
    if not account or not address:
        return login, None
    structure = tables(address)
    # Do not reuse permissions if the user switched accounts during the read.
    if lark_login()[1] != account:
        message = ("unknown", "检测期间飞书身份发生变化或无法核实。", "请核对当前账号并重新检测。")
        return message, message
    return login, structure


def github(target, branch):
    # Never send credentials to an arbitrary host named in a project.
    if not re.fullmatch(r"github\.com/[\w.-]+/[\w.-]+", target, re.I):
        return ("unknown", "未联网核实此远端。", "请在终端核对目标主机、仓库和分支权限。")
    auth = probe("gh", "auth", "status", "--hostname", "github.com")
    if auth is None:
        return ("unknown", "GitHub 登录检查超时或不可用。", RETRY)
    if auth.returncode:
        if "not logged" in (auth.stderr + auth.stdout).lower():
            return ("blocked", "GitHub 尚未登录。", "在终端运行 gh auth login 后重新检测。")
        return ("unknown", "未能确认 GitHub 身份。", "运行 gh auth status 核对网络和登录。")
    if not branch:
        return ("unknown", "无法确认交付分支。", "请先选择项目分支。")
    from urllib.parse import quote
    path = "repos/" + target.split("/", 1)[1] + "/branches/" + quote(branch, safe="")
    reply = probe("gh", "api", "--hostname", "github.com", "--method", "GET", path, "--jq", ".name")
    if reply and not reply.returncode and reply.stdout.strip() == branch:
        return ("ok", "GitHub 目标分支可读，未验证推送或合并权限。")
    return ("unknown", "暂时无法确认 GitHub 目标分支可读。", "核对网络、目标分支和读取权限。")


def diagnose(online=False, board=None, runtime=None):
    checked = datetime.now(timezone.utc).isoformat(timespec="seconds")
    checks = []

    def add(key, label, scope, affects, state, reason, hint="", owner="本人"):
        checks.append(dict(id=key, title=label, scope=scope, state=state, reason=reason, affects=affects,
                           next=hint, owner=owner, checkedAt=checked))

    report = dict(schema=1, checks=checks, checkedAt=checked, online=online)
    add("python", "Python", "machine", ["local"], "ok", f"Python {sys.version.split()[0]}")
    cwd = git("rev-parse", "--show-toplevel")
    common = git("rev-parse", "--git-common-dir")
    if not cwd or not common:
        add("git", "Git 工作区", "machine", ["local"], "blocked", "无法定位 Git 工作区。", "安装 Git 并选择本机项目。")
        return report
    root, main = Path(cwd).resolve(), Path(common).resolve().parent
    state = main.with_name(main.name + ".wt") / ".state"
    branch = git("branch", "--show-current")
    add("git", "Git 工作区", "branch", ["develop"], "ok" if branch else "limited",
        "已识别当前分支。" if branch else "当前检出没有分支。", "" if branch else "开工前选择项目分支。")
    workflow = root / "workflow"
    managed = (workflow / "hive-runtime.toml").exists()
    if managed and runtime is None:
        try:
            sys.path.insert(0, str(HERE.parents[3] / "pilot/hive-cli"))
            import hive_runtime
            runtime = hive_runtime.status(hive_runtime.Workspace(), hive_runtime.channel_root())
        except Exception:  # The diagnostic must still work with an unreadable registry.
            runtime = {}
    if managed:
        good = runtime and runtime.get("engine")
        selection = (runtime or {}).get("selection")
        if good and selection in ("incompatible", "damaged"):
            needs_migration = selection == "incompatible"
            add("engine", "共享引擎", "branch", ["local"], "limited",
                ("新版与项目或状态格式不兼容。" if needs_migration else "新版运行包校验失败。") + f"新任务继续使用 {good}。",
                "核对项目迁移说明。" if needs_migration else "从同版可信安装包重新准备。",
                "项目负责人" if needs_migration else "本人")
        else:
            add("engine", "共享引擎", "branch", ["local"], "ok" if good else "blocked",
                f"新任务使用 {good}。" if good else "没有可用的共享引擎。",
                "" if good else "打开 Hive 检查运行包与项目格式。")
        for i, row in enumerate((runtime or {}).get("bindings", [])):
            if not row.get("available"):
                add("binding-" + str(i), "在途工作", "task", ["resume"], "blocked", "原任务运行包待恢复。",
                    "在环境与更新中核对开工版本，保留进度，避免重派。")
    else:
        files = ("wf", "wf_ai.py", "tools/needs-lark.py", "cards/assistant.md", "tools/qa-inc.py")
        ok = all(regular(workflow / "engine" / name) for name in files)
        add("engine", "仓内引擎", "branch", ["local"], "ok" if ok else "limited",
            "仓内关键文件齐全。" if ok else "未找到完整的仓内引擎。", "" if ok else "核对项目接入方式和所选分支。")
    try:
        cfg = config(workflow / "config.toml")
        local = main / "workflow/config.local.toml"
        personal = config(local) if local.exists() else {}
        stage = cfg.get("pr_stage")
        if stage is not None and (type(stage) is not int or stage not in range(1, 5)):
            raise ValueError()
        for k in ("gate", "test", "setup", "app", "people", "owners", "blackbox"):
            if not isinstance(cfg.get(k, {}), dict):
                raise ValueError()
        if (not isinstance(cfg.get("gate", {}).get("command", ""), str) or
                not isinstance(cfg.get("test", {}).get("base", ""), str) or
                not isinstance(cfg.get("test", {}).get("tool", ""), str)):
            raise ValueError()
        for section in ("owners", "people"):
            for value in cfg.get(section, {}).values():
                if not (isinstance(value, str) or isinstance(value, list) and all(isinstance(v, str) for v in value)):
                    raise ValueError()
        if not isinstance(personal.get("blackbox", {}), dict):
            raise ValueError()
        add("config", "项目配置", "branch", ["develop"], "ok", "项目与本机配置可读取。")
    except (ValueError, OSError):
        add("config", "项目配置", "branch", ["develop", "lark", "qa"], "blocked",
            "缺少配置或配置格式有误。", "核对本分支 workflow/config.toml 和主检出 config.local.toml。", "本人或项目负责人")
        return report
    try:
        from knowledge import directory_name, Problem
        marker = workflow / "knowledge.path"
        name = directory_name(root, marker.read_text().rstrip("\n") if regular(marker) else "docs")
        found = (root / name).is_dir() and not (marker.exists() and not regular(marker))
    except (Problem, OSError, ValueError):
        found = False
    add("docs", "知识库", "branch", ["knowledge"], "ok" if found else "limited",
        "共享目录可访问。" if found else "当前分支找不到可用的资料目录。", "" if found else "在知识库设置中核对目录。")
    add("gate", "开工自检", "repository", ["develop"], *gate(state, cfg))
    test = cfg.get("test", {})
    tool = str(test.get("tool", ""))
    lark = bool(test.get("base") or test.get("folder") or "records-lark" in tool) and not tool.endswith("records-file.py")
    delivery = bool(stage)
    if delivery:
        branch = "main" if stage in (3, 4) else branch
        remote = git("remote", "get-url", "origin")
        pushes = git("remote", "get-url", "--push", "--all", "origin").splitlines()
        try:
            target = repo_selector(remote) if remote and pushes else ""
            if any(repo_selector(p).lower() != target.lower() for p in pushes):
                target = ""
        except ValueError:
            target = ""
        add("origin", "交付仓库", "branch", ["develop"], "ok" if target else "blocked",
            "拉取与推送目标一致。" if target else "未设置 origin 或拉取与推送目标不一致。",
            "" if target else "核对 origin 的拉取和推送地址。当前分支仍可本地工作。", "项目负责人")
    if lark:
        try:
            addr = urlsplit(str(test.get("base", "")))
            valid = (addr.scheme == "https" and addr.netloc.lower() == addr.hostname and
                     re.fullmatch(r"[a-z0-9.-]+\.(feishu\.cn|larksuite\.com|larkoffice\.com)", addr.hostname or "")
                     and re.fullmatch("/base/[a-zA-Z0-9]+/?", addr.path) and
                     test.get("needs_base", test.get("base")) == test.get("base"))
        except ValueError:
            valid = False
        add("base", "飞书原单", "repository", ["lark"], "ok" if valid else "blocked",
            "已指定多维表格。" if valid else "未配置可识别的飞书原单地址。" + LOCAL,
            "" if valid else "核对 [test] base 指向的多维表格。", "项目负责人")
        ids = {git("config", k).casefold() for k in ("user.name", "user.email")} - {""}
        people = [u for u, values in cfg.get("people", {}).items()
                  if ids.intersection(x.casefold() for x in ([values] if isinstance(values, str) else values))]
        identity = len(people) == 1 and (not cfg.get("owners") or people[0].casefold() in
                                        {s.casefold() for s in cfg["owners"]})
        add("people", "团队成员", "account", ["lark"], "ok" if identity else "blocked",
            "Git 身份已匹配成员。" if identity else "当前 Git 身份未匹配唯一成员。",
            "" if identity else "核对 Git 身份和 [people]、[owners]。", "本人或项目负责人")

    with ThreadPoolExecutor(max_workers=2) as pool:
        check_lark = online and not os.getenv("WF_NIGHT") and lark and shutil.which("lark-cli") and not (board or {}).get("scope")
        lark_result = pool.submit(lark_checks, addr if valid and identity else None) if check_lark else None
        check_gh = online and delivery and target and shutil.which("gh")
        gh_result = pool.submit(github, target, branch) if check_gh else None
        if not lark:
            add("lark", "飞书原单", "repository", ["lark"], "off", "项目未启用飞书原单。")
        elif not shutil.which("lark-cli"):
            add("lark", "飞书工具", "machine", ["lark"], "blocked", "找不到 lark-cli。" + LOCAL,
                "安装 lark-cli 后登录用户身份，再重新检测。")
        elif (board or {}).get("scope"):
            add("lark", "飞书身份", "account", ["lark"], "ok", "已核对工作台当前账号。")
        else:
            add("lark", "飞书身份", "account", ["lark"], *(lark_result.result()[0] if lark_result else
                ("unknown", "尚未核实用户身份。", "联网重新检测。")))
        if lark and board is not None and board.get("scope"):
            complete = board.get("complete") is True
            add("tables", "表和字段", "account", ["lark"], "ok" if complete else "limited",
                "原单所需表和字段可读，未验证写入权限。" if complete else "部分表或字段未读全。" + LOCAL,
                "" if complete else "刷新原单，仍有缺项请负责人核对表结构和读取权限。", "本人或项目负责人")
        elif lark_result and lark_result.result()[1]:
            add("tables", "表和字段", "account", ["lark"], *lark_result.result()[1])
        elif lark and valid and identity and shutil.which("lark-cli"):
            add("tables", "表和字段", "account", ["lark"], "unknown", "未确认表和字段是否可读。", "刷新工作台原单核对。")
        if not delivery:
            add("github", "GitHub 交付", "repository", ["develop"], "off", "项目未指定 GitHub 交付档位。")
        elif not shutil.which("gh"):
            add("github", "GitHub 工具", "machine", ["develop"], "blocked", "找不到 gh，当前交付方式需要 GitHub。",
                "安装 GitHub CLI 并运行 gh auth login。")
        else:
            add("github", "GitHub 交付", "account", ["develop"], *(gh_result.result() if gh_result else
                ("unknown", "尚未确认 GitHub 登录及目标分支。", "核对 origin 后联网重新检测。")))
    bb = cfg.get("blackbox") or personal.get("blackbox")
    if not bb:
        add("qa", "增量测试", "branch", ["qa"], "off", "没有启用增量测试配置。")
    else:
        app = cfg.get("app") or {}
        ready = bool((app.get("start") or bb.get("desktop_start")) and app.get("ready") or
                     isinstance(bb.get("app"), dict) and bb["app"].get("path"))
        add("qa", "增量测试", "branch", ["qa"], "unknown" if ready else "limited",
            "找到被测应用配置，服务未试跑。" if ready else "请核对被测应用和就绪检查。",
            "启动测试前核对 [app]、[blackbox] 和所需测试账号。")
    shift = state / ".nightwatch/shift.json"
    try:
        data = json.loads(shift.read_text()) if regular(shift) else {}
        active = data and not data.get("ended") and data.get("until", float("inf")) > datetime.now().timestamp()
        add("duty", "值守授权", "task", ["duty"], "unknown" if active else "off",
            "有班次记录，执行前再核对当前授权。" if active else "当前没有未交班记录。",
            "用值守面板核对当前授权，随时可以停班。" if active else "")
    except (OSError, ValueError, AttributeError, TypeError):
        add("duty", "值守授权", "task", ["duty"], "unknown", "班次记录无法核实。", "请核对原班次，避免重复开班。")
    return report


def standalone(engine, argv):
    # Managed entry points intercept the runtime and context commands before launching wf.
    if [a for a in argv if a != "--json"] not in (["runtime"], ["runtime", "status"]):
        sys.exit("请从已接入共享模式的项目入口运行。仓内引擎仍可使用 wf doctor。")
    marker = engine / "VERSION"
    if not marker.exists() and engine.parent.parent.name == "template":
        marker = engine.parents[2] / "VERSION"
    try:
        value = marker.read_text().split()[0] if regular(marker) else ""
    except (OSError, ValueError, IndexError):
        value = ""
    explicit = (engine.parent / "hive-runtime.toml").exists()
    if explicit:
        sys.exit("检测到共享配置和仓内程序并存，请先核对入口。")
    if "--json" in argv:
        print(json.dumps(dict(mode="standalone", engine=value or None)))
    else:
        print("仓内引擎 " + (value or "版本待核对") + " · 当前分支仍使用仓内副本。")


def main(argv=None):
    cli = argparse.ArgumentParser(description="只读体检，不运行项目检查命令。")
    cli.add_argument("--online", action="store_true", help="复查飞书身份与 GitHub 目标分支，不试写")
    cli.add_argument("--json", action="store_true")
    args = cli.parse_args(argv)
    report = diagnose(args.online)
    if args.json:
        print(json.dumps(report, ensure_ascii=False))
    else:
        for row in report["checks"]:
            print(f"{STATES[row['state']]} · {row['title']}　{row['reason']}{row['next']}")


if __name__ == "__main__":
    main()
