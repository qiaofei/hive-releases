"""The two config files behind the settings sheet, merged by the project's own engine.

workflow/config.toml is the team preset. Only an explicit team change can edit its numeric rules.
workflow/config.local.toml in the main checkout is personal. Everything not listed
there keeps following the preset. Pinning a role can change dispatch even at the same model.
Orca session choices are local to the plugin, separate from wf's automatic development models.
"""
import copy
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import tomllib
from pathlib import Path

import extras
from board import digest
from template.workflow.engine.tools import role_skills, work_process

from template.workflow.engine.tools.hive_paths import engine as engine_path

ENGINE = engine_path()
LOCAL = "workflow/config.local.toml"
ROLE_DEFAULTS = Path(__file__).with_name("role-defaults.toml")
NAMES = {"claude": "Claude", "codex": "Codex", "gemini": "Antigravity"}
TIERS = ("strong", "top")
RESERVED = {*NAMES, "other", "default", "tiers", *TIERS, "qa-inc"}
LABELS = {
    "default": "默认档", "strong": "强档", "top": "最高档",
    "planner": "技术负责人", "runner": "开发工程师", "reviewer": "代码审查员", "reporter": "交付报告员",
    "qa": "开发实测员", "spec-writer": "技术分析师", "integrator": "集成工程师",
    "approver": "PR 审批人", "assistant": "助理", "designer": "交互设计师", "documents": "文档管理员",
    "manager": "探索与版本", "nightwatch": "值守员", "optimizer": "复盘分析员", "patrol": "巡视员",
    "pm": "产品经理", "product-review": "产品评审员", "project-manager": "项目经理", "requirements": "需求分析师",
    "researcher": "产品研究员", "setup": "环境配置", "tester": "测试负责人", "business-analyst": "测试分析师",
    "performance-tester": "性能与可靠性专家", "quality-reviewer": "测试复核员", "security-tester": "安全测试专家",
    "test-preparer": "测试环境与数据工程师", "test-runner": "测试工程师",
}
MODEL_TOKEN = re.compile(r"[A-Za-z0-9][\w.:/\[\]-]{0,99}")
HEAD = "# 这台机器的个人配置，不进 git。没写的照 workflow/config.toml。\n"
# These values come only from the selected checkout's config.toml. Defaults match wf and wf_check.
# The PR stage has no numeric default: omitting it selects the engine's legacy delivery policy.
PROJECT = {
    "pr_stage": ("PR 等级", None, "档"),
    "task_max_hours": ("任务时长上限", 6, "小时"),
    "session_idle_min": ("闲置超时", 45, "分钟"),
    "max_resumes": ("自动续跑", 6, "次"),
    "max_gate_fails": ("检查失败重试", 3, "次"),
    "quota_retries": ("额度重试", 8, "次"),
    "setup.timeout_min": ("初始化超时", 30, "分钟"),
    "gate.timeout_min": ("检查超时", 30, "分钟"),
    "app.ready_timeout_s": ("应用就绪超时", 60, "秒"),
}


class Refused(SystemExit):
    """Nothing was written."""


def engine():
    sys.path.insert(0, str(ENGINE))
    import wf_ai
    return wf_ai


def git(*args):
    return subprocess.run(["git", *args], capture_output=True, text=True, timeout=10)


def load():
    common = git("rev-parse", "--path-format=absolute", "--git-common-dir").stdout.strip()
    if not common:
        raise Refused("请在 Git 项目里使用。")
    main = Path(common).resolve().parent
    texts, parsed = [], []
    for path in (Path.cwd() / "workflow/config.toml", main / LOCAL):
        texts.append(path.read_bytes().decode() if path.exists() else "")
        try:
            parsed.append(tomllib.loads(texts[-1]))
        except tomllib.TOMLDecodeError as error:
            raise Refused(f"{path.name} 不是合法的 TOML（{error}），改好后再打开设置。") from None
    return main, texts, parsed


def merged(ai, shared, mine):
    """As wf does it. Only these three parts of the personal file count."""
    return {**shared, "ai": {**shared.get("ai", {}), **mine.get("ai", {})},
            "models": ai.merge(shared.get("models", {}), mine.get("models", {})),
            **{k: mine[k] for k in ("parallel",) if k in mine}}


