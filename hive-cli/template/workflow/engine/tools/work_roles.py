"""Built-in Work capabilities. These are engine operations, never project-provided commands."""

# The optional input is a structured field, never a Python expression or a command.
OPERATIONS = {
    "inspect": ("巡视本机工作", "", "只读同仓记录，列出未结和待核实项"),
    "file": ("等文件并核对", "path", "核对项目内普通文件，按读回版本交件"),
    "timer": ("等到指定时间", "at", "到时复查，不把超时当同意"),
    "document": ("整理交付文档", "", "只写本机新文档，读回核对，不发布"),
}
TOOLS = {key: value[0] for key, value in OPERATIONS.items()}
# Never dispatch retired IDs, including on older projects.
EXCLUDED = {"nightwatch", "watcher", "patrol", "setup", "approver"}
LABELS = {
    "assistant": "项目助理", "researcher": "产品研究员", "requirements": "需求分析师", "pm": "产品经理",
    "project-manager": "项目经理", "tester": "测试负责人", "designer": "交互设计师", "documents": "文档管理员",
    "reviewer": "代码审查员", "product-review": "产品评审员", "optimizer": "复盘分析员", "manager": "探索与版本",
    "human": "本人", **TOOLS,
}


def profile(cards, direct):
    """Read-only display metadata. Live eligibility is checked at dispatch, never from this profile."""
    keys = set(cards)
    if keys & direct:
        return dict(mode="work", tools=list(TOOLS.values()))
    if keys & EXCLUDED:
        return dict(mode="special", tools=[])
    return dict(mode="team", tools=[])
