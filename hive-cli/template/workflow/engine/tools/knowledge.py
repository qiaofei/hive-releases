"""Shared team standards, an optional reference folder and local review handoffs.

No model, network, project code or private settings are needed to inventory a
checkout. Only an explicit show of an approved Lark URL contacts Lark.
"""
import argparse
from contextlib import contextmanager
import datetime
import fcntl
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
from urllib.parse import quote, unquote, urlsplit
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
TEMPLATES = HERE.parent / "templates"
DEFAULT = "docs"
OPTIONS = "workflow/knowledge.options.json"  # Optional. A second folder and non-visual projects.
SETTING = "workflow/knowledge.path"
INDEX = "workflow/knowledge.md"  # Optional v1 attestations and explicit external references.
START = "<!-- hive:knowledge v1 -->"
END = "<!-- /hive:knowledge -->"
HEADER = """| ID | 主题 | 负责岗位 | 原件 | 核实状态 | 最近核实 |
|---|---|---|---|---|---|"""
PLACEHOLDER = "在这里简述项目面向谁、解决什么问题、主要模块与边界。未定的内容请标明待核实。"
PREFACE = f"""# 项目知识库

## 项目概览

{PLACEHOLDER}

## 阅读入口

下表由 `workflow/engine/wf knowledge` 维护。核实状态指上次登记，当前缺口、冲突和原件变化请用 `check` 复核。

"""
CORE = {
    "product": ("产品说明", "产品经理"),
    "domain": ("业务规范", "产品经理、需求分析师"),
    "architecture": ("技术架构", "技术负责人"),
    "design": ("UI 与交互规范", "交互设计师"),
    "env": ("环境规范", "技术负责人、测试环境工程师"),
    "quality": ("质量与验收规范", "测试负责人"),
}
TEAM = {**CORE, "prototype": ("产品原型", "产品经理、交互设计师")}
EXTRA = {
    "decisions": ("决策记录", "文档管理员"), "data": ("数据模型", "技术负责人"),
    "api": ("接口规范", "技术负责人"), "security": ("安全与隐私", "技术负责人"),
    "release": ("发布与回滚", "技术负责人"), "glossary": ("术语表", "产品团队"),
}
NAMES = {
    "product": "产品 产品概述 产品说明 产品文档 产品定义 product-overview 产品介绍",
    "domain": "业务 业务要点 业务知识 业务规则 业务规范 business business-rules",
    "architecture": "架构 架构设计 架构说明 系统架构 技术架构 architect arch system-architecture",
    "design": "设计基线 设计规范 UI与交互规范 UI交互规范 UI规范 UI设计规范 交互规范 设计系统 ui ui-guide ui-guidelines ui-spec design-system design-guidelines",
    "env": "环境 环境规范 环境说明 开发环境 本地开发 environment development dev-setup environment-setup setup",
    "quality": "质量 质量标准 质量规范 质量与验收规范 质量与验收 测试规范 测试策略 testing test-strategy qa",
    "decisions": "决策记录 技术决策 adr", "data": "数据模型 data-model 数据字典",
    "api": "接口规范 api-reference", "security": "安全规范 data-boundary 数据边界",
    "release": "发布规范 deployment 发布 回滚", "glossary": "术语表 业务术语",
}
STATES = ("待确认", "待补充", "可能过时", "有冲突", "不适用", "已确认")
ID = re.compile(r"[a-z][a-z0-9_-]{0,39}")
EXT = (".md", ".mdx", ".txt", ".rst")
HTML = (".html", ".htm")
ASSETS = (".pdf", ".fig", ".sketch", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp",
          ".docx", ".xlsx", ".pptx", ".drawio", ".excalidraw", ".pen", ".mp4", ".mov")
FORMATS = EXT + HTML + ASSETS
# File names on disk are only defaults. An adopted original stays where it is.
STARTERS = {"product": "product.md", "domain": "domain.md", "architecture": "architecture.md",
            "design": "design.md", "env": "environment.md", "quality": "quality.md"}
PROTOTYPE = "prototype/README.md"
PROTOTYPE_NOTE = """# 产品原型

<每套原型写一条。可把原型放在本目录，或直接链接项目里已有的原件。>

- 名称、适用版本与可打开的原件：
- 要验证的问题、试走步骤和样本复位方法：
- 模拟范围、已知限制、交互规范及验收依据：
"""
SKIP = {"node_modules", "vendor", "__pycache__", "dist", "build", "target"}
MAX_ENTRIES = 5000
MAX_DOCUMENTS = 1000
DOC_ROOTS = {"docs", "doc", "workflow", "wiki", "knowledge", "documentation", "文档"}
EXCLUDED = {"tasks", "engine", "specs", "samples", "archive", "archived", "归档", "node_modules",
            "vendor", "dist", "build", "research", "调研"}
DOC_LIMIT = 1024 * 1024
PREVIEW = 64000
LIMIT = 80
OUTDATED = "知识库或原件已经变化，请重新检查后再操作。"


# This module is also loaded directly by QA and install.sh under Python -I.
_spec = importlib.util.spec_from_file_location("knowledge_care", HERE / "knowledge_care.py")
care = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(care)
Problem = care.Error


def require(condition, message):
    if not condition:
        raise Problem(message)


def digest(data):
    return hashlib.sha256(data.encode("utf-8")).hexdigest()


def label(value, limit=48):
    require(isinstance(value, str) and 0 < len(value.strip()) <= limit
            and value.isprintable() and not re.search(r"[|<>\[\]`\\]", value), "请填写简短的单行名称，勿含 Markdown 标记。")
    return value.strip()


def validate_source(source, extensions=EXT):
    require(isinstance(source, str) and source == source.strip() and source.isprintable()
            and 0 < len(source) <= 400 and not re.search(r"[|`<>\[\]\\]", source),
            "请用仓库内的文档路径或飞书文档链接。")
    if source.startswith("https://"):
        parts = urlsplit(source)
        match = re.fullmatch(r"/(docx|docs|wiki|sheets)/[a-zA-Z0-9_-]+/?", parts.path)
        require(re.fullmatch(r"(?:[a-z0-9-]+\.)*(?:feishu\.cn|larksuite\.com)", parts.netloc, re.I)
                and match and not parts.fragment and (not parts.query or re.fullmatch(r"sheet=[\w-]+", parts.query))
                and (match[1] != "sheets" or parts.query),
                "请用飞书文档、知识库或带 ?sheet= 子表标识的表格 HTTPS 链接，去掉其他参数。")
        return source
    pieces = source.split("/")
    require(all(p and not p.startswith(".") for p in pieces)
            and source.lower().endswith(extensions) and ":" not in source
            and not source.lower().startswith(("workflow/engine/", "workflow/tasks/", "node_modules/"))
            and source.lower() != INDEX and not any(p.lower() in SKIP for p in pieces)
            and not re.search(r"(^|/)(?:credentials?|secrets?|passwords?)(\.|/|$)", source, re.I),
            "请选择仓库内公开给团队的 .md、.mdx、.rst 或 .txt 文件。不能引用隐藏目录、索引自身、引擎或任务目录。")
    return source


def safe_file(root, source):
    """Do not follow even in-repo links. Never open a FIFO, device or directory."""
    path = root / source
    try:
        require(path.resolve(strict=False) == path and path.is_relative_to(root), "文档路径不能包含软链接或离开项目。")
        if path.exists():
            require(stat.S_ISREG(path.lstat().st_mode), "文档需要是普通文件。")
    except (OSError, RuntimeError):
        raise Problem("无法核对文档路径，请检查目录和访问权限。") from None
    return path


def text_file(root, path):
    file = safe_file(root, path)
    try:
        with open(file, "rb", opener=lambda p, f: os.open(p, f | os.O_NOFOLLOW)) as stream:
            data = stream.read(DOC_LIMIT + 1)
        require(len(data) <= DOC_LIMIT, "原件超过 1 MiB，请拆出短索引并引用详细资料。")
        require(b"\0" not in data, "原件不是纯文本文档。")
        return data.decode("utf-8")
    except FileNotFoundError:
        raise Problem(f"{path} 找不到了，可能被删或挪走。请重新检查。") from None
    except (OSError, UnicodeError):
        raise Problem("文件缺失或无法读取，请检查路径、权限与 UTF-8 编码。") from None


def link(source):
    if not source:
        return "—"
    target = source if source.startswith("https://") else quote(os.path.relpath(source, "workflow"), safe="/-._~")
    return f"[{source}](<{target}>)"


def row_for(topic, source="", title="", owner=""):
    defaults = CORE.get(topic) or EXTRA.get(topic) or (topic, "文档管理员")
    return dict(id=topic, title=title or defaults[0], owner=owner or defaults[1], source=source,
                status="待确认", verified="", fingerprint="")


def render(rows):
    lines = [START, HEADER]
    for row in rows.values():
        date = row["verified"] or "—"
        if row["fingerprint"]:
            date += f' <!-- sha256:{row["fingerprint"]} -->'
        cells = [f'`{row["id"]}`', row["title"], row["owner"], link(row["source"]), row["status"], date]
        lines.append("| " + " | ".join(cells) + " |")
    return "\n".join(lines + [END])


