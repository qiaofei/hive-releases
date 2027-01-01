"""项目岗位。旧分组与 lead 仅供检索和旧版显示，不能代替授权。"""
import json
import sys

TEAMS = {"product": "产品团队", "dev": "开发团队", "test": "测试团队", "shared": "助理团队"}

LEADS = {"product": "pm", "dev": "tech-lead", "test": "test-lead", "shared": "assistant"}
# 旧名称只参与查找。班次、交接和已有脚本仍使用原 ID。
ALIASES = {
    "pr审批人": "approver",
    "共用岗位": "shared", "协作支持组": "shared", "助理组": "shared", "support": "shared",
    "值班员": "assistant", "守望者": "assistant", "守夜人": "assistant", "值班协调员": "assistant", "duty coordinator": "assistant",
    "交付助理": "assistant", "delivery assistant": "assistant",
    "测试数据与环境工程师": "test-preparer", "test data & environment engineer": "test-preparer",
    "巡视": "assistant", "催办": "assistant", "巡视员": "assistant", "patrol": "assistant",
    "值守": "assistant", "值班": "assistant", "值守员": "assistant", "watcher": "assistant", "nightwatch": "assistant",
    "助理": "assistant",
}

# 角色名只标识职责。兼任或换卡都不增加派工额度和权限。
ROLES = {
    "product": [
        ("pm", "产品经理", "Product Manager", "统一需求探索、产品定案与交付跟进", "pm manager"),
        ("researcher", "产品研究员", "Product Researcher", "用户目标、反馈和相反样本", "researcher"),
        ("requirements", "需求分析师", "Requirements Analyst", "业务约束、例外和验收场景", "requirements"),
        ("designer", "交互设计师", "Interaction Designer", "操作路径、界面状态与恢复", "designer"),
        ("product-review", "产品评审员", "Product Reviewer", "独立体验，核对方案效果", "product-review"),
    ],
    "dev": [
        ("tech-lead", "技术负责人", "Tech Lead", "定基线和技术方案，统筹集成与交付", "planner setup"),
        ("spec-writer", "技术分析师", "Technical Analyst", "代码事实、接口和约束", "spec-writer"),
        ("developer", "开发工程师", "Developer", "实现、修复、自测与回归", "runner"),
        ("qa", "开发实测员", "Development QA", "在开发提交补交互实证，不接管正式验收", "qa"),
        ("reviewer", "代码审查员", "Code Reviewer", "独立审查代码与返修", "reviewer"),
        ("approver", "PR 审批人", "PR Approver", "仅接本人或当班项目助理委托，独立审 main PR，另获授权才提交，不合并", "approver"),
        ("integrator", "集成工程师", "Integration Engineer", "版本差异、分支同步和冲突", "integrator"),
        ("reporter", "交付报告员", "Reporter", "核提交和证据，维护工程报告", "reporter"),
    ],
    "test": [
        ("test-lead", "测试负责人", "Test Lead", "评估覆盖，安排实测和加测，统一维护记录并给出质量结论", "tester"),
        ("test-analyst", "测试分析师", "Test Analyst", "设计判据与反例，提出用例修订", "business-analyst"),
        ("test-preparer", "测试环境与数据工程师", "Test Environment & Data Engineer", "准备服务、测试账号、隔离样本并复位", "test-preparer"),
        ("test-runner", "测试工程师", "Test Engineer", "功能、业务、界面、交互和体验实测", "test-runner"),
        ("test-reviewer", "测试复核员", "Test Reviewer", "独立核验原件和结论", "quality-reviewer"),
        ("security-tester", "安全测试专家", "Security Tester", "按需在授权的隔离环境核实身份与数据边界", "security-tester"),
        ("performance-tester", "性能与可靠性专家", "Performance & Reliability Tester", "按需评估性能、容量、稳定性和恢复", "performance-tester"),
    ],
    "shared": [
        ("assistant", "项目助理", "Assistant", "接手 Work，按项目授权值守和巡视，协调专业岗位并交回结果。催办或外发另行确认", "assistant"),
        ("project-manager", "项目经理", "Project Manager", "与 Leader 推演范围、工期和验证窗口，按需咨询专业岗位，确认后维护共同规划", "project-manager"),
        ("documents", "文档管理员", "Documentation Coordinator", "体检项目知识库、维护目录和引用，获准后发布飞书文档", "documents"),
        ("retro", "复盘分析员", "Retrospective Analyst", "分析返工和漏检，跟进改进效果", "optimizer"),
    ],
}


def lookup(folder, root, selector=None, *, strict=False):
    import role_skills
    _, _, info = role_skills.catalog(folder, root)
    if info["issue"]:
        if strict:
            raise ValueError(info["issue"])
        print(info["issue"], file=sys.stderr)
    query = (selector or "").strip().casefold()
    query = ALIASES.get(query, query)
    pr_review = query in {"pr-review", "pr review"}
    rows = []
    original = {key: name.casefold() for entries in ROLES.values() for key, name, *_ in entries}
    for group in info.get("skillTeams", info["teams"]):
        for role in group["roles"]:
            key, name, cards = role["id"], role["label"], role["cards"]
            if pr_review:
                if key not in {"reviewer", "approver"}:
                    continue
            elif query and query not in {group["id"], group["label"].casefold(), key.casefold(), name.casefold(),
                                         original.get(key), role["title"].casefold(), *cards}:
                continue
            # team/lead remain available to old callers as directory metadata only.
            row = dict(team=group["id"], lead=group["lead"], id=key, name=name, title=role["title"],
                       job=role["job"], cards=cards, coordinator=key in ("assistant", "project-manager"))
            if role.get("project"):
                row["path"] = f"workflow/roles/{key}.md"
            rows.append(row)
    return rows


def show(wf, selector, as_json):
    rows = lookup(wf.HERE / "cards", wf.ROOT, selector)
    if not rows:
        raise SystemExit("未找到该岗位。用 wf team roles 查看本项目已启用的岗位和卡名")
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if (selector or "").strip().casefold() in {"pr-review", "pr review"}:
        print("单独审 PR 用手动 /pr-review（Codex 用 $pr-review），目标分支不限。以下两个岗位分别处理任务内审和 main 审批。")
    groups = {**TEAMS, "project": "项目岗位", "ungrouped": "未分组岗位"}
    for r in rows:
        purpose = {"assistant": "协调岗位 · 成员委托", "project-manager": "协调岗位 · 仅项目 Leader"}.get(r["id"], "专业岗位")
        paths = r.get("path") or " / ".join(f"cards/{card}.md" for card in r["cards"])
        print(f"{groups[r['team']]} · {r['name']} ({r['title']}) · {purpose} · {r['job']} · {paths}")