def order(ai, cfg):
    if hasattr(ai, "order"):
        return list(ai.order(cfg))
    env = ai.pick(cfg)  # Engines before the third vendor.
    return [env["WF_PRIMARY"], env["WF_SECONDARY"], ""]


def written(models, vendor, key):
    """The row exactly as written, or None."""
    table = models if vendor == "claude" else models.get(vendor, {})
    table = table.get("tiers", {}) if key in TIERS else table
    value = table.get(key) if isinstance(table, dict) else None
    return value if isinstance(value, dict) else None


def model_pair(row):
    if all(isinstance(row.get(k), str) and MODEL_TOKEN.fullmatch(row[k]) for k in ("model", "effort")):
        return {k: row[k] for k in ("model", "effort")}


def resolved(models, vendor, key):
    """What a session of this row really runs with. None when nothing names a model."""
    own = written(models, vendor, key)
    if key in TIERS and not own:
        return None
    # The Claude launcher supplies defaults for sessions. dispatch_roles requires complete tiers.
    row = {**({"model": "opus", "effort": "high"} if vendor == "claude" and key not in TIERS else {}),
           **(written(models, vendor, "default") or {}), **(own or {})}
    return model_pair(row)


def card_meta(path):
    text = path.read_text()
    header, end, _ = text.partition("\n---\n")
    if not end or not header.startswith("---\n"):
        return {}
    return {k.strip(): v.strip() for k, v in (line.split(":", 1) for line in header.splitlines() if ":" in line)}


def registered(ai):
    """Use engine membership for edits. Background session lookups can only read static card metadata."""
    info = dict(manual=[], other=[], teams=[], issue="")
    folder = ENGINE / "cards"
    try:
        if folder.resolve() != folder:
            raise ValueError
        files = sorted(folder.glob("*.md"))
        if not files or any(p.resolve() != p or not p.is_file() for p in files):
            raise ValueError
        if ai is None:
            # Mirror wf_ai.cards without importing any code from the project. Before members,
            # every subagent belonged to development.
            meta = {p.stem: card_meta(p) for p in files}
            members = meta.get("planner", {}).get("members")
            agents = {key: card for key, card in meta.items() if card.get("kind") == "subagent"
                      and (members is None or key in members.split() or card.get("team") == "planner")}
        else:
            _, agents = ai.cards(folder, {})
        roles = ["planner"]
        for path in files:
            key = path.stem
            if key == "planner":
                continue
            # Model rows use unquoted TOML keys. A card must never replace a vendor or tier table.
            if not re.fullmatch(r"[A-Za-z0-9_-]+", key) or key in RESERVED or key.startswith("qa-inc-"):
                info["issue"] = "部分岗位名与配置键冲突或格式不受支持，已跳过。"
                continue
            if key in agents:
                roles.append(key)
            else:
                card = meta[key] if ai is None else card_meta(path)
                if ai is None and card.get("kind") not in ("manual", "subagent"):
                    continue
                kind = "manual" if card.get("kind") == "manual" else "other"
                info[kind].append(dict(key=key, label=LABELS.get(key, key)))
        others = [c["key"] for c in info["manual"] + info["other"]]
        info["teams"] = role_skills.team_directory(ENGINE / "tools/team_roles.py", roles, others, LABELS)
        if not info["teams"]:
            # Keep legacy model rows separate but use stable role IDs for shared Skills.
            bundled = Path(role_skills.__file__).with_name("team_roles.py")
            info["skillTeams"] = role_skills.team_directory(bundled, roles, others, LABELS)
        return roles, agents, info
    except (AttributeError, KeyError, OSError, RuntimeError, TypeError, ValueError, SystemExit):
        info["issue"] = "无法读取本项目的岗位卡，请检查 workflow/engine/cards 和 Hive 版本。"
        return [], {}, info


def session_token(value):
    return isinstance(value, str) and value.isascii() and MODEL_TOKEN.fullmatch(value)


def valid_session(value):
    """Match Orca's token syntax. An empty effort leaves the model's own default in effect."""
    return (isinstance(value, dict) and value.keys() == {"agent", "model", "effort"}
            and all((k == "effort" and v == "") or session_token(v) for k, v in value.items()))


