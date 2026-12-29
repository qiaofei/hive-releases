"""Project-local Skills. Only choices that differ from the shipped defaults live under the shared Git directory.

The installed team Skills stay in the current checkout. A role points to one Skill by
stable ID, so editing a custom Skill or removing one association never forks its text.
"""
import fcntl
import json
import os
import uuid
from contextlib import nullcontext

import prefs
import skill_packages
import skill_sources
from board import digest
from skill_roles import RECOMMENDATIONS, default_mode
from template.workflow.engine.tools.role_skills import (
    BUILTIN, CUSTOM, DEFAULTS, LIMIT, ROLE, card_map, chosen, common_dir, installed, read_store, require, validate,
)

STALE = "Skill 或岗位已变化，请重新打开设置后再操作。"
DUPLICATE = "已有同名 Skill，请换一个名称。"


def directory():
    _, _, info = prefs.registered(None)
    require(not info.get("unavailable"), info["issue"])
    return card_map(info)


def catalog(base, stored, team, roles):
    rows = []
    ranking = {role: names for role, names in RECOMMENDATIONS.items() if role in roles}

    def suggested(name):
        return [role for role, names in ranking.items() if name in names]

    for key in team.keys() | stored.keys():
        row = stored.get(key, {})
        item = dict(id=key, roles=chosen(stored, key, roles if key in team else ()), recommended=[],
                    declined=[role for role, mode in row.get("roles", {}).items() if mode == "off"])
        if key in team:
            name = key.split(":")[1]
            item.update(source="builtin", name=name, description=team[key]["description"], recommended=suggested(name))
        elif BUILTIN.fullmatch(key):
            if not item["roles"]:  # Only a default taken away. Nothing left to show or remove.
                continue
            item.update(source="builtin", name=key.split(":")[1], missing=True,
                        description="当前分支未安装，已有配置可移除。")
        else:
            item.update(source="custom", name=row["name"], description=row["description"])
            try:
                info = skill_packages.metadata(base, key)
            except skill_sources.Refused:  # One damaged record must not lock the rest, or its own removal.
                info = {}
                item.update(source="package", broken=True)
            if info:
                item.update(source="package", **info)
                # A branch can gain an installed team copy after a personal import.
                # Keep both explicit choices but only suggest the builtin once.
                if info.get("pick") == row["name"] and "builtin:" + row["name"] not in team:
                    item["recommended"] = suggested(row["name"])
        rows.append(item)
    rows.sort(key=lambda row: (row["source"] == "builtin", row["name"].casefold(), row["id"]))
    existing = {item["name"].casefold(): item["id"] for item in rows}
    picks, local = skill_sources.picks(), skill_sources.local()
    for item in rows + picks + local:
        item["mode"] = default_mode(item["name"])
    for item in picks + local:
        item["recommended"] = suggested(item["name"]) if item["source"] == "pick" else []
        if key := existing.get(item["name"].casefold()):
            item["existing"] = key
    result = dict(skills=rows, picks=picks, local=local, ranking=ranking)
    result["stamp"] = digest(stored, {key: value["raw"] for key, value in team.items()}, roles, result)
    reader = prefs.ENGINE / "tools/role_skills.py"
    # Readers before 15.24.6 have no defaults, and reject the whole library once one is taken away.
    if not reader.is_file() or reader.resolve() != reader or "\nDEFAULTS = " not in reader.read_text():
        result["warning"] = "自动开发和终端里的 /hive 需同步新版 Hive 才会照这里的配置使用岗位 Skill。工作台新会话可直接使用。"
    require(len(json.dumps(result, ensure_ascii=False).encode()) < 900000, "Skill 库条目过多，请缩短用途或减少条目。")
    return result


def detail(key, stored, team):
    if key in team:
        return {k: team[key][k] for k in ("raw", "body")}
    if key.startswith(("pick:", "local:")):
        doc = skill_sources.load(key)
        return {k: doc[k] for k in ("raw", "body")}
    require(CUSTOM.fullmatch(key) and key in stored, "当前分支没有这项 Skill。")
    row = stored[key]
    # Give the reader a portable Markdown representation. Invocation mode belongs to the role.
    fields = "".join(f"{k}: {json.dumps(row[k], ensure_ascii=False)}\n" for k in ("name", "description"))
    return dict(body=row["body"], raw="---\n" + fields + "---\n\n" + row["body"])


def targets(data, roles):
    require(data.keys() == {"action", "skill", "roles"} and isinstance(data["roles"], list), STALE)
    picked = data["roles"]
    require(all(isinstance(role, str) and ROLE.fullmatch(role) and role in roles for role in picked)
            and len(picked) == len(set(picked)), STALE)
    return picked