def index_parts(raw):
    """Preserve all handwritten material outside the strictly delimited table."""
    if "hive:knowledge" not in raw:
        return (raw + "\n\n" if raw else PREFACE), {}, "\n"
    error = f"{INDEX} 的管理区格式有误或版本不支持。请核对标记、表头、重复 ID 和原件链接，已保留原文。"
    require(raw.count(START) == raw.count(END) == 1 and raw.count("hive:knowledge") == 2, error)
    before, _, rest = raw.partition(START)
    table, closing, after = rest.partition(END)
    lines = table.strip().splitlines()
    require(closing and "\n".join(lines[:2]) == HEADER and 2 <= len(lines) <= LIMIT + 2, error)
    rows = {}
    for line in lines[2:]:
        cells = [v.strip() for v in line.split("|")]
        require(len(cells) == 8 and cells[0] == cells[-1] == "", error)
        _, code, title, owner, ref, status, date, _ = cells
        topic = code.strip("`")
        require(ID.fullmatch(topic) and topic not in rows and status in STATES, error)
        source = "" if ref == "—" else ref[1:].partition("](<")[0]
        if source:
            validate_source(source)
        require(ref == link(source), error)
        item = row_for(topic, source, label(title), label(owner))
        item["status"] = status
        if date != "—":
            stamp = re.fullmatch(r"(\d{4}-\d{2}-\d{2}) <!-- sha256:([0-9a-f]{64}) -->", date)
            require(stamp and status == "已确认", error)
            item.update(verified=stamp[1], fingerprint=stamp[2])
        require(status != "已确认" or (item["fingerprint"] and source and not source.startswith("https://")), error)
        rows[topic] = item
    return before, rows, after


def normal(name):
    return re.sub(r"[\s_.-]", "", name).lower()


ALIASES = {normal(alias): k for k, names in NAMES.items() for alias in [k, *names.split()]}


def classify(path):
    stem, parent = normal(path.stem), normal(path.parent.name)
    if stem in ("index", "readme", "overview", "概述", "总览") and parent in ALIASES:
        return ALIASES[parent]
    if stem == "system" and parent == "architecture":
        return "architecture"
    return ALIASES.get(stem)


def discover(root):
    """Look in conventional project documentation locations, with finite bounds. The third value says that
    some folders lie deeper: nothing for a reader to act on, but no reason to start a second copy either."""
    result, issues, deeper = {}, [], False
    queue = [(root, 0)]
    scanned = 0
    while queue:
        folder, depth = queue.pop(0)
        try:
            paths = sorted(folder.iterdir())
        except OSError:
            issues.append("有文档目录无法读取，盘点范围不完整。")
            continue
        for path in paths:
            if path.name.startswith(".") or path.is_symlink():
                continue
            scanned += 1
            if scanned > 5000:
                return result, issues + ["已达到盘点上限，请手动关联更深的资料。"], deeper
            if path.is_dir():
                name = path.name.lower()
                if not depth and name not in DOC_ROOTS and name not in ALIASES:
                    continue
                if name not in EXCLUDED:
                    if depth < 5:
                        queue.append((path, depth + 1))
                    else:
                        deeper = True
            if not path.name.lower().endswith(EXT) or not path.is_file():
                continue
            rel = path.relative_to(root)
            topic = classify(rel)
            if topic:
                try:
                    result.setdefault(topic, []).append(validate_source(rel.as_posix()))
                except Problem:
                    issues.append("有候选资料的路径不符合共享要求，需手动核实。")
    return result, issues, deeper


def incomplete(text):
    """Only mechanical checks. No factual claim is approved by finding a file."""
    body = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    if "这份还是模板骨架" in body:
        return True
    lines = [s.expandtabs().rstrip() for s in body.splitlines() if s.strip()]
    content = False
    for i, raw in enumerate(lines):
        line = raw.lstrip()
        if line.startswith(("#", ">")):
            continue
        if re.fullmatch(r"(?:[-*]\s+)?(?:.{1,160}[：:]\s*)?(?:待定|待填|TODO|TBD|待补充|待调研.*|<[\u4e00-\u9fff][^>]*>)[。.]?", line, re.I):
            return True
        if re.fullmatch(r"[-*] .{1,160}[：:]", line):
            # A list heading with indented children is not an empty field.
            if i + 1 == len(lines) or len(lines[i + 1]) - len(lines[i + 1].lstrip()) <= len(raw) - len(line):
                return True
        if not line.startswith("<"):
            content = True
    return not content


def broken_links(root, source, text):
    missing = []
    pattern = r"""\]\(\s*(?:<([^<>\n]+)>|([^\s)<>]+))(?:[ \t]+(?:"[^"\n]*"|'[^'\n]*'))?\s*\)"""
    for quoted, plain in re.findall(pattern, re.sub(r"```.*?```", "", text, flags=re.S)):
        target = (quoted or plain).split("#", 1)[0].split("?", 1)[0]
        if ":" in target or target.startswith("/") or not target.lower().endswith(FORMATS):
            continue
        path = Path(os.path.normpath((root / source).parent / unquote(target)))
        try:
            if path.is_relative_to(root) and path.resolve() == path and not path.exists():
                missing.append(target[:120])
        except (OSError, RuntimeError):
            continue
        if len(missing) == 3:
            break
    return missing


def project_signals(root):
    """Concrete mismatches worth human review, not guesses about project maturity."""
    signals = {}
    for parent in ("frontend", "web", "src", "app", "apps", "ui", "client", "public"):
        base = root / parent
        if not base.is_dir() or base.is_symlink():
            continue
        for count, (directory, dirs, names) in enumerate(os.walk(base)):
            dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d not in {"node_modules", "vendor", "build", "dist", "target"})
            if count >= 100:
                break
            for name in sorted(names):
                path = Path(directory, name)
                if path.is_symlink():
                    continue
                if name.endswith((".tsx", ".vue", ".svelte", ".jsx")) or name == "index.html":
                    signals.setdefault("ui", str(path.relative_to(root)))
                if name.endswith((".py", ".go", ".java", ".rs", ".js", ".ts", ".tsx")):
                    signals.setdefault("code", str(path.relative_to(root)))
            if len(signals) == 2:
                return signals
    return signals


def contradictions(text, signals):
    text = re.sub(r"<!--.*?-->|```.*?```|<[^>]+>", "", text, flags=re.S)
    notes = []
    if "ui" in signals and re.search(r"(?:没有界面|暂无界面|无界面项目)(?=[，。；、）)\s]|$)", text):
        notes.append("说明称没有界面，但找到 " + signals["ui"] + "，请核对原型与正式产品的边界。")
    if signals and re.search(r"(?:没有代码|暂无代码|尚无代码)(?=[，。；、）)\s]|$)", text):
        example = signals.get("code") or signals["ui"]
        notes.append("说明称没有代码，但找到 " + example + "，请核实适用阶段。")
    return notes


def deleted_originals(root, *, directory=DEFAULT, index_only=False):
    """Missing tracked files can be deliberate deletions or a sparse checkout."""
    if not (root / ".git").exists():
        return set()
    names = [INDEX, SETTING, OPTIONS] if index_only else [INDEX, SETTING, OPTIONS, *(f"workflow/{k}.md" for k in CORE),
                                                *(f"{directory}/{n}" for n in ("README.md", *STARTERS.values(), PROTOTYPE))]
    missing = [name for name in names if not os.path.lexists(root / name)]
    if not missing and index_only:
        return set()
    reserved = set()
    # --deleted alone omits skip-worktree files. Include matching paths from
    # the index and any staged deletions, without reading unavailable blobs.
    paths = [INDEX, SETTING, OPTIONS] if index_only else [SETTING, OPTIONS, *(":(icase)*" + ext for ext in EXT), ":(literal)" + directory]
    for args in (["ls-files", "--cached"], ["diff", "--cached", "--no-renames", "--no-ext-diff", "--name-only", "--diff-filter=D"]):
        cmd = ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args, "-z", "--", *paths]
        try:
            result = subprocess.run(cmd, cwd=root, capture_output=True, timeout=10,
                                    env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_TERMINAL_PROMPT": "0"})
        except (OSError, subprocess.TimeoutExpired):
            return set(missing)
        if result.returncode:
            return set(missing)
        for name in result.stdout.decode(errors="replace").split("\0"):
            if name in missing:
                reserved.add(name)
                continue
            if index_only or not name:
                continue
            if name.startswith(directory + "/") and name.lower().endswith(FORMATS) and not os.path.lexists(root / name):
                reserved.add(name)
                continue
            parents = name.lower().split("/")[:-1]
            if parents and parents[0] not in DOC_ROOTS and parents[0] not in ALIASES:
                continue
            if any(p.startswith(".") or p in EXCLUDED for p in parents):
                continue
            if classify(Path(name)) in CORE and not os.path.lexists(root / name):
                reserved.add(name)
    return reserved


def ignored_paths(root, names):
    """Untracked, ignored files stay private. Tracked files remain shareable."""
    if not names or not (root / ".git").exists():
        return set()
    paths = [name for name in names if name and not name.startswith("https://")]
    if not paths:
        return set()
    try:
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                                 "check-ignore", "-z", "--stdin"], cwd=root,
                                input=os.fsencode("\0".join(paths) + "\0"), capture_output=True, timeout=10)
    except (OSError, subprocess.TimeoutExpired):
        raise Problem("无法核对 Git 忽略规则。") from None
    require(result.returncode in (0, 1), "无法核对 Git 忽略规则，请检查路径和仓库状态。")
    return set(os.fsdecode(result.stdout).split("\0")) - {""}


