"""需求表的结构，纯数据（needs-lark.py 照它核表、写表）：七张表（反馈、待办两张 init 没有就建）· 核心列和期望类型 · 人名列 · 模块列 · 编号格式 · 状态 · 选项颜色。
类型照 lark-cli +field-list 返回的字段定义写：type 同名；单选、多选都是 select，用 multiple 分；关联的 link_table 写对方表名（线上是 table_id，
核的时候照 +table-list 换成表名）。表里没列在这的列都算项目自加的列。第一个键是工具展示的首列（沟通表在飞书里仍以内容为首列）。用 .py 是因为 install.sh 只拷 tools/*.py。"""

import os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lark_common import LEVEL, tone

TEXT, NUMBER, DATE, CHECK = {"type": "text"}, {"type": "number"}, {"type": "datetime"}, {"type": "checkbox"}
ONE, MANY = {"type": "select", "multiple": False}, {"type": "select", "multiple": True}

# 选项颜色：init 建表带上、已有的照改（只改颜色）。状态：等人拍橙 · 排着黄 · 在做蓝 · 在测青 · 卡住红 · 成了绿 · 不做了灰；分级越高越深（LEVEL）
WAIT, QUEUE, WORK, STUCK, DONE, OFF = (("Orange", "Lighter"), ("Yellow", "Lighter"), ("Blue", "Lighter"), ("Red", "Lighter"),
                                       ("Green", "Lighter"), ("Gray", "Lighter"))
REQ_COLORS = {"待确认": WAIT, "已确认": QUEUE, "进行中": WORK, "阻塞": STUCK, "待测试": ("Turquoise", "Lighter"), "待验收": WAIT,
              "验收未过": ("Carmine", "Lighter"), "已验收": DONE, "不做": OFF}
COLORS = {("版本", "状态"): REQ_COLORS, ("需求池", "状态"): REQ_COLORS, ("版本", "排期"): {"本版": WORK, "后续": QUEUE, "往期": OFF},
          ("链路", "阶段"): {"线索": ("Purple", "Lighter"), "待排": QUEUE, "在做": WORK, "做成": DONE, "搁置": OFF}, ("链路", "优先级"): LEVEL,
          ("调研", "状态"): {"待调研": QUEUE, "有结论": DONE, "不查了": OFF}, ("沟通", "状态"): {"开着": WAIT, "已回": WORK, "关了": OFF},
          ("反馈", "状态"): {"新": WAIT, "看过": WORK, "改了": DONE, "不改": OFF},
          ("待办", "状态"): {"待办": QUEUE, "进行中": WORK, "待确认": WAIT, "已完成": DONE, "已取消": OFF}, ("待办", "优先级"): LEVEL}


def link(to):
    return {"type": "link", "link_table": to}