def optional_config(path):
    """Keep independent sources usable during setup. Do not follow links or load project modules."""
    try:
        if path.is_file() and path.resolve() == path:
            return tomllib.loads(path.read_text())
    except (OSError, ValueError, RuntimeError):
        pass
    return {}


def session_defaults(key, presets):
    """A complete, valid team row replaces the plugin row for just this tool and role."""
    defaults = {}
    for preset in presets:
        for agent in ("claude", "codex"):
            table = extras.table(preset, agent)
            # Older projects may have a separate manager card and no pm card or directory.
            row = table.get(key, table.get("pm") if key == "manager" else None)
            if isinstance(row, dict) and row.keys() == {"model", "effort"} and all(map(session_token, row.values())):
                defaults[agent] = row
    return defaults


def session_items(info, shared, mine):
    """One choice per non-automatic role, keyed by its first installed session card."""
    presets = [extras.table(extras.table(config, "hive_cli"), "defaults")
               for config in (optional_config(ROLE_DEFAULTS), shared)]
    # Only the bundled file may prefer a tool. A project's shared file still cannot switch it.
    tools = extras.table(extras.table(optional_config(ROLE_DEFAULTS), "hive_cli"), "tools")
    local = mine.get("hive_cli", {})
    saved = local.get("roles", {}) if isinstance(local, dict) else None
    available = {c["key"]: c["label"] for c in info["manual"] + info["other"]}
    delegated = {c["key"] for c in info["other"]}
    roles = [role for team in info["teams"] for role in team["roles"]]
    if not roles:  # Older engines have no directory.
        roles = [dict(cards=[key], label=label) for key, label in available.items()]
    for role in roles:
        cards = [key for key in role["cards"] if key in available]
        if not cards:
            continue
        key = cards[0]
        # A mixed role like Tech Lead still gets its planner row through wf. Label setup separately.
        label = role["label"] if cards == role["cards"] else available[key]
        # Older branches saved pm and manager separately. Keep using the existing
        # personal key when the current directory combines those cards into one role.
        stored = [c for c in cards if c in saved] if isinstance(saved, dict) else []
        value = saved[stored[0]] if stored else None
        item = dict(id=f"session/{key}", kind="session", key=key, cards=cards, label=label,
                    delegated=all(card in delegated for card in cards), now=None, mine=None, team=None)
        if stored and stored != [key]:
            item["personalCards"] = stored
        if defaults := session_defaults(key, presets):
            item["defaults"] = defaults
            if tools.get(key) in defaults:
                item["prefer"] = tools[key]
        if not isinstance(saved, dict) or (value is not None and not valid_session(value)):
            item["readonly"] = "此岗位的本机设置格式无效或含有其他配置，请直接检查 config.local.toml 的 [hive_cli.roles]。"
        else:
            item.update(now=value, mine=value)
        yield item


def model_items(ai, shared, mine, cfg, now):
    roles, agents, info = registered(ai)
    preset, local, effective = shared.get("models", {}), mine.get("models", {}), cfg["models"]
    writer, second, third = now
    items = []
    for vendor in dict.fromkeys(filter(None, now)):
        develops = vendor in (writer, third)
        reviews = vendor == third or (vendor == second and vendor != writer)
        keys, aliases = [], []
        if develops:
            keys.append("default")
            if vendor != "gemini" and hasattr(ai, "dispatch_roles") and roles:
                keys.extend(TIERS)
                try:
                    # No snapshot folder: the real dispatch logic, with no file writes.
                    aliases, _ = ai.dispatch_roles(agents.copy(), ai.table(effective, vendor), None)
                except (TypeError, ValueError, SystemExit):
                    info["issue"] = "模型档位配置无效，请检查强档和最高档的模型与强度。"
            keys.extend(roles[:1] if vendor == "gemini" else roles)
        if reviews and "reviewer" not in keys:
            keys.append("reviewer")
        for key in keys:
            kind = "default" if key == "default" else "tier" if key in TIERS else "role"
            own = written(local, vendor, key)
            row = resolved(effective, vendor, key)
            item = dict(id=f"{vendor}/{key}", vendor=vendor, key=key, label=LABELS.get(key, key), kind=kind,
                        team=resolved(preset, vendor, key), mine=row if own is not None else None, now=row)
            if kind == "role":
                item.update(fixed=written(effective, vendor, key) is not None,
                            teamFixed=written(preset, vendor, key) is not None,
                            tiers=[tier for tier in TIERS if f"{key}-{tier}" in aliases],
                            review=reviews and key == "reviewer")
                # Pre-13.6 projects may take the independent reviewer's model directly from 'other'.
                if item["review"] and vendor == second and "secondary" not in cfg["ai"] and effective.get("other"):
                    item.update(now=model_pair(effective["other"]), mine=None, fixed=True,
                                readonly="独立审查沿用旧配置 [models].other，请在配置文件中修改。")
            if own and own.keys() - {"model", "effort"}:
                item.update(readonly="此行还有其他配置，请直接在本机配置文件中修改。")
            items.append(item)
    if roles:
        items.extend(session_items(info, shared, mine))
    return items, info