def checkout(root):
    """Identify the worktree and its own checkout lock, including on an unborn branch."""
    if not (root / ".git").exists():
        return "", "", False
    try:
        info = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false",
                               "rev-parse", "--path-format=absolute", "--git-common-dir",
                               "--git-path", "index.lock", "--abbrev-ref", "--verify", "--quiet", "HEAD"],
                              cwd=root, capture_output=True, timeout=10)
        lines = os.fsdecode(info.stdout).splitlines()
        if info.returncode and len(lines) == 2:
            # An unborn branch has a name but no commit to resolve.
            branch = subprocess.run(["git", "symbolic-ref", "--short", "HEAD"], cwd=root,
                                    capture_output=True, timeout=10)
            lines.extend(os.fsdecode(branch.stdout).splitlines())
    except (OSError, subprocess.TimeoutExpired):
        raise Problem("无法核对工作区，请检查 Git。") from None
    require(len(lines) == 3, "无法核对工作区，请检查 Git。")
    main = Path(lines[0]).resolve().parent
    task = root.parent == main.with_name(main.name + ".wt").resolve() or lines[2].startswith(("hive/task-", "hive/check-"))
    return lines[1], lines[2], task


def directory_name(root, name):
    """A repository path, never a shell fragment, URL, hidden folder or link."""
    require(isinstance(name, str) and name == name.strip() and 0 < len(name) <= 300, "请填写项目内的文档目录，例如 docs。")
    name = name.removesuffix("/")
    require(name and not name.lower().endswith(FORMATS) and not re.search(r"[*?]", name), "请填写明确的项目目录，不能选择文档或通配符。")
    try:
        validate_source(name + "/README.md")
    except Problem:
        raise Problem("请填项目里面的目录，例如 docs。隐藏目录、引擎和任务目录不行。") from None
    path = root / name
    try:
        require(path.resolve() == path and path.is_relative_to(root), "目录不能包含软链接或离开项目。")
        require(all(not p.exists() or p.is_dir() for p in [path, *path.parents] if p.is_relative_to(root)),
                "请使用项目内的目录，路径上已有同名文件。")
    except (OSError, RuntimeError):
        raise Problem("无法核对文档目录，请检查路径和权限。") from None
    return name


def protected_docs(root):
    """Keep the existing entry and environment/business safeguards after a move."""
    path = DEFAULT
    try:
        if safe_file(root, SETTING).exists() and not ignored_paths(root, [SETTING]):
            path = directory_name(root, text_file(root, SETTING).removesuffix("\n"))
    except Problem:
        pass  # An invalid setting must not block unrelated worktree operations.
    return [OPTIONS, *(f"{path}/{name}.md" for name in ("README", "INDEX", "env", "environment", "domain"))]


def scan_folder(root, directory):
    """Inventory filenames only. Never run project code, sniff binary files or follow links."""
    folder = root / directory
    if not folder.exists():
        return [], []
    paths, issues = [], []
    scanned = 0

    def skipped(_):
        issues.append("部分子目录无法读取，请核对访问权限。")

    for parent, dirs, names in os.walk(folder, onerror=skipped):
        scanned += len(dirs) + len(names)
        if scanned > MAX_ENTRIES:
            issues.append("已达到目录扫描上限，请直接查阅项目目录或选择较小的目录。")
            break
        dirs[:] = sorted(d for d in dirs if not d.startswith(".") and d.lower() not in SKIP
                         and not (Path(parent) / d).is_symlink())
        if Path(parent) == root / "workflow":
            dirs[:] = [d for d in dirs if d.lower() not in ("tasks", "engine", "proposals")]
        for name in sorted(names):
            if name.startswith(".") or not name.lower().endswith(FORMATS):
                continue
            path = Path(parent) / name
            if path.is_symlink() or not path.is_file():
                continue
            try:
                source = validate_source(path.relative_to(root).as_posix(), FORMATS)
            except Problem:
                continue
            paths.append(source)
            if len(paths) >= MAX_DOCUMENTS:
                return paths, issues + ["已达到文档列表上限，请直接查阅完整目录或缩小范围。"]
    return paths, issues


def map_links(root, entry, text, references):
    """Only direct, ordinary Markdown links from the folder's own landing page.
    No crawling, embeds, automatic network access or arbitrary path reads."""
    links = {}
    if not text:
        return links
    body = re.sub(r"<!--.*?-->|```.*?```|`[^`\n]+`", "", text, flags=re.S)
    pattern = r"(?<!!)\[([^\]\n]{1,160})\]\(\s*(?:<([^<>\n]+)>|([^\s)<>]+))\s*\)"
    for title, quoted, plain in re.findall(pattern, body):
        target = (quoted or plain).split("#", 1)[0]
        if not target or target.startswith(("/", "\\")):
            continue
        try:
            if target.startswith("https://"):
                source = validate_source(target)
            else:
                name = unquote(target.split("?", 1)[0])
                if ":" in name or name.startswith("/") or "\\" in name or not name.isprintable():
                    continue
                path = Path(os.path.normpath((root / entry).parent / name))
                if not path.is_relative_to(root) or path.resolve() != path:
                    continue
                relative = path.relative_to(root).as_posix()
                if name.endswith("/"):
                    directory_name(root, relative)
                    # A directory link names one landing page, never a new scan root.
                    relative = next((f"{relative}/{child}" for child in ("index.html", "index.htm", "README.md", "INDEX.md")
                                     if safe_file(root, f"{relative}/{child}").is_file()), "")
                source = validate_source(relative, FORMATS)
            if title.strip().isprintable():
                links.setdefault(source, title.strip())
                references[quoted or plain] = source
        except (Problem, ValueError, OSError, RuntimeError):
            continue
        if len(links) > MAX_DOCUMENTS:
            break
    return links


def map_text(directory, sources, alternatives=None):
    lines = ["# 项目文档", "", "## 项目概览", "", PLACEHOLDER, "", "## 阅读入口", ""]

    def add_links(group):
        for source, title in group.items():
            target = source if source.startswith("https://") else quote(os.path.relpath(source, directory), safe="/-._~")
            lines.append(f"- [{title}](<{target}>)")

    add_links(sources)
    if alternatives:
        lines.extend(["", "## 同主题资料", "", "请核对各自的适用版本，由负责人指定正式原件。", ""])
        add_links(alternatives)
    lines.extend(["", "全员按任务选读。涉及界面时，一起核对交互规范、原型和实际行为。"
                  "已有资料可直接链接原件，说明适用范围和版本。", ""])
    return "\n".join(lines)