TURN_COL = "轮到谁"  # 公式列（15.17.0）：状态一改自己就变，谁也不用填
NEED = {  # 版本 · 需求池共有
    "需求": TEXT, "编号": TEXT, "状态": ONE, TURN_COL: {"type": "formula"}, "负责人": ONE, "模块": MANY, "链路": link("链路"), "优先顺序": NUMBER,
    "验收场景": TEXT, "现状": TEXT, "还差什么": TEXT, "代码依据": TEXT, "怎么做": TEXT, "来源": TEXT, "前置": TEXT,
    "任务": TEXT, "进度": TEXT, "PR": TEXT, "验收证据": TEXT, "复核人": TEXT, "备注": TEXT, "沟通": link("沟通"),  # PR：PR 链接，一行一条（15.4.6）
    "计划开始": DATE, "计划完成": DATE, "更新时间": {"type": "updated_at"},
}
TABLES = {
    "版本": {**NEED, "版本": ONE, "排期": ONE, "节点": CHECK},  # 排过版本的都在这张：排期分本版 · 后续 · 往期
    "需求池": NEED,
    "链路": {"链路": TEXT, "编号": TEXT, "模块": ONE, "阶段": ONE, "牵头人": ONE, "参与人": MANY, "优先级": ONE, "涉及模块": MANY,
             "来源": TEXT, "现状与差距": TEXT, "做成的样子": TEXT, "调研": link("调研"),
             "版本里的需求": link("版本"), "需求池里的需求": link("需求池"),
             "本版进度": {"type": "formula"}, "全部进度": {"type": "formula"}},
    "调研": {"题目": TEXT, "编号": {"type": "auto_number"}, "类型": ONE, "状态": ONE, "来源": ONE, "决策": ONE, "负责人": ONE, "材料": TEXT, "结论": TEXT,
             "日期": DATE, "链路": link("链路")},
    "沟通": {"标题": TEXT, "内容": TEXT, "编号": TEXT, "类型": ONE, "给谁": MANY, "状态": ONE, "提出人": TEXT, "回复": TEXT, "备注": TEXT,
             "上一轮": link("沟通"),  # 单向，连本表
             "版本里的需求": link("版本"), "需求池里的需求": link("需求池"), "日期": {"type": "created_at"}},
    "反馈": {"内容": TEXT, "编号": {"type": "auto_number"}, "类型": ONE, "关于": ONE, "状态": ONE, "提出人": TEXT, "处理": TEXT,
             "日期": {"type": "created_at"}},  # 人对 AI 和流程的夸 · 吐槽：没有给谁、不进开工一屏，复盘读（15.4.14 从沟通拆出来）
    "待办": {"标题": TEXT, "编号": {"type": "auto_number"}, "负责人": ONE, "截止日期": DATE, "优先级": ONE, "状态": ONE, TURN_COL: {"type": "formula"},
             "内容": TEXT, "期望交付": TEXT, "交付结果": TEXT, "备注": TEXT, "提出人": TEXT, "创建日期": {"type": "created_at"}, "完成日期": DATE,
             "关联沟通": link("沟通"), "版本里的需求": link("版本"), "需求池里的需求": link("需求池")},
}
FILL = {("沟通", "标题"): "一句话点明什么事。背景、影响、约定和下一步写在「内容」，保留关键原话、日期和链接。",
        **{(t, "备注"): "一条一行往后加，写上日期和名字，如「12-24 小王：先不做，等试点反馈」。不改别人写的。"
           for t, cols in TABLES.items() if "备注" in cols},
        **{(t, TURN_COL): "这一步归哪个岗位。状态一改自动变，不用填。" for t, cols in TABLES.items() if TURN_COL in cols}}  # init 给老表补的列 → 写在飞书列上的说明
FEEDBACK = [  # init 建反馈表用的列定义（+table-create --fields，第一列是首列）；编号前缀 FK-
    {"name": "内容", "type": "text"},
    {"name": "编号", "type": "auto_number", "style": {"rules": [{"type": "text", "text": "FK-"}, {"type": "incremental_number", "length": 3}]}},
    {"name": "类型", "type": "select", "multiple": False, "options": [{"name": "夸"}, {"name": "吐槽"}]},
    {"name": "关于", "type": "select", "multiple": False, "options": [{"name": "工作流"}, {"name": "建模"}, {"name": "别的"}]},
    {"name": "状态", "type": "select", "multiple": False, "options": [{"name": x, **tone(c)} for x, c in COLORS["反馈", "状态"].items()]},
    {"name": "提出人", "type": "text"},
    {"name": "处理", "type": "text"},
    {"name": "日期", "type": "created_at", "style": {"format": "yyyy/MM/dd"}},
]
NEED_TABLES = ("版本", "需求池")
READONLY = ("lookup", "formula", "auto_number", "created_at", "updated_at", "created_by", "updated_by", "button")  # 传了就拒，挪行不带、不比
# （真飞书往前七类写是 rc 0、悄悄丢掉那格，不能指望它拒；button 不支持写）

PEOPLE = {"版本": ("负责人",), "需求池": ("负责人",), "链路": ("牵头人", "参与人"), "调研": ("负责人",), "沟通": ("给谁",), "待办": ("负责人",)}  # 选项照 [owners] 的人名
MODULES = {"版本": ("模块",), "需求池": ("模块",), "链路": ("模块", "涉及模块")}  # 选项照 [owners] 的模块名

ID = {"版本": "NO.%03d", "需求池": "NO.%03d", "链路": "S%02d", "沟通": "R-%03d"}  # 同一格式的表共一串号；调研、反馈、待办用表自己的自动编号，工具不发

