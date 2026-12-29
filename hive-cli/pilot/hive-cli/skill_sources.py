"""Read installed user Skills and the shared, pinned recommendation list.

Only an explicit load of a pick uses the network. Neither the project nor the
panel supplies a path, URL, revision or expected file digest.
"""
from concurrent.futures import ThreadPoolExecutor
import hashlib
from http.client import HTTPException
import json
import os
from pathlib import Path
import re
import stat
from urllib.request import HTTPRedirectHandler, Request, build_opener

from template.workflow.engine.tools.role_skills import Refused, require, validate

PICKS = Path(__file__).resolve().parents[1] / "orca-team/duty/skill_picks.json"
ENTRY = "SKILL.md"
MAX_ENTRY = 128 * 1024
MAX_PACKAGE = 512 * 1024
SCRIPT = re.compile(r"\.(sh|bash|zsh|py|js|mjs|cjs|ts|rb|pl|php|ps1)$", re.I)
PART = re.compile(r"[a-zA-Z0-9_][a-zA-Z0-9_.-]{0,79}")
RESERVED = {"hive", "wf", "qa-inc"}
UNKNOWN = "Skill 已变更或不存在，请重新打开设置。"
INVALID = "推荐清单无法核实，请检查 Hive CLI 安装。"
TOO_LARGE = "推荐 Skill 文件过大，未添加。"


def _catalog():
    """Validate all package paths before making even the first request."""
    try:
        require(PICKS.resolve() == PICKS and PICKS.is_file(), INVALID)
        data = json.loads(PICKS.read_bytes())
        result = {}
        for item in data["picks"]:
            source = data["sources"][item["source"]]
            name, repo, commit = item["name"], source["repo"], source["commit"]
            files, folder = item["files"], item["path"]
            require(re.fullmatch(r"[a-z0-9][a-z0-9-]{0,63}", name) and name not in result, INVALID)
            require(len(repo.split("/")) == 2 and re.fullmatch("[a-f0-9]{40}", commit), INVALID)
            require(isinstance(files, dict) and ENTRY in files and len(files) <= 100, INVALID)
            require(len(set(map(str.casefold, files))) == len(files), INVALID)
            for path in (repo, folder, *files):
                segments = path.split("/")
                require(len(segments) <= 6 and all(PART.fullmatch(s) for s in segments), INVALID)
            require(all(re.fullmatch("[a-f0-9]{64}", h) for h in files.values()), INVALID)
            row = dict(id="pick:" + name, name=name, source="pick", title=item["title"],
                       description=item["about"], origin=source["name"], repo=repo, commit=commit,
                       files=len(files), scripts=sum(bool(SCRIPT.search(file)) for file in files))
            result[name] = (row, folder, files)
        return result
    except (OSError, RuntimeError, ValueError, TypeError, KeyError, AttributeError):
        raise Refused(INVALID) from None


def picks():
    return [row for row, _, _ in _catalog().values()]


def _document(data):
    """Read two header fields as plain text. Never interpret hooks or other configuration."""
    require(len(data) <= MAX_ENTRY and b"\0" not in data, "SKILL.md 过大或包含非文本内容。")
    try:
        raw = data.decode("utf-8-sig")
    except UnicodeError:
        raise Refused("SKILL.md 需要使用 UTF-8 编码。") from None
    lines = raw.splitlines()
    end = next((i for i, line in enumerate(lines) if i and line.rstrip() == "---"), None)
    require(end and lines[0].rstrip() == "---", "未找到 SKILL.md 开头的名称和用途。")
    fields = {}
    for i, line in enumerate(lines[1:end], 1):
        key, colon, value = line.partition(":")
        if not colon or key not in ("name", "description"):
            continue
        value = value.strip()
        if re.fullmatch(r"[>|][-+]?\d?[-+]?", value):
            parts = []
            for extra in lines[i + 1:end]:
                if extra and not extra[0].isspace():
                    break
                parts.append(extra.strip())
            value = " ".join(filter(None, parts))
        elif value.startswith('"'):
            try:
                value = json.loads(value)
            except ValueError:
                value = value.strip('"')
        elif value.startswith("'") and value.endswith("'"):
            value = value[1:-1].replace("''", "'")
        fields[key] = value
    return dict(name=fields.get("name", ""), description=" ".join(fields.get("description", "").split())[:1000],
                raw=raw, body="\n".join(lines[end + 1:]).strip(), extras={})