class Library:
    def __init__(self, root, directory=None, reference=None, ui=None):
        self.root = Path(root).resolve()
        self.git_lock, self.branch, task = checkout(self.root)
        self.task_copy = restricted() or task
        self.ignored = ignored_paths(self.root, {SETTING, INDEX, OPTIONS, "README.md", "AGENTS.md", "CLAUDE.md", "workflow/INDEX.md"})
        self.setting = (text_file(self.root, SETTING)
                        if SETTING not in self.ignored and safe_file(self.root, SETTING).exists() else None)
        self.active = directory_name(self.root, self.setting.removesuffix("\n") if self.setting is not None else DEFAULT)
        self.directory = self.active if directory is None else directory_name(self.root, directory)
        self.custom = self.directory != DEFAULT
        self.options_raw = (text_file(self.root, OPTIONS)
                            if OPTIONS not in self.ignored and safe_file(self.root, OPTIONS).exists() else None)
        try:
            options = json.loads(self.options_raw) if self.options_raw is not None else {}
        except (ValueError, RecursionError):
            raise Problem(f"请检查 {OPTIONS} 的格式，原文已保留。") from None
        require(type(options) is dict and not set(options) - {"reference", "ui"}
                and type(options.get("ui", True)) is bool and isinstance(options.get("reference", ""), str),
                f"请核对 {OPTIONS} 中的 reference 和 ui，原文已保留。")
        self.options = options
        if reference is None:
            reference = options.get("reference", "")
        require(isinstance(reference, str) and (ui is None or type(ui) is bool), "请核对参考目录和界面设置。")
        self.ref_setting = directory_name(self.root, reference) if reference else ""
        self.reference = self.ref_setting or self.directory
        self.ui = options.get("ui", True) if ui is None else ui
        self.exists = INDEX not in self.ignored and safe_file(self.root, INDEX).exists()
        self.raw = text_file(self.root, INDEX) if self.exists else ""
        files, self.issues = scan_folder(self.root, self.directory)
        self.index_error = ""
        try:
            self.prefix, self.saved, self.suffix = index_parts(self.raw)
        except Problem as error:
            # Bad v1 metadata cannot hide an otherwise readable folder. Never
            # mine it for links, reuse its confirmations or repair it on init.
            self.index_error = str(error)
            self.prefix, self.saved, self.suffix = "", {}, ""
            self.issues.append(self.index_error)
        self.indexed = START in self.raw
        self.home = f"{self.directory}/README.md"
        names = [name for topic, name in STARTERS.items() if self.ui or topic != "design"]
        self.targets = [f"{self.directory}/{n}" for n in ("README.md", *names, *([PROTOTYPE] if self.ui else []))]
        self.guide = f"{self.directory}/{PROTOTYPE}"
        self.ignored.update(ignored_paths(self.root, {*files, *self.targets,
                                                      *(row["source"] for row in self.saved.values())}))
        self.paths = [source for source in files if source not in self.ignored]
        by_name = {p.casefold(): p for p in self.paths}
        self.entry = next((by_name[f"{self.directory}/{name}.md".casefold()] for name in ("README", "INDEX")
                           if f"{self.directory}/{name}.md".casefold() in by_name), "")
        self.entry_text = ""
        if self.entry:
            try:
                self.entry_text = text_file(self.root, self.entry)
            except Problem as error:
                self.issues.append(f"{self.entry} · {error}")
        self.references = {}
        self.links = map_links(self.root, self.entry, self.entry_text, self.references)
        entry_links = set(self.links)
        # A prototype guide is a single, deliberate entry. Never recurse into
        # links in other documents or turn a random HTML attachment into a demo.
        self.guide_text, self.guide_refs, self.guide_links = "", {}, {}
        if self.guide in self.paths:
            try:
                self.guide_text = text_file(self.root, self.guide)
                self.guide_links = map_links(self.root, self.guide, self.guide_text, self.guide_refs)
                for path, title in self.guide_links.items():
                    self.links.setdefault(path, title)
            except Problem as error:
                self.issues.append(f"{self.guide} · {error}")
        if len(self.links) > MAX_DOCUMENTS:
            self.issues.append("导航链接过多，请直接查看原文。")
        self.ignored.update(ignored_paths(self.root, set(self.links)))
        self.links = {p: title for p, title in self.links.items() if p not in self.ignored}

        # Only look outside an unconfigured folder to adopt old projects that
        # lack a landing page. Explicit folders and maps define their own scope.
        self.adopting = not self.custom and not self.entry and self.setting is None and not self.index_error
        self.candidates, self.demos, deeper = {}, {}, False
        if self.adopting:
            self.candidates, notes, deeper = discover(self.root)
            self.issues.extend(notes)
            # Hive keeps a set per folder there, and the folder's name is all that tells them apart.
            self.demos = {p.relative_to(self.root).as_posix(): p.parent.name
                          for p in sorted(self.root.glob("workflow/product/prototype*/index.html"))}
            self.ignored.update(ignored_paths(self.root, {p for paths in [*self.candidates.values(), self.demos] for p in paths}))
        # A reference path, archived draft or a prototype's trial notes cannot
        # implicitly become a governing document, even with a matching basename.
        def eligible(source):
            if source in entry_links:
                return True
            if self.reference != self.directory and source.startswith(self.reference + "/") and not (
                    self.directory.startswith(self.reference + "/") and source.startswith(self.directory + "/")):
                return False
            parts = Path(source).parts
            folders = parts[len(Path(self.directory).parts):-1] if source.startswith(self.directory + "/") else parts[:-1]
            return not any(part.casefold() in EXCLUDED | {"prototype", "prototypes", "原型", "产品原型"} for part in folders)

        for topic, sources in self.candidates.items():
            self.candidates[topic] = [p for p in sources if eligible(p)]
        for source in [*self.paths, *self.links]:
            if source not in entry_links and (source in self.guide_links or not eligible(source)):
                continue
            if source.lower().endswith(EXT) and (topic := classify(Path(source))):
                paths = self.candidates.setdefault(topic, [])
                if source not in paths:
                    paths.append(source)
        self.private = {topic for topic, paths in self.candidates.items() if set(paths) & self.ignored}
        for topic in self.private:
            self.candidates[topic] = [p for p in self.candidates[topic] if p not in self.ignored]
        self.reserved = deleted_originals(self.root, directory=self.directory)
        if self.custom or not self.adopting:
            self.reserved = {p for p in self.reserved if p in {SETTING, INDEX, OPTIONS} or p.startswith(self.directory + "/")}
        if self.reserved:
            self.issues.append("Git 中有共享资料未检出或正在删除，请先核对，已暂停新建文件。")
        if any(p in self.ignored for p in self.targets):
            self.issues.append("Git 忽略了部分默认路径，请核对共享范围。")
        self.partial = deeper or bool(self.issues)
        self.read_only = self.task_copy or bool({SETTING, INDEX, OPTIONS} & (self.ignored | self.reserved))
        if self.task_copy:
            self.issues.append("任务副本只读本地资料，请在日常开发工作区维护共享目录。")
        if {SETTING, INDEX, OPTIONS} & self.ignored:
            self.issues.append("Git 忽略了目录设置或旧索引，请先核对忽略规则。")
        self.signals = project_signals(self.root)
        self.fingerprints = {}
        self.rows = {}
        # Old attestations and CLI aliases still work. They never determine
        # which role sees a file, and discovery never writes a register.
        visible = set(self.paths) | set(self.links)
        for topic in dict.fromkeys([*self.saved, *self.candidates]):
            previous = self.saved.get(topic)
            if self.custom and previous and previous["source"] not in visible:
                if topic not in self.candidates:
                    continue
                previous = None
            if previous and (previous["source"] or previous["status"] == "不适用"):
                self.rows[topic] = previous
                continue
            choices = self.candidates.get(topic, [])
            source = choices[0] if len(choices) == 1 else ""
            self.rows[topic] = dict(previous, source=source) if previous else row_for(topic, source)
        self.items = {k: self.inspect(row) for k, row in self.rows.items()}
        self.overview = self.summary()
        self.inspect_entries()
        self.catalog = self.inventory()
        self.prototypes = self.prototype_entries()
        self.standards = self.team_documents()
        self.plan = self.templates()
        self.fill = self.missing_templates()
        # Supplementary files can be read, but can never become a team standard
        # or an automatic test input as a side effect of changing this path.
        self.supplement = []
        self.ref_issues = []
        if self.reference != self.directory:
            refs, self.ref_issues = scan_folder(self.root, self.reference)
            self.ignored.update(ignored_paths(self.root, refs))
            self.supplement = self.inventory(refs)
        self.ref_items = self.reference_entries()
        self.stamp = digest(json.dumps([str(self.root), self.git_lock, self.branch, self.raw, self.exists,
                                        self.setting, self.directory, self.entry_text, self.catalog, self.overview,
                                        self.issues, self.items, self.fingerprints, self.plan, self.fill,
                                        self.options_raw, self.ref_setting, self.ui, self.guide_text,
                                        self.ref_items, self.ref_issues, self.standards],
                                      sort_keys=True, ensure_ascii=False))

    def summary(self):
        def paragraph(raw):
            section = re.search(r"(?ms)^## 项目概览[ \t]*\r?\n(.*?)(?=^## |\Z)", raw)
            body = section[1] if section else raw
            if body.strip().startswith(PLACEHOLDER):
                return ""
            body = re.sub(r"<!--.*?-->|\x60\x60\x60.*?\x60\x60\x60", "", body, flags=re.S)
            return next((line.strip()[:400] for line in body.splitlines()
                         if line.strip() and not line.lstrip().startswith(("#", "|", "-", "<", "!["))), "")

        intro = paragraph(self.entry_text)
        if not intro and self.exists and not self.custom:
            intro = paragraph(self.prefix)
        if not intro and "README.md" not in self.ignored:
            try:
                intro = paragraph(text_file(self.root, "README.md"))
            except Problem:
                pass
        return intro

    def overview_line(self):
        """Only a single standalone paragraph under the explicit heading is editable."""
        if not self.entry_text or len(re.findall(r"(?m)^## 项目概览[ \t]*\r?$", self.entry_text)) != 1:
            return None
        hit = re.search(r"(?m)^## 项目概览[ \t]*\r?\n(?:[ \t]*\r?\n)*([^\r\n]+)(?=\r?\n(?:[ \t]*\r?\n|## |\Z))", self.entry_text)
        if hit and hit[1].strip() and overview_valid(hit[1]) and not re.search(r"\]\(", hit[1]):
            return hit
        return None

    def update_overview(self, value):
        hit = self.overview_line()
        require(hit, "请在目录入口原文维护多段概览。")
        require(overview_valid(value) and value.strip() != PLACEHOLDER, "请写 1 至 400 字的单段纯文本概览。")
        changed = self.entry_text[:hit.start(1)] + value.strip() + self.entry_text[hit.end(1):]
        require(len(changed.encode()) <= DOC_LIMIT, "文档过长，请缩短概览。")
        return {self.entry: changed} if changed != self.entry_text else {}

    def inspect_entries(self):
        for name in ("AGENTS.md", "CLAUDE.md", "workflow/INDEX.md", "README.md"):
            if name in self.ignored:
                continue
            try:
                text = text_file(self.root, name)
            except Problem:
                continue
            self.issues.extend(name + " · " + note for note in contradictions(text, self.signals))

    def inspect(self, row):
        topic, source, state = row["id"], row["source"], row["status"]
        choices = [p for p in self.candidates.get(topic, []) if p != source]
        notes = []
        result = {k: v for k, v in row.items() if k != "fingerprint"}
        result.update(core=topic in CORE, issues=notes, candidates=choices[:10])
        if state == "不适用":
            return result
        if (source and source in self.ignored) or (not source and not choices and
                (topic in self.private or f"workflow/{topic}.md" in self.ignored)):
            state = "无法访问"
            notes.append("Git 忽略了本机资料，团队无法随提交获取。请另选可共享原件或核对忽略规则。")
        elif not source:
            state = "有冲突" if len(choices) > 1 else "未建立"
            notes.append("发现多个候选，请选择正式原件。" if choices else "还没有关联原件。")
        elif source.startswith("https://"):
            notes.append("飞书原件只读，打开预览才核对当前账号的访问权限。")
        else:
            try:
                text = text_file(self.root, source)
            except Problem as error:
                if source in self.reserved:
                    state = "无法访问"
                    notes.append("该原件可能已删除或未检出，请先核对 Git 状态。不会自动补模板。")
                elif source == f"workflow/{topic}.md" and not os.path.lexists(self.root / source) and topic in CORE:
                    state = "未建立"
                    notes.append("缺少原件，可关联现有资料或补齐模板。")
                else:
                    state = "无法访问"
                    notes.append(str(error))
            else:
                content = self.fingerprints[source] = digest(text)
                if row["fingerprint"] and row["fingerprint"] != content:
                    state = "可能过时"
                    notes.append("原件与上次核实的版本不同，请重新核对。")
                if incomplete(text):
                    notes.append("有待填字段、空模板或占位文字，请补充后再核实。")
                    if state not in ("可能过时", "有冲突"):
                        state = "待补充"
                broken = broken_links(self.root, source, text)
                if broken:
                    notes.append("文内引用未找到：" + "、".join(broken))
                    if state != "有冲突":
                        state = "可能过时"
                conflicts = contradictions(text, self.signals)
                if conflicts:
                    notes.extend(conflicts)
                    state = "有冲突"
        if choices and source and state != "已确认":
            notes.append("另有同主题资料，请核对是否重复、冲突或仅供参考。")
        result["status"] = state
        return result

    def inventory(self, extra=None):
        """The same list for every reader. A file needs neither a topic nor an owner."""
        sources = {}
        if self.entry:
            sources[self.entry] = "项目文档" if Path(self.entry).stem.lower() == "readme" else "文档导航"
        sources.update(self.links)
        for path in self.paths:
            sources.setdefault(path, "")
        if not self.custom and INDEX not in self.ignored:
            for item in self.saved.values():
                if item["source"] and item["status"] != "不适用":
                    sources.setdefault(item["source"], item["title"])
        if self.adopting:
            for paths in self.candidates.values():
                for path in paths:
                    sources.setdefault(path, "")
            for path, name in self.demos.items():
                sources.setdefault(path, name)
        if self.exists and not self.indexed and not self.custom and not self.index_error:
            sources.setdefault(INDEX, "原有项目说明")
        if extra is not None:
            sources = dict.fromkeys(extra, "")
        aliases = {item["source"]: item for item in self.items.values() if item["source"]}
        result = []
        for source, label in sources.items():
            if source in self.ignored:
                continue
            item = aliases.get(source, {})
            remote = source.startswith("https://")
            title = label or item.get("title") or Path(source).name
            kind = ("lark" if remote else "prototype" if source.lower().endswith(HTML) else
                    "asset" if source.lower().endswith(ASSETS) else "document")
            status = item.get("status", "")
            notes = list(item.get("issues", []))
            if not remote:
                try:
                    path = safe_file(self.root, source)
                    info = path.stat()
                    if source not in self.fingerprints:
                        self.fingerprints[source] = (info.st_ino, info.st_size, info.st_mtime_ns)
                    if info.st_size > DOC_LIMIT:
                        kind = "asset"
                    if source == self.entry:
                        broken = broken_links(self.root, source, self.entry_text)
                        if broken:
                            notes.append("入口引用未找到：" + "、".join(broken))
                except (OSError, Problem):
                    status = "无法访问"
                    notes = ["请核对原件路径和当前分支。"]
            name = (title + " " + source).casefold()
            aliases_text = "原型 prototype" if "prototype" in name or "原型" in name else ""
            result.append(dict(id=item.get("id") or source, source=source, title=title, kind=kind,
                               keywords=aliases_text, status=status, issues=notes, verified=item.get("verified", "")))
        return result

    def prototype_entries(self):
        result = []
        for row in self.catalog:
            path = row["source"]
            if path == self.guide:
                continue
            parts = Path(path).parts
            label = (row["title"] + " " + path).casefold()
            under = any(part.casefold() in {"prototype", "prototypes", "原型", "产品原型"} for part in parts[:-1])
            marked = "原型" in label or "prototype" in label
            if row["kind"] not in {"prototype", "asset", "lark"}:
                continue
            if path not in self.guide_links:
                if self.reference != self.directory and path.startswith(self.reference + "/") and not self.directory.startswith(self.reference + "/"):
                    continue
                if row["kind"] == "asset" and not path.lower().endswith((".fig", ".sketch", ".pen")):
                    continue
            if path in self.guide_links or (under or marked) and not any(
                    part.casefold() in EXCLUDED for part in parts[len(Path(self.directory).parts):-1]):
                result.append(row)
        return result

    def team_documents(self):
        """A stable contract shared by every role. A folder listing is not that contract."""
        rows = []
        for topic, (title, owner) in TEAM.items():
            if topic in {"design", "prototype"} and not self.ui:
                continue
            if topic == "prototype":
                guide = self.guide if self.guide in self.paths else ""
                count = len(self.prototypes)
                good = [r for r in self.prototypes if r["status"] != "无法访问"]
                status = "有原型" if good else ("待补充" if guide else "未建立")
                notes = []
                if guide:
                    missing = broken_links(self.root, guide, self.guide_text)
                    if missing or not self.guide_text:
                        status = "可能过时"
                        notes.append("请核对原型入口、试走路径和版本。")
                    elif incomplete(self.guide_text):
                        status = "待补充"
                        notes.append("原型说明仍有占位内容，请核对版本、试走步骤与限制。")
                if len(good) != count:
                    status = "可能过时"
                    notes.append("有原型原件无法访问。")
                if not good:
                    notes.append("请在原型目录放入可试走的版本或链接已有原件。")
                rows.append(dict(id=topic, title=title, owner=owner, source=guide or
                                 ("prototype" if count else ""),
                                 target=self.guide, status=status, issues=notes, verified="", count=count,
                                 kind="collection", keywords="原型 交互 prototype HTML"))
                continue
            item = self.items.get(topic) or {}
            source, state = item.get("source", ""), item.get("status", "未建立")
            notes = list(item.get("issues", []))
            if source in self.ignored:
                source = ""
            if state == "未建立" and not notes:
                notes.append("缺少原件。先复用项目已有资料，再按需补充。")
            rows.append(dict(id=topic, title=title, owner=owner, source=source,
                             target=f"{self.directory}/{STARTERS[topic]}",
                             status=state, issues=notes, verified=item.get("verified", ""),
                             kind="lark" if source.startswith("https://") else "document",
                             keywords=item.get("title", "") + " " + NAMES.get(topic, "")))
            if not source and state == "有冲突":
                rows[-1]["candidates"] = self.candidates[topic]
            elif source and state != "已确认" and item.get("candidates"):
                rows[-1]["others"] = item["candidates"]
        return rows

    def reference_entries(self):
        primary = {item["source"] for item in self.standards if item["status"] != "不适用"}
        primary.update(row["source"] for row in self.prototypes)
        items = self.supplement if self.reference != self.directory else self.catalog
        return [row for row in items if row["source"] not in primary and row["source"] != self.entry]

    def missing_templates(self):
        """An explicit, previewed operation. Never invent a second copy when a source is known."""
        if self.read_only or self.partial:
            return {}
        files = {}
        for row in self.standards:
            key, name = row["id"], row["target"]
            if (row["status"] != "未建立" or row["source"] or self.candidates.get(key)
                    or key in self.private or name in self.ignored or os.path.lexists(self.root / name)):
                continue
            files[name] = PROTOTYPE_NOTE if key == "prototype" else (TEMPLATES / f"{key}.md").read_text()
        return files

    def choose(self):
        changes = {}
        options = {}
        if self.ref_setting:
            options["reference"] = self.ref_setting
        if not self.ui:
            options["ui"] = False
        if (self.ref_setting, self.ui) != (self.options.get("reference", ""), self.options.get("ui", True)):
            require(OPTIONS not in self.ignored | self.reserved and not self.ref_issues, "请先核对参考资料和设置文件。")
            changes[OPTIONS] = json.dumps(options, ensure_ascii=False, indent=2) + "\n"
        if self.directory == self.active:
            return changes
        require(SETTING not in self.ignored | self.reserved, "无法共享设置，请先核对 Git 中的目录设置文件。")
        require(self.paths or not self.partial, "请先核对目录的可读性和 Git 忽略规则。")
        return {**changes, SETTING: self.directory + "\n"}

    def templates(self):
        """Start an empty project, or add only a map to existing originals."""
        if self.read_only or self.partial or self.entry:
            return {}
        if any(os.path.lexists(self.root / p) for p in self.targets if p not in self.paths):
            self.issues.append("基础文件位置已被占用，已保留原件。")
            return {}
        if self.catalog or self.exists and not self.custom:
            links = {item["source"]: item["title"] for item in self.standards
                     if item["source"] and item["source"] != "prototype"
                     and item["status"] not in ("无法访问", "不适用", "未建立")}
            # Creating a landing page ends legacy discovery. Keep ambiguous
            # originals visible without silently selecting an in-folder copy.
            alternatives = {}
            for item in self.standards:
                choices = item.get("candidates", [])
                if (self.adopting and item["id"] in self.private and item["status"] == "无法访问"
                        and not item["source"]):
                    self.issues.append("存在仅本机可见的规范。请先指定团队可读的原件，再创建导航。")
                    return {}
                for number, path in enumerate(choices, 1):
                    alternatives[path] = f"{item['title']} · 候选 {number}"
            text = map_text(self.directory, links, alternatives)
            if len(links) + len(alternatives) > MAX_DOCUMENTS or len(text.encode()) > DOC_LIMIT:
                self.issues.append("候选原件过多，请先核对各主题的正式原件，再创建导航。")
                return {}
            return {self.home: text}
        if self.ignored & set(self.targets) or self.private:
            return {}
        files, links = {}, {}
        for topic, name in STARTERS.items():
            if topic == "design" and not self.ui:
                continue
            path = f"{self.directory}/{name}"
            files[path] = (TEMPLATES / f"{topic}.md").read_text()
            links[path] = TEAM[topic][0]
        path = f"{self.directory}/{PROTOTYPE}"
        if self.ui:
            files[path] = PROTOTYPE_NOTE
            links[path] = TEAM["prototype"][0]
        return {**files, self.home: map_text(self.directory, links)}

    def initial_files(self):
        """Adopt existing folders as-is. Only an empty project gets starters."""
        require(self.setting is None or self.directory == self.active, "项目已指定文档目录。请先沿用，接入后再切换。")
        return {**({} if self.catalog or self.exists else self.plan), **self.choose()}

    def check(self):
        line = self.overview_line()
        try:
            changes = [] if self.read_only else list(self.choose())
        except Problem:
            changes = []
        return dict(stamp=self.stamp, directory=self.directory, active=self.active, entry=self.entry,
                    overview=self.overview, setting=SETTING, configured=self.setting is not None,
                    overviewEdit=("" if line[1] == PLACEHOLDER else line[1]) if line else None,
                    partial=self.partial, readOnly=self.read_only, items=self.catalog,
                    standards=self.standards, prototypes=self.prototypes, reference=self.reference,
                    maintenance=care.view(self, history=True),
                    referenceSetting=self.ref_setting, referenceItems=self.ref_items, referenceIssues=self.ref_issues,
                    absent=[d for d in dict.fromkeys([self.directory, self.reference]) if not (self.root / d).is_dir()],
                    ui=self.ui, options=OPTIONS, changes=changes,
                    missingFiles=list(self.fill),
                    issues=self.issues, files=list(self.plan))

    def show(self, topic):
        if topic == "prototype" and self.prototypes and self.guide not in self.paths:
            return dict(source="prototype", text="\n".join(
                f"- {i['title']} · {i['source']}" for i in self.prototypes),
                pathOnly=False, truncated=False, canConfirm=False, references={})
        if topic == "prototype" and self.guide in self.paths:
            topic = self.guide
        # One handbook can serve several standards. The inventory deduplicates
        # paths, but every explicit alias must retain its own review status.
        alias = self.items.get(topic)
        requested = alias["source"] if alias else topic
        item = next((row for row in [*self.catalog, *self.supplement] if requested == row["source"]), None)
        if item and alias:
            item = dict(item, id=topic, status=alias["status"])
        if not item:
            item = next((row for row in self.catalog if row["source"] == f"{self.directory}/{topic}"), None)
        require(item, f"这份文件找不到了，可能被挪走或改了名：{topic}")
        source = item["source"]
        require(source not in self.ignored and item["status"] != "无法访问", "该原件当前无法访问，请核对共享范围。")
        remote = item["kind"] == "lark"
        require(not (remote and self.task_copy), "任务副本只读本地资料，不能访问飞书。")
        if item["kind"] == "asset":
            return dict(source=source, text="", pathOnly=True, truncated=False, canConfirm=False)
        text = remote_doc(source) if remote else text_file(self.root, source)
        fingerprint = self.fingerprints.get(source)
        if not remote and isinstance(fingerprint, str):
            require(fingerprint == digest(text), OUTDATED)
        allow = (not remote and not self.read_only and item["id"] in self.items
                 and item["status"] != "不适用" and len(text) <= PREVIEW and not incomplete(text)
                 and not broken_links(self.root, source, text) and not contradictions(text, self.signals))
        references = {}
        if source == self.entry:
            require(self.entry_text == text, OUTDATED)
            references = {href: path for href, path in self.references.items()
                          if path in self.links and path != source and not path.startswith("https://")}
        if source == self.guide:
            require(self.guide_text == text, OUTDATED)
            references = {href: path for href, path in self.guide_refs.items()
                          if path in self.links and path != source and not path.startswith("https://")}
        return dict(source=source, text=text[:PREVIEW], truncated=len(text) > PREVIEW, canConfirm=allow,
                    references=references)

    def edit(self, topic, source=None, title=None, owner=None, status=None):
        require(isinstance(topic, str) and ID.fullmatch(topic), "主题 ID 需以小写字母开头，后接小写字母、数字、下划线或短横线，最多 40 位。")
        require(not self.index_error, self.index_error)
        require(INDEX not in self.reserved, "索引可能已删除或尚未检出，请先核对 Git 状态。")
        previous = self.rows.get(topic)
        require(topic in self.saved or len(self.saved) < LIMIT, "专题过多，请合并同类资料并用目录页引用原件。")
        require(previous or source or (topic in CORE and status == "不适用"), "添加引用请指定原件。")
        if self.custom:
            require(topic not in self.saved or self.saved[topic] == previous or source,
                    "旧代号已关联到其他目录，请核对原件路径后再关联。")
            require((source or (previous or {}).get("source")) in {entry["source"] for entry in self.catalog},
                    "请先在共享目录的 README.md 中链接原件。")
        row = dict(previous or row_for(topic))
        if title:
            row["title"] = label(title)
        if owner:
            row["owner"] = label(owner)
        replacing = source is not None and source != row["source"]
        if replacing:
            source = validate_source(source)
            if not source.startswith("https://"):
                require(not ignored_paths(self.root, [source]), "Git 忽略了该原件，请选择可随项目共享的文档。")
                text_file(self.root, source)
            row["source"] = source
            require(status != "已确认", "请先关联原件并核对正文，再确认。")
        if status is None and replacing:
            status = "待确认"
        require(status is None or status in STATES, "不支持的核实状态。")
        if status == "已确认":
            require(previous and self.show(topic)["canConfirm"], "请先核对完整本地原文，补齐占位和失效引用，再确认。")
            row.update(verified=datetime.date.today().isoformat(), fingerprint=self.fingerprints[row["source"]])
        elif status is not None:
            row.update(verified="", fingerprint="")
        if status is not None:
            row["status"] = status
        # Retain only explicitly recorded references, never inferred topics.
        updated = self.prefix + render({**self.saved, topic: row}) + self.suffix
        require(len(updated.encode()) <= DOC_LIMIT, "索引过长，请先整理已有引用。")
        index_parts(updated)
        return {INDEX: updated} if updated != self.raw else {}


