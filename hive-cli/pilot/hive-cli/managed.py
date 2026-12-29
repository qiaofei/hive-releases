"""Project-side entry protocol v1. All paths are relative; user data stays outside the bundle."""
from pathlib import Path

import hive_runtime as rt

POLICY = b'mode = "managed"\nentry_api = 1\nproject_format = 1\n'
LAUNCHER = '''#!/usr/bin/env -S python3 -IB
# Hive managed entry v1. No project imports, downloads or alternate code paths.
import json
import os
from pathlib import Path
import sys

if sys.version_info < (3, 11):
    sys.exit("Hive requires Python 3.11+.")
base = Path.home().resolve() / ".local/share/hive/runtime"
try:
    channel = json.loads((base / "active.json").read_bytes())["channel"]
    resolver = base / channel / "resolver/v1/hive_runtime.py"
    if channel not in ("stable", "trial", "local") or resolver.resolve() != resolver or not resolver.is_file():
        raise ValueError()
except (OSError, TypeError, ValueError, KeyError):
    sys.exit("Hive 未就绪，请先打开 Hive 工作台，或在发行包根目录运行 python3 -IB pilot/hive-cli/hive_runtime.py prepare")
os.execv(sys.executable, [sys.executable, "-IB", str(resolver), "dispatch", Path(__file__).name, *sys.argv[1:]])
'''.encode()
TOOLS = ("approver.py", "needs-lark.py", "pm_delivery.py", "project_plan.py", "qa-inc.py", "qa-hand",
         "records-file.py", "records-lark.py", "role-log.py", "role_skills.py", "team.py", "test_runs.py",
         "test_evidence.py", "test_matrix.py", "case_check.py", "case_coverage.py", "knowledge.py")
SCRIPTS = {"roundtable.py": "roundtable/roundtable.py", "kb.py": "research-for-me/scripts/kb.py",
           "compare.py": "product-review/scripts/compare.py"}


def skill_entry(name, original):
    header, end, _ = original.partition("\n---\n")
    rt.require(header.startswith("---\n") and end, f"内置 Skill {name} 缺少说明。")
    return (header + end + f"""
# Hive 共享入口 · {name}

在发起项目的根目录执行。已有工作台委托编号时沿用它。新委托先用 `workflow/engine/wf context open` 获取编号。
续办已有开发任务时用 `workflow/engine/wf context open <任务短名>`，工作交接单用 `workflow/engine/wf context open job:<工作编号>`。
继续当班用 `workflow/engine/wf context open --shift`。先核对当前授权，无法确认原件或版本时停下，不重复派工。

用 `workflow/engine/wf context read <编号> skills/{name}/SKILL.md` 读取本轮完整说明后按原话执行。
其中引用的 `workflow/engine/` 下的文档与岗位卡用 `workflow/engine/wf context read <编号> cards/<岗位>.md` 等相对资源名读取。
Skill 附件用 `skills/{name}/references/<文件>.md`。命令改用 `workflow/engine/wf context run <编号> wf <参数>`
或 `workflow/engine/wf context run <编号> <脚本文件名> <参数>`，只替换入口。向获准参与的岗位转交同一编号。
编号仅固定程序版本，不授予写入、派工、使用外部工具或读取额外资料的权限。
""").encode()


def entries(source=rt.SOURCE):
    files = {rt.POLICY: (POLICY, 0o644), "workflow/engine/wf": (LAUNCHER, 0o755)}
    for tool in TOOLS:
        rt.require((source / rt.ENGINE / "tools" / tool).is_file())
        files["workflow/engine/tools/" + tool] = (LAUNCHER, 0o755)
    for root in [source / rt.ENGINE / "skills", source / "template/skills"]:
        for path in sorted(root.glob("*/SKILL.md")):
            name = path.parent.name
            for vendor in (".agents", ".claude"):
                prefix = f"{vendor}/skills/{name}/"
                files[prefix + "SKILL.md"] = (skill_entry(name, path.read_text()), 0o644)
                if root == source / "template/skills":
                    files[prefix + ".installed-by-workflow"] = (b"Hive managed entry v1\n", 0o644)
    return files


def project_files(files):
    return {**{k: v for k, v in files.items() if not k.startswith(
        ("workflow/engine/", ".agents/", ".claude/"))}, **entries()}
