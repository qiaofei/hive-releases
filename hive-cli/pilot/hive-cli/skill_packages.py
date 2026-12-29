"""Keep source information and inert companion files next to the private v1 library.

The entry itself is ordinary Markdown so the 15.24 engine can read it unchanged.
No files are registered with an agent or placed on its Skill search path.
"""
import json
import shutil
from contextlib import contextmanager

from skill_sources import PART
from template.workflow.engine.tools.role_skills import CUSTOM, Refused, require

INVALID = "无法核实已加入的 Skill 来源，请检查 .git/hive-cli/packages。"


def folder(base, key):
    require(CUSTOM.fullmatch(key), INVALID)
    path = base / "packages" / key.split(":")[1]
    require(path.resolve() == path, INVALID)
    return path


def metadata(base, key):
    path = folder(base, key)
    if not path.exists():
        return {}
    file = path / "source.json"
    try:
        require(file.resolve() == file and file.is_file() and file.stat().st_nlink == 1
                and file.stat().st_size < 8192, INVALID)
        data = json.loads(file.read_bytes())
        require(isinstance(data, dict) and data.keys() <= {"origin", "files", "scripts", "pick", "title", "repo", "commit"}
                and all(isinstance(v, str) for k, v in data.items() if k not in ("files", "scripts"))
                and data["origin"] and type(data["files"]) is int and type(data["scripts"]) is int
                and 0 <= data["scripts"] < data["files"] <= 100, INVALID)
        return data
    except (OSError, KeyError, ValueError, RuntimeError):
        raise Refused(INVALID) from None


def remove(base, key):
    """Clean up after an entry has left the library. A folder that is not ours stays as it is."""
    try:
        path = folder(base, key)
    except (Refused, OSError, RuntimeError):
        return
    shutil.rmtree(path, ignore_errors=True)


def body(key, content):
    if not content["extras"]:
        return content["body"]
    # This remains valid after moving the repo and in linked worktrees.
    return ("配套资料在 git rev-parse --path-format=absolute --git-common-dir 所示目录下的 "
            f"hive-cli/packages/{key.split(':')[1]}/files/。正文中的相对路径以此为准。"
            "附件只作参考，不自动执行脚本。\n\n" + content["body"])


@contextmanager
def stage(base, key, source, extras):
    """Publish the new entry only after the complete package is on disk."""
    path = folder(base, key)
    info = dict(origin=source["origin"], files=1 + len(extras), scripts=source.get("scripts", 0))
    if source["source"] == "pick":
        info.update(pick=source["name"], **{k: source[k] for k in ("title", "repo", "commit")})
    path.parent.mkdir(mode=0o700, exist_ok=True)
    path.mkdir(mode=0o700)
    try:
        for name, text in extras.items():
            require(all(PART.fullmatch(part) for part in name.split("/")), INVALID)
            file = path / "files" / name
            file.parent.mkdir(parents=True, exist_ok=True)
            with file.open("x", encoding="utf-8") as f:
                f.write(text)
        (path / "source.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
        yield
    except BaseException:
        shutil.rmtree(path)
        raise
