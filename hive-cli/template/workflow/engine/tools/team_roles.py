"""AI Team 组织目录。列出职责及现有卡入口，不改变开发会话的成员范围。"""
import json

TEAMS = {"product": "产品团队", "dev": "开发团队", "test": "测试团队", "shared": "助理团队"}

LEADS = {"product": "pm", "dev": "tech-lead", "test": "test-lead", "shared": "assistant"}
# 旧名称只参与查找。班次、交接和已有脚本仍使用原 ID。
ALIASES = {
    "pr审批人": "approver",
    "共用岗位": "shared", "协作支持组": "shared", "助理组": "shared", "support": "shared",
    "值班员": "watcher", "守望者": "watcher", "守夜人": "watcher", "值班协调员": "watcher", "duty coordinator": "watcher",
    "交付助理": "watcher", "delivery assistant": "watcher",
    "测试数据与环境工程师": "test-preparer", "test data & environment engineer": "test-preparer",
    "巡视": "patrol", "催办": "patrol",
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
        ("approver", "PR 审批人", "PR Approver", "仅接本人或值守员委托，独立审 main PR，另获授权才提交，不合并", "approver"),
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
        ("assistant", "助理", "Assistant", "/hive 的默认入口。查记待办和沟通，协调项目知识库建设，专业工作转交对应团队", "assistant"),
        ("project-manager", "项目经理", "Project Manager", "助理转交项目规划，也可用 /hive 项目 直达。和 Leader 推演跨版本交付，确认后维护共同规划、跟进里程碑", "project-manager"),
        ("watcher", "值守员", "Watcher", "协同值班报重点，小修直接做、有取舍先问。自动值班按授权修到 PR。能自己做多少看等级 L1 到 L5，一直值到你叫停", "nightwatch"),
        ("patrol", "巡视员", "Patrol", "人叫了才看派出去的活卡在谁手上，到期、提问没回、派了没认、做完没验收的发催办，同一件不重复催", "patrol"),
        ("documents", "文档管理员", "Documentation Coordinator", "体检项目知识库、维护目录和引用，获准后发布飞书文档", "documents"),
        ("retro", "复盘分析员", "Retrospective Analyst", "分析返工和漏检，跟进改进效果", "optimizer"),
    ],
}


def show(selector, as_json):
    query = (selector or "").strip().casefold()
    query = ALIASES.get(query, query)
    pr_review = query in {"pr-review", "pr review"}
    rows = []
    for team, entries in ROLES.items():
        for key, name, title, job, cards in entries:
            if pr_review:
                if key not in {"reviewer", "approver"}:
                    continue
            elif query and query not in {team, TEAMS[team], key, name.casefold(), title.casefold(), *cards.split()}:
                continue
            rows.append(dict(team=team, lead=LEADS[team], id=key, name=name, title=title, job=job, cards=cards.split()))
    if not rows:
        raise SystemExit("未找到该岗位。用 wf team roles 查看团队、岗位名和卡名")
    if as_json:
        print(json.dumps(rows, ensure_ascii=False, indent=2))
        return
    if pr_review:
        print("单独审 PR 用手动 /pr-review（Codex 用 $pr-review），目标分支不限。以下两个岗位分别处理任务内审和 main 审批。")
    names = {key: name for entries in ROLES.values() for key, name, *_ in entries}
    for r in rows:
        if r["id"] == r["lead"]:
            lead = "团队负责人"
        elif r["team"] == "shared":  # 助理团队的岗位照旧能直接找，几件事相连才由助理排
            lead = f"按需直接调用，多项相连由{names[r['lead']]}协调"
        else:
            lead = f"由{names[r['lead']]}统筹"
        print(f"{TEAMS[r['team']]} · {r['name']} ({r['title']}) · {lead} · {r['job']} · "
              + " / ".join(f"cards/{card}.md" for card in r["cards"]))