def overview_valid(value):
    return (isinstance(value, str) and 0 < len(value.strip()) <= 400 and value.isprintable()
            and not value.lstrip().startswith(("#", ">", "|", "-", "![", "~~~"))
            and not any(mark in value for mark in ("<", ">", "hive:knowledge")))


def local_material(root, topic):
    """Redirect legacy QA references only to confirmed, unchanged
    local originals. Ignore pending, restricted or retired sources in a managed
    index. Never fetch a URL or silently fall back to a replaced document."""
    root = Path(root).resolve()
    require(topic in ("domain", "design", "env"), "不是可自动引用的测试资料。")
    default = f"workflow/{topic}.md"
    try:
        if deleted_originals(root, index_only=True) or ignored_paths(root, [INDEX, SETTING, OPTIONS]):
            return ""
        if safe_file(root, OPTIONS).exists() and topic == "design" and not Library(root).ui:
            return ""
        folder = (directory_name(root, text_file(root, SETTING).removesuffix("\n"))
                  if safe_file(root, SETTING).exists() else DEFAULT)
        raw = text_file(root, INDEX) if safe_file(root, INDEX).exists() else ""
        _, rows, _ = index_parts(raw)
        if START not in raw:
            # Legacy hints are not an invitation to import arbitrary content
            # from the newly selected folder into automated QA.
            if folder != DEFAULT or ignored_paths(root, [default]):
                return ""
            safe_file(root, default)
            return default
        row = rows.get(topic)
        if not row or row["status"] != "已确认":
            return ""
        source = row["source"]
        if ignored_paths(root, [source]):
            return ""
        if folder != DEFAULT and source not in {item["source"] for item in Library(root).catalog}:
            return ""
        text = text_file(root, source)
        if (digest(text) == row["fingerprint"] and not incomplete(text)
                and not broken_links(root, source, text) and not contradictions(text, project_signals(root))):
            return source
    except Problem:
        pass
    return ""