def project_rules(shared):
    rules = []
    source = extras.table(shared, "blackbox").get("source")
    for name, (label, default, unit) in PROJECT.items():
        if name == "pr_stage" and "pr_stage" not in (ENGINE / "wf").read_text():
            continue
        section, _, key = name.rpartition(".")
        data = shared.get(section, {}) if section else shared
        value = data.get(key, default)
        decimal = unit in ("小时", "分钟")
        rule = dict(id=name, label=label, unit=unit, explicit=key in data,
                    min=0 if unit == "次" else 0.01 if decimal else 1, step="any" if decimal else 1,
                    max=4 if name == "pr_stage" else 2**31 - 1)
        # qa_services.source_config applies its one-hour cap to the inherited timeout too.
        if name == "app.ready_timeout_s" and isinstance(source, dict) and "ready_timeout_s" not in source:
            rule["max"] = 3600
        # Keep malformed values, non-finite floats and arbitrary config text out of the panel.
        rules.append(dict(rule, now=value if valid_number(rule, value) else None))
    return rules


def valid_number(rule, value):
    return (type(value) is int or rule["step"] == "any" and type(value) is float) and rule["min"] <= value <= rule["max"]


def view(ai, main, texts, parsed):
    shared, mine = parsed
    cfg = merged(ai, shared, mine)
    now = order(ai, cfg)
    changed = {"primary", "secondary", "backup"} & mine.get("ai", {}).keys()
    items = [dict(id="order", team=order(ai, merged(ai, shared, {})), mine=now if changed else None, now=now),
             dict(id="parallel", team=shared.get("parallel", 4), mine=mine.get("parallel"), now=cfg.get("parallel", 4))]
    rows, cards = model_items(ai, shared, mine, cfg, now)
    return dict(stamp=digest(*texts), file=str(main / LOCAL), third=hasattr(ai, "order"), items=items + rows,
                cards=cards, project=project_rules(shared),
                vendors=[dict(id=v, name=NAMES[v], installed=bool(shutil.which(ai.CLI[v])),
                              ready=bool(resolved(cfg.get("models", {}), v, "default"))) for v in ai.VENDORS],
                waiting=waiting(ai, main, now), extras=extras.read(shared, mine))


def waiting(ai, main, now):
    """Tasks started from this checkout that wait for quota and can go on with another vendor."""
    found = []
    for path in sorted((main.parent / f"{main.name}.wt/.state").glob("*/state.json")):
        try:
            st = json.loads(path.read_text())
            if st.get("phase") != "quota" or not st.get("can_switch") or st.get("home") != str(Path.cwd().resolve()):
                continue
            if work_process.supervisor(path.parent.name, st) is not True:
                continue
            to = now[0] if st.get("writer") == now[2] else now[2]
            if to and shutil.which(ai.CLI[to]) and not (path.parent / "switch.json").exists():
                found.append(dict(name=path.parent.name, at=int(st.get("wait_until") or 0),
                                  by=NAMES.get(st.get("ai"), ""), to=NAMES[to]))
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return found


def read():
    return view(engine(), *load())


def sessions():
    """Read session presets and personal choices even before setup. Never import wf_ai."""
    empty = dict(items=[])
    try:
        common = role_skills.common_dir()
        if common is None:
            return empty
        shared = optional_config(Path.cwd() / "workflow/config.toml")
        mine = optional_config(common.parent / LOCAL)
        roles, _, info = registered(None)
        if not roles:
            return empty
        result = dict(items=list(session_items(info, shared, mine)))
        # No user-authored metadata or bodies in the workbench's launch request.
        if cards := role_skills.active_cards(ENGINE / "cards", common):
            result["skillCards"] = cards
            if info.get("skillTeams"):
                result["bundledReader"] = True
        return result
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError):
        return empty