def _inside(path, roots):
    return any(path.is_relative_to(r) and not any(s.startswith(".") for s in path.relative_to(r).parts)
               for r in roots)


def _children(folder, roots):
    """Only traverse visible directories in known libraries, even under Claude's sync buckets."""
    try:
        folder = folder.resolve(strict=True)
        if _inside(folder, roots):
            return [p for p in folder.iterdir() if not p.name.startswith(".")]
    except (OSError, RuntimeError):
        pass
    return []


def _locals(wanted=None):
    """Identify copies by their bytes. Only follow links within the permitted Skill libraries."""
    home = Path.home().resolve()
    roots = {home / ".claude/skills": "Claude", home / ".agents/skills": "Codex", home / ".codex/skills": "Codex"}
    found = {}
    for root, tool in roots.items():
        candidates = _children(root, roots)
        if tool == "Claude":
            for bucket in _children(root / "synced", roots):
                candidates.append(bucket)
                candidates.extend(_children(bucket, roots))
        for folder in candidates:
            try:
                target = (folder / ENTRY).resolve(strict=True)
                if target.name != ENTRY or not _inside(target, roots):
                    continue
                info = target.stat()
                if (not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid()
                        or info.st_nlink != 1 or info.st_size > MAX_ENTRY):
                    continue
                data = target.read_bytes()
                key = "local:" + hashlib.sha256(data).hexdigest()
                if wanted is not None and wanted != key:
                    continue
                if key not in found:
                    item = _document(data)
                    validate(item)
                    if item["name"].casefold() in RESERVED:
                        continue
                    if wanted is None:
                        item = dict(id=key, name=item["name"], source="local", description=item["description"])
                    item["origin"] = tool
                    found[key] = item
                elif tool not in found[key]["origin"]:
                    found[key]["origin"] += "、" + tool
            except (OSError, RuntimeError, ValueError, Refused):
                continue
    return found


def local():
    return sorted(_locals().values(), key=lambda row: (row["name"].casefold(), row["id"]))


class _NoRedirects(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def _download(url):
    # GitHub's raw file host sometimes returns a transient 503. The contents API
    # can serve the exact same pinned bytes. Neither request needs credentials.
    owner, repo, commit, path = url.removeprefix("https://raw.githubusercontent.com/").split("/", 3)
    api = f"https://api.github.com/repos/{owner}/{repo}/contents/{path}?ref={commit}"
    for request in (url, Request(api, headers={"Accept": "application/vnd.github.raw+json"})):
        try:
            with build_opener(_NoRedirects).open(request, timeout=10) as response:
                return response.read(MAX_PACKAGE + 1)
        except (OSError, HTTPException, ValueError):
            continue
    raise Refused("读不到推荐的 Skill，请检查 GitHub 网络连接后重试。")


def load(key, *, install=False):
    require(isinstance(key, str), UNKNOWN)
    if re.fullmatch("local:[a-f0-9]{64}", key):
        result = _locals(key).get(key)
        require(result, UNKNOWN)
        return result
    require(key.startswith("pick:"), UNKNOWN)
    entry = _catalog().get(key.removeprefix("pick:"))
    require(entry, UNKNOWN)
    row, folder, files = entry
    prefix = f"https://raw.githubusercontent.com/{row['repo']}/{row['commit']}/{folder}/"

    def checked(path):
        data = _download(prefix + path)
        require(len(data) <= MAX_PACKAGE, TOO_LARGE)
        require(hashlib.sha256(data).hexdigest() == files[path], "推荐 Skill 文件与已核对的版本不一致，未添加。")
        return data

    main = checked(ENTRY)
    result = _document(main)
    require(result["name"] == row["name"], INVALID)
    result.update(origin=row["origin"], description=row["description"])
    validate(result)
    if install and len(files) > 1:
        total = len(main)
        names = [path for path in files if path != ENTRY]
        workers = ThreadPoolExecutor(max_workers=10)
        try:
            for path, data in zip(names, workers.map(checked, names)):
                total += len(data)
                require(total <= MAX_PACKAGE, TOO_LARGE)
                require(b"\0" not in data, "推荐 Skill 含非文本文件，未添加。")
                result["extras"][path] = data.decode()
        except UnicodeError:
            raise Refused("推荐 Skill 含非文本文件，未添加。") from None
        finally:
            workers.shutdown(cancel_futures=True)
    return result