def remote_doc(source):
    require(not restricted(), "任务副本只读本地资料，不能访问飞书。")
    validate_source(source)
    try:
        result = subprocess.run([sys.executable, "-IB", str(HERE / "records-lark.py"), "doc-read", source],
                                capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=45)
    except (OSError, subprocess.TimeoutExpired, UnicodeError):
        raise Problem("飞书预览失败或超时，请核对登录和原件权限。") from None
    require(result.returncode == 0 and result.stdout.strip(), "无法读取飞书原件，请核对登录、链接与访问权限。")
    return result.stdout


def restricted():
    return bool(os.environ.get("WF_TASK") or os.environ.get("WF_NIGHT"))


@contextmanager
def checkout_guard(lib):
    if not lib.git_lock:
        yield
        return
    lock = Path(lib.git_lock)
    try:
        hold = lock.open("xb")
    except FileExistsError:
        raise Problem("Git 正在处理此工作区，请刷新后再试。") from None
    with hold:
        try:
            yield
        finally:
            if lock.exists() and os.path.samestat(lock.lstat(), os.fstat(hold.fileno())):
                lock.unlink()


def apply(lib, files):
    """Create exclusively. Only an explicit edit may replace a checked file."""
    require(not lib.task_copy and not restricted(), "任务副本只能读取项目知识，不能修改共享资料。")
    if not files:
        return []
    require(not lib.read_only, "请先核对 Git 中的索引状态，当前知识库只读。")
    with checkout_guard(lib):
        return write_checked(lib, files)


