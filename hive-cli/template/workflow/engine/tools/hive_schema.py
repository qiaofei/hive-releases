"""Fields needed for local projections. Shared with read-only environment checks."""
NEEDS = ("版本", "需求池")
BUG = "Bug与优化"
TALK = "沟通"
TODO = "待办"
# Both spellings occur on real todo sheets. In either case the requester is next to review the delivery.
HANDED_IN = ("待确认", "待验收")
CHAIN = "链路"
STUDY = "调研"
SOURCES = (*NEEDS, TODO, TALK, BUG, CHAIN, STUDY)
TITLE = {"版本": "需求", "需求池": "需求", TODO: "标题", TALK: "标题", BUG: "原话", CHAIN: "链路", STUDY: "题目"}
REQUIRED = {
    "版本": ("编号", "需求", "状态", "负责人", "排期", "版本", "节点"),
    "需求池": ("编号", "需求", "状态", "负责人"),
    TODO: ("编号", "标题", "内容", "状态", "负责人", "提出人", "期望交付", "交付结果"),
    TALK: ("编号", "内容", "类型", "状态", "给谁", "提出人", "回复"),
    BUG: ("编号", "原话", "归属", "提出人", "处理状态"),
    CHAIN: ("编号", "链路", "阶段", "牵头人"),
    STUDY: ("编号", "题目", "状态", "负责人"),
}