def assign(stored, item, picked):
    for role in picked:
        if role not in item["roles"]:
            stored.setdefault(item["id"], {"roles": {}})["roles"][role] = item["mode"]


def change(data, stored, state, roles):
    key, action = data["skill"], data.get("action")
    current = {item["id"]: item for item in state["skills"]}
    if action == "recommend":
        require(data.keys() == {"action", "skill"} and not key, STALE)
        for item in current.values():  # A role it was taken from stays without it.
            assign(stored, item, [role for role in item["recommended"] if role not in item["declined"]])
        return
    if action == "assign":
        require(key in current and not current[key].get("missing"), STALE)
        assign(stored, current[key], targets(data, roles))
        return
    if action == "bind":
        require(data.keys() == {"action", "skill", "role", "mode"} and key in current, STALE)
        role, mode = data["role"], data["mode"]
        require(isinstance(role, str) and ROLE.fullmatch(role) and mode in ("", "manual", "auto"), STALE)
        if mode:
            require(role in roles and not current[key].get("missing"), STALE)
            stored.setdefault(key, {"roles": {}})["roles"][role] = mode
        else:
            require(role in current[key]["roles"], STALE)
            own = stored.setdefault(key, {"roles": {}})["roles"]
            if role in DEFAULTS.get(key, {}):
                own[role] = "off"  # Dropping the entry would bring the default back.
            else:
                del own[role]
            if BUILTIN.fullmatch(key) and not own:
                del stored[key]
        return
    if action == "delete":
        require(data.keys() == {"action", "skill"} and CUSTOM.fullmatch(key) and key in stored, STALE)
        del stored[key]
        return
    require(not key or (key in current and current[key]["source"] == "custom"), "只能修改自定义 Skill。")
    require(action == "save" and data.keys() == {"action", "skill", "name", "description", "body"}, STALE)
    validate(data)
    taken = {item["name"].casefold() for k, item in current.items() if k != key}
    require(data["name"].casefold() not in taken | skill_sources.RESERVED, DUPLICATE)
    key = key or "custom:" + uuid.uuid4().hex
    stored.setdefault(key, {"roles": {}}).update({k: data[k] for k in ("name", "description", "body")})


def prepare(data, state, roles):
    picked = targets(data, roles)
    source = next((s for s in state["picks"] + state["local"] if s["id"] == data["skill"]), None)
    require(source and source["name"].casefold() not in skill_sources.RESERVED, STALE)
    require(not source.get("existing"), DUPLICATE)
    doc = skill_sources.load(source["id"], install=True)
    require(doc["name"] == source["name"], STALE)
    key = "custom:" + uuid.uuid4().hex
    entry = dict(name=doc["name"], description=doc["description"], body=skill_packages.body(key, doc),
                 roles={role: source["mode"] for role in picked})
    validate(entry)
    return key, entry, source, doc["extras"]


def handle(req):
    common = common_dir()
    require(common, "请在本机 Git 仓库或其工作区中管理 Skill。")
    base = common / "hive-cli"
    path = base / "skills.json"
    op = req.get("op")

    def snapshot():
        stored, before = read_store(path)
        team, roles = installed(), directory()
        state = catalog(base, stored, team, roles)
        require(op == "skills" or req.get("stamp") == state["stamp"], STALE)
        return stored, before, team, roles, state

    if op != "skill-save":
        stored, _, team, _, state = snapshot()
        if op == "skills":
            return state
        require(op == "skill-read" and isinstance(req.get("skill"), str), STALE)
        return detail(req["skill"], stored, team)

    require(req.get("confirm") is True, "请确认后再保存。")
    data = req.get("change")
    require(isinstance(data, dict) and isinstance(data.get("skill"), str), STALE)
    package = None
    if data.get("action") == "install":
        # No network under the shared lock. Recheck the catalog afterwards.
        *_, available, initial = snapshot()
        package = prepare(data, initial, available)
    lock = os.open(common, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(lock, fcntl.LOCK_EX)
        stored, before, team, roles, state = snapshot()
        staging = nullcontext()
        if package:
            key, entry, source, extras = package
            stored[key] = entry
            staging = skill_packages.stage(base, key, source, extras)
        else:
            change(data, stored, state, roles)
        after = json.dumps(dict(version=1, skills=stored), ensure_ascii=False, indent=2) + "\n"
        require(len(after.encode()) <= LIMIT, "本机 Skill 库最多 4 MiB，请缩短正文或减少条目。")
        base.mkdir(mode=0o700, exist_ok=True)
        with staging:
            result = catalog(base, stored, team, roles)
            prefs.replace(path, before, after)
        if data["action"] == "delete":
            removed = next(s for s in state["skills"] if s["id"] == data["skill"])
            if removed["source"] == "package":
                skill_packages.remove(base, data["skill"])
        return result
    finally:
        os.close(lock)
