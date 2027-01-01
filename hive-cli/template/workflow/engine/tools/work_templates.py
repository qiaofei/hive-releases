"""Versioned local Work templates. Only a directly available role, a built-in tool or an original receipt can run."""
import json

import task_docs
import work_records as records
from work_plan import require, role, string

# These are session roles. A development worker in a task copy can only be followed via its receipt.
DEFAULTS = {
    "simple": ("直接办理", "按你的目标办理，交回结果和待确认项。", [
        ("assistant", "完成约定的交付")]),
    "test": ("验证已有修复", "核对已有候选版本，再用独立会话复核证据。不改代码。", [
        ("tester", "核对指定版本与场景，交回实际测试证据，缺版本先问"),
        ("tester", "独立复核已测版本、证据和结论，指出未覆盖的场景")]),
    "fix": ("修复 Bug 并验证", "准备本机修复候选，独立审查和回归。正式开发任务请接续原执行。", [
        ("assistant", "复现并准备局部可撤回的本机修复候选，交回改动、依据和自测结果"),
        ("tester", "独立审查本机候选和原行为，核实影响范围及遗漏"),
        ("tester", "根据原始场景回归验证，附候选位置、结果和遗留问题")]),
    "research": ("调研与比较", "核对资料和反例，给出建议、依据和待确认项。", [
        ("researcher", "核对资料和反例"), ("assistant", "形成建议并列出限制")]),
    "feature": ("开发新功能", "确认范围，准备本机候选，独立审查、测试和产品复核。", [
        ("pm", "核对范围和验收场景，有取舍先问"),
        ("assistant", "准备本机实现候选并自测，交回版本和可复现步骤"),
        ("tester", "独立审查改动和验收场景，指出风险"),
        ("tester", "核实验收场景并交回测试证据"),
        ("product-review", "独立核对产品意图、候选和测试证据，列出未决项")]),
    "docs": ("整理文档", "核对指定资料，整理成一份附来源的文档，保留原件。", [
        ("documents", "核实原件与引用"), ("tool.document", "汇编成一份本机文档")]),
    "inspect": ("汇总本机进度", "只读检查本机工作，列出进度、卡点和负责人。", [
        ("tool.inspect", "列出未结与待核实项"), ("tool.document", "交回本机进度报告")]),
    "follow": ("跟进已有工作", "由原经办人继续做，等本轮进展后汇总结果和缺口。", [
        ("record", "等待原执行的进展"), ("assistant", "汇总结果与缺口")]),
}
REQUIRED = {"test", "fix", "feature", "inspect"}
CHECKS = {"test": {1}, "fix": {1}, "feature": {2, 4}}
REGRESSION = {"test": 0, "fix": 2, "feature": 3}
FILE = "work-templates.json"


def initial(key):
    return [dict(target=name, goal=goal) for name, goal in DEFAULTS[key][2]]


def validate(key, steps, roles):
    require(isinstance(steps, list) and 1 <= len(steps) <= 16, "请保留 1 到 16 步。")
    values = []
    for i, step in enumerate(steps):
        require(isinstance(step, dict), "请核对模板步骤。")
        target = string(step.get("target"), 48)
        if target == "record":
            require(key == "follow" and i == 0, "只能在接续已有任务时选择原执行。")
        elif target == "tool.document":
            require(i > 0, "整理文档前需要已有交件。")
        elif target != "tool.inspect":
            role(target, roles)
        values.append(dict(target=target, goal=string(step.get("goal"), 600, label="交件说明")))
    names = [v["target"] for v in values]
    if key in REQUIRED:
        require(names == [t for t, _ in DEFAULTS[key][2]], "请保留必要的岗位、顺序和独立检查。")
    if key == "follow":
        require(names[0] == "record" and all(n in {"assistant", "tester", "record", "tool.document"} for n in names),
                "跟进已有任务需要先等原执行的回执，再只读复核。")
    return values