# Editing. Change single lines and prove the result with a TOML parser, so comments and
# sections of other tools ([roundtable], [blackbox]) stay byte for byte.

def toml(value):
    if isinstance(value, dict):
        return "{ " + ", ".join(f"{k} = {toml(v)}" for k, v in value.items()) + " }"
    return json.dumps(value, ensure_ascii=False)


def pruned(value):
    return {k: p for k, v in value.items() if (p := pruned(v) if isinstance(v, dict) else v) != {}}


def put(data, path, value):
    """A copy of data with path set, or removed for None."""
    data = copy.deepcopy(data)
    at = data
    for part in path[:-1]:
        at = at.setdefault(part, {})
        if not isinstance(at, dict):
            raise Refused(f"配置里的 {'.'.join(path)} 写法认不出，请直接改文件。")
    if value is None:
        at.pop(path[-1], None)
    else:
        at[path[-1]] = value
    return pruned(data)


def candidates(text, path, value):
    lines = text.splitlines()
    heads = [i for i, line in enumerate(lines) if re.match(r"\s*\[", line)]
    # The same key can be spelled [a.b] c = , [a] b.c = or a.b.c = .
    splits = [(".".join(path[:n]), ".".join(path[n:])) for n in range(len(path) - 1, -1, -1)]
    spans = {}
    for section, key in splits:
        if section:
            at = [i for i in heads if re.fullmatch(rf"\s*\[\s*{re.escape(section)}\s*\]\s*(#.*)?", lines[i])]
            if not at:
                continue
            start = at[0] + 1
        else:
            start = 0
        end = next((i for i in heads if i >= start), len(lines))
        spans[section] = (start, end)
        for i in range(start, end):
            if found := re.match(rf"(\s*{re.escape(key)}\s*=\s*)", lines[i]):
                if value is None:
                    yield lines[:i] + lines[i + 1:]
                else:
                    comment = re.fullmatch(r"""(?:"[^"]*"|'[^']*'|[+\-.\w]+|\{[^{}]*\}|\[.*?\])(\s*#.*)""",
                                           lines[i][found.end():].rstrip())
                    for tail in dict.fromkeys((comment.group(1) if comment else "", "")):
                        yield lines[:i] + [found.group(1) + toml(value) + tail] + lines[i + 1:]
    if value is None:
        return
    added = f"{path[-1]} = {toml(value)}"
    parent = splits[0][0]
    if parent in spans:
        start, end = spans[parent]
        at = max((i + 1 for i in range(start, end) if lines[i].strip() and not lines[i].lstrip().startswith("#")), default=None)
        if at is None:  # Nothing set in this part yet.
            at = start if parent else end
            while not parent and 0 < at < len(lines) and lines[at - 1].lstrip().startswith("#"):
                at -= 1  # A comment right above a section belongs to it.
        yield lines[:at] + [added] + ([""] if not parent and at < len(lines) and lines[at].strip() else []) + lines[at:]
    if parent:
        yield lines + ([""] if lines and lines[-1].strip() else []) + [f"[{parent}]", added]


def edit(text, path, value, file=LOCAL):
    original = tomllib.loads(text)
    want = put(original, path, value)

    def matches(data):
        # Python treats true, 1.0 and 1 as equal. wf accepts only the integer for a PR stage.
        if type(value) in (bool, int, float) or value is None:
            at = data
            for part in path:
                at = at.get(part) if isinstance(at, dict) else None
            if type(at) is not type(value):
                return False
        return pruned(data) == want

    if matches(original):
        return text
    for lines in candidates(text, path, value):
        eol = "\r\n" if "\r\n" in text else "\n"
        after = eol.join(lines) + (eol if not text or text.endswith("\n") else "")
        try:
            if matches(tomllib.loads(after)):
                return after
        except tomllib.TOMLDecodeError:
            pass
    raise Refused(f"没法稳妥地改 {'.'.join(path)}，文件没动。请直接改 {file}。")