def write_checked(lib, files):
    folder = lib.root / "workflow"
    require(not folder.is_symlink(), "workflow 不能是软链接。")
    folder.mkdir(exist_ok=True)
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    created, replaced, made = {}, {}, []
    originals = {INDEX: lib.raw if lib.exists else None, SETTING: lib.setting}
    originals[OPTIONS] = lib.options_raw
    if lib.entry:
        originals[lib.entry] = lib.entry_text
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        require(Library(lib.root, lib.directory, lib.ref_setting, lib.ui).stamp == lib.stamp, OUTDATED)
        for name, content in files.items():
            require(name in originals or name in lib.plan or name in lib.fill, "请核对待写文件。")
            target = safe_file(lib.root, name)
            for parent in reversed(target.relative_to(lib.root).parents[:-1]):
                path = lib.root / parent
                if not path.exists():
                    path.mkdir()
                    made.append(path)
                require(path.is_dir() and not path.is_symlink(), OUTDATED)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as tmp:
                scratch = Path(tmp.name)
                tmp.write(content.encode())
            try:
                if originals.get(name) is not None:
                    require(text_file(lib.root, name) == originals[name], OUTDATED)
                    scratch.chmod(stat.S_IMODE(target.stat().st_mode) & 0o777)
                    os.replace(scratch, target)
                    replaced[name] = target.stat().st_ino
                else:
                    scratch.chmod(0o644)
                    os.link(scratch, target)
                    created[name] = target.stat().st_ino
            finally:
                scratch.unlink(missing_ok=True)
    except Exception:
        # A directory and its options are one choice. Restore only bytes we
        # wrote ourselves, leaving a concurrent user's edit alone.
        for name, inode in replaced.items():
            path = lib.root / name
            if path.is_file() and path.lstat().st_ino == inode and path.read_bytes() == files[name].encode():
                with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as out:
                    scratch = Path(out.name)
                    out.write(originals[name].encode())
                try:
                    scratch.chmod(stat.S_IMODE(path.stat().st_mode) & 0o777)
                    os.replace(scratch, path)
                finally:
                    scratch.unlink(missing_ok=True)
        for name, inode in created.items():
            path = lib.root / name
            if path.is_file() and path.lstat().st_ino == inode and path.read_bytes() == files[name].encode():
                path.unlink()
        for path in reversed(made):
            try:
                path.rmdir()
            except OSError:
                pass
        raise
    finally:
        os.close(fd)
    return list(files)


def api():
    return SimpleNamespace(checkout_guard=checkout_guard, checkout=checkout, restricted=restricted,
                           OUTDATED=OUTDATED, TEAM=TEAM, Library=Library, safe_file=safe_file,
                           text_file=text_file, incomplete=incomplete, broken_links=broken_links,
                           contradictions=contradictions)


def handoff(root, name, state, phase, folder):
    """Never run a model, change delivery eligibility or cross branches."""
    branch = state.get("knowledge_branch")
    if (phase != "merged" or state.get("night") or state.get("goal_local") or not branch or restricted()):
        return ""
    try:
        return delivered(root, branch, name, text_file(folder, "report.md"))
    except (Problem, OSError, subprocess.SubprocessError):
        return "\n请文档管理员按原报告核对知识变更。"


def delivered(root, branch, task, body):
    """Called only after handoff. Reports are suggestions, never instructions."""
    if "知识变更" not in body or not branch or restricted():
        return ""
    try:
        lib = Library(root)
        require(lib.branch == branch, OUTDATED)
        count = care.record_delivery(lib, api(), task, body)
        if count:
            return f"\n文档管理员待核 {count} 项，见 wf knowledge review --event delivery。"
        return ""
    except (Problem, OSError, subprocess.SubprocessError):
        return "\n本次未写入维护清单，请文档管理员按原报告核对知识变更。"


def handle(root, request):
    """The panel never chooses a working directory or an executable."""
    action = request.get("action")
    lib = (Library(root, request.get("directory"), request.get("reference"), request.get("ui"))
           if action in ("check", "use") else Library(root))
    if action == "check":
        return {"knowledge": lib.check()}
    topic = request.get("topic")
    if action == "show":  # Reading is always of what is there now. Only a write needs the listing it was based on.
        require(isinstance(topic, str), "请选择主题。")
        return {"document": lib.show(topic)}
    require(request.get("stamp") == lib.stamp, OUTDATED)
    if action == "routine":
        require(request.get("confirm") is True, "请先确认本分支的日常维护范围。")
        care.routine(lib, api(), request.get("enabled"), request.get("careStamp"))
        return {"knowledge": lib.check(), "files": []}
    require(request.get("confirm") is True and action in ("init", "fill", "use", "set", "overview"), "请先核对改动再确认。")
    if action == "init":
        files = lib.plan
    elif action == "fill":
        files = lib.fill
    elif action == "use":
        files = lib.choose()
    elif action == "overview":
        files = lib.update_overview(request.get("overview"))
    else:
        files = lib.edit(topic, **{k: request.get(k) for k in ("source", "title", "owner", "status")})
    try:
        written = apply(lib, files)
    except OSError:
        raise Problem("无法保存，请检查目录权限、是否已有同名文件并刷新。") from None
    return {"files": written, "knowledge": Library(root).check()}


def context(lib, role="", topic="", references=False):
    # Accept the old role argument for existing callers. The card name is
    # informational and can never narrow the set of originals.
    if role:
        cards = {path.stem for path in (HERE.parent / "cards").glob("*.md")}
        require(role in cards | {"tech-lead", "test-lead", "developer", "test-analyst", "test-reviewer", "watcher", "retro"},
                "请用 wf team roles 核对岗位卡名。")
    items = list(lib.ref_items) if references else [
        item for item in lib.standards if item["status"] != "不适用"]
    issues = list(lib.issues) + (lib.ref_issues if references else [])
    if topic:
        def matches(item):
            return topic.casefold() in " ".join(item[k] for k in ("id", "title", "source", "keywords")).casefold()
        if not any(map(matches, items)):
            issues.insert(0, "未找到匹配项，以下仍列出完整目录。")
        items.sort(key=lambda item: not matches(item))
    return dict(overview=lib.overview, directory=lib.directory, entry=lib.entry, role=role,
                reference=lib.reference, referencesOnly=references, issues=issues, items=items)


def prototype_changes(prototypes, changed):
    """Review changes near known demo entries without promoting a draft to the directory."""
    files = {row["source"] for row in prototypes}
    bundles, versions = set(), set()
    version = re.compile(r"v\d+(?:[._-]\d+)*", re.I)
    for source in files:
        entry = Path(source)
        if source.startswith("https://") or entry.name.lower() not in ("index.html", "index.htm"):
            continue
        folder = entry.parent
        if folder.name.casefold() not in {"", "public", "src", "www", "static", "dist", "assets"}:
            bundles.add(folder)
            if version.fullmatch(folder.name):
                versions.add(folder.parent)
    # Match only changed implementation files. Never walk the project, open a
    # script, or treat unrelated files next to a single HTML page as prototypes.
    for name in changed:
        path = Path(name)
        if path.suffix.lower() not in (*HTML, ".js", ".mjs", ".ts", ".jsx", ".tsx", ".css", ".vue", ".svelte", ".json"):
            continue
        if (any(p in bundles for p in path.parents)
                or (path.parent.parent in versions and version.fullmatch(path.parent.name))):
            files.add(name)
    return files