def load(state):
    file = records.regular(state / FILE)
    if not file.exists():
        return {}
    rows = json.loads(records.read(file))
    require(isinstance(rows, dict) and rows.keys() <= DEFAULTS.keys(), "请核对本机办理模板。")
    for row in rows.values():
        require(isinstance(row, dict) and type(row.get("version")) is int and row["version"] > 1
                and isinstance(row.get("steps"), list), "请核对模板版本和步骤。")
    return rows


def describe(key, rows):
    name, intro, _ = DEFAULTS[key]
    row = rows.get(key, {})
    return dict(id=key, name=name, intro=intro, locked=key in REQUIRED, version=row.get("version", 1),
                steps=row.get("steps", initial(key)), defaults=initial(key))


def catalog(wf, data):
    if data["op"] == "template-save":
        key = data.get("id")
        require(isinstance(key, str) and key in DEFAULTS, "找不到办理模板。")
        steps = validate(key, data.get("steps"), data["roles"])
        with records.lock(wf.STATE / "work-templates.lock"):
            rows = load(wf.STATE)
            before = describe(key, rows)
            require(type(data.get("version")) is int and data["version"] == before["version"],
                    "模板已有新版本，请重新打开后调整。")
            rows[key] = dict(version=before["version"] + 1, steps=steps)
            task_docs.replace_bytes(wf.STATE / FILE, json.dumps(rows, ensure_ascii=False).encode())
    else:
        rows = load(wf.STATE)
    return dict(templates=[describe(k, rows) for k in DEFAULTS])


def prepare(wf, work, spec, roles, plan):
    key = spec.get("template")
    if not key:
        return plan
    require(isinstance(key, str) and key in DEFAULTS, "办理模板不可用。")
    choice = describe(key, load(wf.STATE))
    require(work.get("automatic") or spec.get("templateVersion") == choice["version"],
            "办理模板已变更，请重新打开后核对。")
    require(not plan, "模板和自定义步骤请二选一。")
    if key in ("fix", "feature") and work.get("source"):
        require(work["source"]["mode"] == "work", "本次只读跟进，请选用核对或调研模板。")
    selected = validate(key, spec.get("custom", choice["steps"]), roles)
    work["template"] = dict(id=key, version=choice["version"], name=choice["name"], custom=selected != choice["steps"])
    if key == "simple" and selected == initial(key):
        return []  # Preserve the project assistant's L2 proposal / L3 planning path.
    for i, item in enumerate(selected):
        if item["target"] == "record":
            item.update(kind="record", record=spec.get("record"))
        elif item["target"].startswith("tool."):
            item.update(kind="tool", target=item["target"][5:])
        elif i in CHECKS.get(key, set()) or key == "follow":
            item["checkOnly"] = True
        elif i == REGRESSION.get(key):
            item["testOnly"] = True
        if key in ("test", "feature", "fix") and i:
            # Every independent check gets the original candidate, not just the previous opinion.
            item["requires"] = [f"s-{j+1}" for j in range(i)]
    return selected


def revise(work, steps, roles):
    key = work.get("template", {}).get("id")
    if key not in REQUIRED:
        return
    require(isinstance(steps, list) and all(isinstance(s, dict) for s in steps), "请核对办理步骤。")
    chosen = [{"target": ("tool." if s.get("kind") == "tool" else "") + str(s.get("target", "")),
               "goal": s.get("goal", work["goal"])} for s in steps]
    validate(key, chosen, roles)
    for i, step in enumerate(steps):
        require(step.get("kind", "agent") == ("tool" if key == "inspect" else "agent"), "请保留模板岗位。")
        step.pop("requires", None)
        step.pop("checkOnly", None)
        step.pop("testOnly", None)
        if i in CHECKS.get(key, set()):
            step["checkOnly"] = True
        elif i == REGRESSION.get(key):
            step["testOnly"] = True
        if i:
            step["requires"] = [item.get("id", f"s-{j+1}") for j, item in enumerate(steps[:i])]
    work["template"]["custom"] = True
