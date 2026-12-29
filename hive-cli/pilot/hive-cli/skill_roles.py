"""按岗位职责排列的建议。只匹配内置 Skill 和已核实来源的推荐包。

同名的内置版和推荐版共用一条建议。岗位 ID 覆盖该岗的所有卡，
建议本身不安装 Skill，也不改变岗位的工具、授权或派工范围。
"""

# 分给岗位后默认按需使用。这几项例外，要人点名：前三项会叫来别家 AI 或停下来问人，
# 后两项是给人单独打的入口，任务里的审查和评审已由岗位卡规定。面板里可逐岗改。
ON_REQUEST = {"roundtable", "grilling", "ambition-upgrade", "pr-review", "product-review"}


def default_mode(name):
    return "manual" if name in ON_REQUEST else "auto"


RECOMMENDATIONS: dict[str, tuple[str, ...]] = {
    # 产品。由 PM 定目标和取舍，研究员查证，分析师整理待决项和可验收的行为。
    "pm": ("grilling", "sharpen", "oil-ux", "ambition-upgrade", "roundtable"),
    "researcher": ("research-for-me", "ui-research", "sharpen"),
    "requirements": ("to-questionnaire", "reframe", "principle-test-behavior-not-implementation"),
    "designer": ("oil-ux", "prototype", "frontend-design", "ui-research", "apple-design"),
    "product-review": ("product-review", "break-ui", "principle-prove-it-works"),

    # 开发。把动手修改的建议留给开发工程师，实测和独立审查各自查证。
    "tech-lead": ("architect", "blast-radius", "principle-attack-the-premise", "roundtable"),
    "spec-writer": ("technical-writing", "architect"),
    "developer": ("diagnosing-bugs", "tdd", "principle-fix-root-causes",
                  "fix-layout-shift", "vercel-react-best-practices"),
    "qa": ("break-ui", "principle-prove-it-works"),
    "reviewer": ("pr-review", "blast-radius", "principle-test-behavior-not-implementation",
                 "vercel-react-best-practices"),
    "approver": ("pr-review", "blast-radius"),
    "integrator": ("blast-radius", "principle-prove-it-works"),
    "reporter": ("technical-writing", "unslop"),

    # 测试。分析师先定判据，环境岗核样本和复位说明，专项按委托核实际结果。
    "test-lead": ("blast-radius", "principle-test-behavior-not-implementation", "benchmark-checklist"),
    "test-analyst": ("principle-test-behavior-not-implementation", "break-ui"),
    "test-preparer": ("principle-prove-it-works", "technical-writing"),
    "test-runner": ("break-ui", "principle-prove-it-works"),
    "test-reviewer": ("principle-prove-it-works", "principle-test-behavior-not-implementation"),
    "security-tester": ("principle-test-behavior-not-implementation", "principle-prove-it-works"),
    "performance-tester": ("benchmark-checklist", "principle-prove-it-works"),

    # 助理。巡视员仅需飞书背景，发送与去重仍由岗位卡指定的 patrol 工具处理。
    "assistant": ("lark", "handoff", "sharpen"),
    "project-manager": ("handoff", "to-questionnaire", "grilling", "lark"),
    "watcher": ("handoff", "principle-prove-it-works"),
    "patrol": ("lark",),
    "documents": ("technical-writing", "lark", "unslop"),
    "retro": ("correct", "principle-attack-the-premise"),
}