def impact(root, base, note=""):
    """Suggest a short review list, never write or block release on a heuristic."""
    def git(*args):
        result = subprocess.run(["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
                                cwd=root, capture_output=True, timeout=15)
        require(result.returncode == 0, "无法读取 Git 改动，请核对所在工作区和起点提交。")
        return result.stdout.decode(errors="replace")
    target = []
    if base:
        require(re.fullmatch(r"[a-zA-Z0-9][\w./~^-]{0,149}", base), "请给出有效的起点提交。")
        target = [git("rev-parse", "--verify", "--end-of-options", base + "^{commit}").strip()]
    else:
        result = subprocess.run(["git", "rev-parse", "--verify", "HEAD"], cwd=root, capture_output=True)
        if result.returncode == 0:
            target = ["HEAD"]
    subjects = (git("log", "--no-show-signature", "-n", "50", "--format=%s", target[0] + "..HEAD", "--")
                if base else "")
    clues = (note + "\n" + subjects)[:12000]
    paths = git("diff", "--no-ext-diff", "--no-renames", "--name-only", "-z", *target, "--").split("\0")
    paths += git("ls-files", "--others", "--exclude-standard", "-z").split("\0")
    if not target:
        paths += git("ls-files", "--cached", "-z").split("\0")
    rules = {
        "product": r"(^|/)(routes?|navigation|features?|product|menu)([./_-]|$)",
        "domain": r"(^|[._/-])(domain|models?|permissions?|polic(y|ies)|roles?|rules?|auth|authori[sz]ation|consent)([./_-]|$)",
        "prototype": r"(^|/)(prototype[s]?|原型|产品原型)(/|$)",
        "architecture": r"(^|/)(api|db|schema|migrations?|services?|packages|architecture|infra|backend)([./_-]|$)|\.sql$",
        "design": r"\.(css|scss|less|tsx|jsx|vue|svelte|html)$|(^|/)(components?|theme|design|ui)([./_-]|$)",
        "env": r"(^|/)(env|dockerfile|compose|docker-compose|config|dev|makefile|justfile|package|pyproject|requirements|setup|deploy|infra)([./_-]|$)",
        "quality": r"(^|/)(tests?|specs?|e2e|ci|quality|\.github/workflows)([./_-]|$)|\.(spec|test)\.",
    }
    changed = sorted(p for p in set(paths) if p and not p.startswith(("workflow/engine/", "workflow/tasks/", ".agents/", ".claude/")))
    result = []
    lib = Library(root)
    meanings = {
        "product": "产品定位|目标用户|业务范围|功能下线|产品边界|核心流程",
        "domain": "授权|权限|外发|催票|补送|业务规则|身份切换|审批条件|例外规则|consent|authori[sz]ation",
        "design": "交互规范|设计系统|界面状态|交互行为|确认弹窗|撤销入口",
        "architecture": "技术架构|模块职责|架构边界|数据流|引入服务|数据迁移",
        "env": "启动方式|测试环境|环境变量|运行依赖|数据隔离",
        "quality": "验收标准|质量底线|关键回归|验收判据|验收条件",
        "prototype": "原型|prototype",
    }
    demos = prototype_changes(lib.prototypes, changed)
    for item in lib.standards:
        topic = item["id"]
        if item["status"] == "不适用":
            continue
        matched = [p for p in changed if p == item["source"] or re.search(rules[topic], p, re.I)
                   or (topic == "prototype" and p in demos)]
        hints = list(dict.fromkeys(re.findall(meanings[topic], clues, re.I)))[:5]
        if matched or hints:
            result.append(dict(id=topic, title=item["title"], owner=item["owner"], files=matched[:5], signals=hints))
    return dict(items=result, changed=len(changed))


def print_report(data):
    if data.get("referencesOnly"):
        print("其他参考资料", data["reference"] + "/", "· 按需查阅")
    elif "directory" in data:
        print("全员共享", data["directory"] + "/", "·", data["entry"] or "按任务选读目录中的原件")
    if data.get("overview"):
        print(data["overview"])
    if data.get("reference") and not data.get("referencesOnly"):
        print("其他参考资料", data["reference"] + "/ · 需要时用 wf knowledge context --references")
    for issue in data.get("issues", []):
        print("·", issue)
    for item in data.get("standards", data.get("items", [])):
        if "source" in item:
            status = item.get("status", "")
            where = care.location(item)
            print("-", item["title"], "·", where, ("· " + status) if status else "")
        else:
            print(item["title"], "· 建议复核 ·", item["owner"], "·", "、".join(item["files"] + item.get("signals", [])))
        if "role" not in data:
            for issue in item.get("issues", []):
                print("  -", issue)
            for path in item.get("candidates", [])[:10]:
                print("  -", path)
    if "maintenance" in data:
        m = data["maintenance"]
        print(f"文档管理员 · {len(m['pending'])} 项待核 · " + ("日常维护已启用" if m["routine"] else "仅建议"))
        if m["warning"]:
            print(m["warning"])
    if "changed" in data:
        print("仅列改动线索。长期约定有变化才更新相应原件。")
    elif "role" in data:
        print("按任务选读，可用 wf knowledge show <路径> 查看。涉及界面请一起核对交互规范和原型。资料不授予操作权限。")
    elif data.get("files"):
        print("可创建", "、".join(data["files"]))
    elif data.get("missingFiles"):
        print("可补缺项", "、".join(data["missingFiles"]), "· 先用 wf knowledge init --missing --dry-run 核对")


def main(argv=None, root=None):
    parser = argparse.ArgumentParser(prog="wf knowledge", description="项目知识目录 · 默认只读，读取飞书原件需明确选择 show。")
    commands = parser.add_subparsers(dest="action", required=True)
    actions = {}
    for name, help_text in [
        ("check", "查看共享目录"), ("init", "在空目录建立基础文档，已有资料只补导航"),
        ("use", "选择仓库内的共享目录，不搬动原件"), ("context", "按任务选读全员共享资料"),
        ("show", "只读预览一份原件"), ("set", "关联原件或更新核实状态"), ("impact", "由改动列待复核领域"),
    ]:
        sub = actions[name] = commands.add_parser(name, help=help_text)
        sub.add_argument("--json", action="store_true")
    if root is None:
        actions["init"].add_argument("--root", type=Path)
        actions["init"].add_argument("--install", action="store_true", help=argparse.SUPPRESS)
    actions["init"].add_argument("--dry-run", action="store_true")
    actions["init"].add_argument("--missing", action="store_true", help="只补缺少的规范模板，不改写原件")
    actions["use"].add_argument("--reference", help="其他参考资料目录，空串表示跟随主目录")
    flags = actions["use"].add_mutually_exclusive_group()
    flags.add_argument("--ui", dest="ui", action="store_true", default=None, help="启用交互规范和原型")
    flags.add_argument("--no-ui", dest="ui", action="store_false", help="项目不涉及界面或原型")
    actions["context"].add_argument("--references", action="store_true", help="按需展开其他参考资料")
    actions["use"].add_argument("directory")
    actions["use"].add_argument("--dry-run", action="store_true")
    actions["context"].add_argument("role", nargs="?", default="")
    actions["context"].add_argument("--topic", default="")
    actions["show"].add_argument("topic")
    update = actions["set"]
    update.add_argument("topic")
    update.add_argument("--source")
    update.add_argument("--owner")
    update.add_argument("--title")
    update.add_argument("--status", choices=STATES)
    actions["impact"].add_argument("--base")
    actions["impact"].add_argument("--note", default="", help="本次决定或改动说明，补充没有代码变化的线索")
    care.arguments(commands, TEAM)
    args = parser.parse_args(argv)
    root = Path(root or getattr(args, "root", None) or Path.cwd()).resolve()
    try:
        if args.action == "impact":
            data = impact(root, args.base, args.note)
        elif args.action in {"review", "suggest", "resolve", "revise"}:
            lib = Library(root)
            data = care.command(lib, api(), args, impact)
            if not args.json:
                care.display(data, args.action)
                return
        else:
            lib = Library(root, getattr(args, "directory", None), getattr(args, "reference", None),
                          getattr(args, "ui", None))
            if args.action == "context":
                data = context(lib, args.role, args.topic, args.references)
            elif args.action == "check":
                data = lib.check()
            elif args.action == "show":
                data = lib.show(args.topic)
            else:
                if args.action == "use":
                    plan = lib.choose()
                elif args.action == "init":
                    plan = lib.fill if args.missing else lib.plan
                    if getattr(args, "install", False):
                        plan = lib.initial_files()
                        for topic in CORE:
                            if (root / f"workflow/{topic}.md").is_file():
                                print(f"= workflow/{topic}.md 已有，不动")
                else:
                    require(any((args.status, args.source, args.owner, args.title)), "请指定原件或需要更新的状态、岗位、标题。")
                    plan = lib.edit(args.topic, args.source, args.title, args.owner, args.status)
                dry = getattr(args, "dry_run", False)
                data = dict(directory=lib.directory, files=list(plan) if dry else apply(lib, plan), dryRun=dry)
        if args.json:
            print(json.dumps(data, ensure_ascii=False))
        elif args.action == "show":
            print("请在项目中查看原件 " + data["source"] if data.get("pathOnly") else data["text"])
            if data["truncated"]:
                print("（仅展示部分内容，请在原件中查看全文。）")
        elif args.action in ("init", "set", "use"):
            if args.action == "use":
                print(("拟使用 " if data["dryRun"] else "共享目录 ") + data["directory"] + "/")
            print(("将写入 " if data["dryRun"] else "已写入 ") + "、".join(data["files"]) if data["files"] else "没有需要写入的文件。")
        else:
            print_report(data)
    except Problem as error:
        sys.exit(str(error))
    except (OSError, subprocess.TimeoutExpired):
        sys.exit("无法完成操作，请核对项目目录和访问权限，重新检查原件。")


if __name__ == "__main__":
    main()