STATUS_COL = {"版本": "状态", "需求池": "状态", "链路": "阶段", "调研": "状态", "沟通": "状态", "反馈": "状态", "待办": "状态"}  # list --status 筛的列
STATUS = {
    "需求": ("待确认", "已确认", "进行中", "阻塞", "待测试", "待验收", "验收未过", "已验收", "不做"),  # 待测试：做完等测（15.17.0 从待验收里拆出来）；待验收：测过了等验收
    "链路": ("线索", "待排", "在做", "做成", "搁置"),
    "调研": ("待调研", "有结论", "不查了"),
    "沟通": ("开着", "已回", "关了"),
    "待办": ("待办", "进行中", "待确认", "已完成", "已取消"),
    "反馈": ("新", "看过", "改了", "不改"),
    "排期": ("本版", "后续", "往期"),  # 版本表的排期列（不是状态列，init 照它补选项）
}
# 一条流水线：每个状态只归一个岗位，结束的状态不归谁。空着的待办、bug 当刚记下的。hive 有一份同样的（pilot/orca-team/duty/turns.py），tests/engine 核两份一致
TURN = {
    "需求": {"待确认": "产品经理", "已确认": "项目经理", "进行中": "技术负责人", "阻塞": "项目经理", "待测试": "测试负责人", "待验收": "产品经理", "验收未过": "技术负责人"},
    "待办": {"": "负责人", "待办": "负责人", "进行中": "负责人", "待确认": "产品经理"},
    "Bug与优化": {"": "产品经理", "新": "产品经理", "已排": "技术负责人", "重开": "技术负责人", "待验收": "测试负责人"},
}
PM = "产品经理"  # set --by 产品经理：测过了，由它对照原需求验收。人的名字照旧认
AI_PASSED = f"{PM}（AI）验收过了"  # 进度里那句，收版本照它挑出来给人抽查。hive 写的也是这句
REVIEW_SOURCE = "AI 产品评审"
RESEARCH = {"来源": ("用户", "团队", "客户", REVIEW_SOURCE), "决策": ("待讨论", "采纳", "暂缓", "不采纳", "已转需求")}
SEED = {("版本", "排期"): STATUS["排期"],  # init 给这几列补缺的选项（表里别的选项不动）
        **{(t, "状态"): STATUS["需求"] for t in NEED_TABLES},
        ("调研", "类型"): ("复盘", "提案", "待弄清", "报告", "原型"),
        **{("调研", c): opts for c, opts in RESEARCH.items()},
        ("沟通", "类型"): ("提问", "知会", "催办"),
        ("待办", "状态"): STATUS["待办"], ("待办", "优先级"): ("高", "中", "低"),
        **{("反馈", f["name"]): tuple(o["name"] for o in f["options"]) for f in FEEDBACK if f.get("options")}}  # 人自己建的反馈表照补


def turn(table, state, tested=True):
    """这个状态轮到哪个岗位。需求写着「待验收」却缺验收证据或复核人的（15.17.0 之前做完就写它）还没测过，先归测试负责人。"""
    fam = "需求" if table in NEED_TABLES else table
    return TURN[fam].get("待测试" if fam == "需求" and state == "待验收" and not tested else state, "")


def turn_field(table):
    """「轮到谁」的列定义：和 turn() 同一张对照表。"""
    fam = "需求" if table in NEED_TABLES else table
    col, who = f"[{STATUS_COL.get(table, '处理状态')}]", TURN[fam]
    rule = f"SWITCH({col}," + "".join(f'"{s}","{w}",' for s, w in who.items() if s) + '"")'
    if "" in who:
        rule = f'IF(ISBLANK({col}),"{who[""]}",{rule})'
    if fam == "需求":
        rule = f'IF(AND({col}="待验收",OR(ISBLANK([验收证据]),ISBLANK([复核人]))),"{who["待测试"]}",{rule})'
    return {"name": TURN_COL, "type": "formula", "expression": rule, "description": "这一步归哪个岗位。状态一改自动变，不用填。"}


def todo_fields(owners, ids):
    """init 建待办表。需求两头的反向列都叫「待办」，move 挪需求时关联跟着走。公式列建完另补。"""
    fields = []
    for name, spec in TABLES["待办"].items():
        if spec["type"] == "formula":
            continue
        f = {"name": name, **spec}
        if spec["type"] == "select":
            choices = owners if name == "负责人" else SEED["待办", name]
            f["options"] = [{"name": x, **tone(COLORS.get(("待办", name), {}).get(x))} for x in choices]
            if name != "负责人":
                f["default_value"] = ["待办" if name == "状态" else "中"]
        elif spec["type"] in ("datetime", "created_at"):
            f["style"] = {"format": "yyyy-MM-dd"}
        elif spec["type"] == "auto_number":
            f["style"] = {"rules": [{"type": "text", "text": "DB-"}, {"type": "incremental_number", "length": 3}]}
        elif spec["type"] == "link":
            f["link_table"] = ids[spec["link_table"]]
            if spec["link_table"] in NEED_TABLES:
                f.update(bidirectional=True, bidirectional_link_field_name="待办")
        fields.append(f)
    return fields