def apply(ai, text, shared, change, rows):
    """One change on the personal text. A pinned role is distinct from one that follows default."""
    name, value = change.get("id"), change.get("value")
    if name == "parallel":
        if value is not None and (type(value) is not int or not 1 <= value <= 9):
            raise Refused("同时跑几条请选 1 到 9。")
        return edit(text, ["parallel"], None if value == shared.get("parallel", 4) else value)
    if name == "order":
        paths = [["ai", key] for key in ("primary", "secondary", "backup")]
        bare = text
        for path in paths:
            bare = edit(bare, path, None)
        if value is None or value == order(ai, merged(ai, shared, tomllib.loads(bare))):
            return bare
        if (not isinstance(value, list) or len(value) != 3 or not all(v in NAMES for v in value[:2])
                or value[2] not in ("", *NAMES) or value[2] in value[:2]):
            raise Refused("请给写、审、备用各选一家，备用不能和前两家重复。")
        if value[2] and not hasattr(ai, "order"):
            raise Refused("这个项目的 Hive 还不认第三家，请先升级项目里的引擎。")
        # All three together: a later preset must not mix with half of a personal order.
        for path, vendor in zip(paths, value if hasattr(ai, "order") else value[:2]):
            text = edit(text, path, vendor)
        return text
    vendor, _, key = name.partition("/")
    item = rows.get(name)
    if item and item.get("readonly"):
        raise Refused(item["readonly"])
    if vendor == "session":
        if not item or item["kind"] != "session":
            raise Refused("当前项目不支持这一岗位，请重新打开设置。")
        if value is not None and not valid_session(value):
            raise Refused("请选好会话工具、模型和强度。")
        stored = item.get("personalCards", [item["key"]])
        if value is None and len(stored) > 1:
            raise Refused("此岗位有多份本机设置，请先在 config.local.toml 的 [hive_cli.roles] 中保留一份：" + "、".join(stored))
        return edit(text, ["hive_cli", "roles", stored[0]], value)
    if not item:
        # Switching tools can require a new default. Existing personal tiers stay editable
        # across switches, but role keys must always come from this checkout's current list.
        own = written(tomllib.loads(text).get("models", {}), vendor, key)
        tier = key in TIERS and vendor != "gemini" and hasattr(ai, "dispatch_roles") and own
        if vendor not in ai.VENDORS or (key != "default" and not tier) or (own and own.keys() - {"model", "effort"}):
            raise Refused("当前项目不支持这一项，请重新打开设置。")
    path = ["models", *([] if vendor == "claude" else [vendor]), *(["tiers"] if key in TIERS else []), key]
    pin = item and item["kind"] == "role" and not item["teamFixed"]
    if pin and value is None and not item["fixed"]:
        raise Refused("当前岗位没有本机固定值。")
    bare = edit(text, path, None)
    if value is None:
        return bare
    if not isinstance(value, dict) or value.keys() != {"model", "effort"} or not model_pair(value):
        raise Refused("请选好模型和强度。")
    if not pin and resolved(merged(ai, shared, tomllib.loads(bare))["models"], vendor, key) == value:
        return bare
    # Always the whole row: the engine replaces rows, so an effort alone would drop the preset's model.
    return edit(text, path, dict(value))


def replace(path, before, after):
    if path.resolve() != path:
        raise Refused(f"{path.name} 或其目录是个链接，请直接改它指向的文件。")
    # A private temporary file avoids overwriting another editor's scratch file or following a link.
    fd, name = tempfile.mkstemp(dir=path.parent)
    tmp = Path(name)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(after.encode())
        if path.exists():
            shutil.copymode(path, tmp)
        if (path.read_bytes() if path.exists() else b"") != before.encode():
            raise Refused("配置刚被改过，请重新打开设置再改。")
        tmp.replace(path)
    finally:
        tmp.unlink(missing_ok=True)


def write_project(ai, main, texts, parsed, changes):
    path = Path.cwd() / "workflow/config.toml"
    rules = {rule["id"]: rule for rule in project_rules(parsed[0])}
    text = texts[0]
    for change in changes:
        name, value = change.get("id"), change.get("value")
        # Consume each allowed rule once. No personal settings, scripts or arbitrary paths here.
        rule = rules.pop(name, None) if isinstance(name, str) else None
        if not rule:
            raise Refused("不支持这项项目设置，或同一项出现了多次。")
        if not valid_number(rule, value):
            raise Refused(f"{rule['label']} 的数值无效，请重新选择。")
        text = edit(text, name.split("."), value, "workflow/config.toml")
    result = view(ai, main, [text, texts[1]], [tomllib.loads(text), parsed[1]])
    if text != texts[0]:
        replace(path, texts[0], text)
    # The worker only renews trust for the exact bytes we meant to put there.
    return dict(result, teamDigest=hashlib.sha256(text.encode()).hexdigest())


def write(request):
    ai = engine()
    main, texts, parsed = load()
    if request.get("stamp") != digest(*texts):
        raise Refused("配置刚被改过，请重新打开设置再改。")
    team = request.get("team") is True
    changes = request.get("changes")
    if not isinstance(changes, list) or not changes or not all(
            isinstance(c, dict) and isinstance(c.get("id"), str) and "value" in c for c in changes):
        raise Refused("没有要保存的改动。")
    if any(c["id"].startswith("extra:") for c in changes):
        return extras.write(request, texts, parsed, main, edit, replace, read, Refused)
    limit = len(PROJECT) if team else 6
    if len(changes) > limit or len({c["id"] for c in changes}) != len(changes):
        raise Refused("改动过多或同一项出现了多次。")
    if team:
        return write_project(ai, main, texts, parsed, changes)
    current = merged(ai, *parsed)
    before = order(ai, current)
    # Recheck against the selected checkout even if cards changed without changing config.toml.
    rows, _ = model_items(ai, *parsed, current, before)
    allowed = {row["id"]: row for row in rows}
    text = texts[1] or HEAD
    # Rows first, so an order that brings in a new vendor is checked with its model in place.
    for change in sorted(changes, key=lambda c: c.get("id") == "order"):
        text = apply(ai, text, parsed[0], change, allowed)
    cfg = merged(ai, parsed[0], tomllib.loads(text))
    now = order(ai, cfg)
    for was, vendor in zip(before, now):
        if vendor and vendor != was and not shutil.which(ai.CLI[vendor]):
            raise Refused(f"这台机器没装 {NAMES[vendor]}（命令 {ai.CLI[vendor]}）。")
    ai.pick(cfg)  # The engine's own check. It exits with the reason.
    if now[2]:
        ai.pick(cfg, now[2])
    path = main / LOCAL
    if text != texts[1] and (texts[1] or text != HEAD):
        if git("-C", str(main), "check-ignore", "-q", LOCAL).returncode:
            raise Refused(f"先把 {LOCAL} 加进项目的 .gitignore，免得个人配置被提交。")
        replace(path, texts[1], text)
    return read()


def switch(request):
    ai = engine()
    main, _, parsed = load()
    name = request.get("name")
    task = next((t for t in waiting(ai, main, order(ai, merged(ai, *parsed))) if t["name"] == name), None)
    if not task:
        raise Refused("这条任务已经不在等额度，请刷新。")
    reply = subprocess.run([sys.executable, "-B", str(ENGINE / "wf"), "switch", name],
                           stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=20)
    if reply.returncode:
        raise Refused(reply.stderr.strip()[-200:] or "没换成，请在项目里运行 wf status 核对。")
    return dict(message=f"{name} 改由 {task['to']} 接着写。")


def agy_models():
    """`agy models` prints one line per model and effort: gemini-4-hydrogen-high<tab>Gemini Hydrogen (High)."""
    reply = subprocess.run(["agy", "models"], stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=45)
    models = {}
    for line in reply.stdout.splitlines():
        if found := re.fullmatch(r"([a-z0-9][\w.-]*)-(low|medium|high|xhigh|max)\s+(.*?)\s*(?:\([^()]*\))?\s*", line):
            base, effort, name = found.groups()
            models.setdefault(base, dict(id=base, name=name[:40], efforts=[]))["efforts"].append(effort)
    if not models:
        raise Refused("没读到 Antigravity 的模型。请在终端运行 agy models，确认已登录。")
    rank = ("low", "medium", "high", "xhigh", "max")
    return dict(models=[dict(m, efforts=sorted(m["efforts"], key=rank.index)) for m in models.values()])
