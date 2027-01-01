#!/usr/bin/env python3
"""需求表 · 飞书多维表格：版本 · 需求池 · 链路 · 调研 · 待办 · 沟通 · 反馈七张表（表名、核心列、类型见 needs_schema.py），子进程调 lark-cli base … --as user。

  needs-lark.py init                                         核七张表、核心列和类型，逐条报；别的都对才补缺的待办表、反馈表、沟通「标题」、调研「来源」「决策」、版本 · 需求池 · 沟通 · 待办的「备注」和
                                                             版本 · 需求池 · 待办的公式列「轮到谁」（15.17.0，照状态自己变），不改旧行；
                                                             都在才照 [owners] 补人名和模块选项、补排期 · 调研类型和评审选项 · 待办状态和优先级 · 反馈三列的选项，状态 · 分级列照模板上色（只改颜色），
                                                             待办表配三个页签，沟通表配「开着」「关了」、总看板补沟通、待办、调研指标卡（needs_views.talk，做不成只说一句）
                                                             （有一个模块列和 [owners] 是两套词就什么都不补、人名也不补，退出码非 0）
  needs-lark.py mine    [--owner 名] [--all] [--read-only]   开工一屏（--read-only 不接提醒），三大段：要我做的（我的待办 · 我安排给别人的待办 · 给我的沟通 · 本版节点日期 · 本版我的需求 · 需求池里归我的 · 等我认的 ·
                                                             归我或没人认的 bug（[test] tool 读，逐条）· 等我看修好没的 bug · 我的待调研 · 我牵头没拆的链路）·
                                                             在等别人的（我发出去还开着的提问 · 等测试 · 等人收 · 我修的等提出人看的 bug）·
                                                             表里不对的（每条带怎么办，--all 查全表；需求来源写了「bug #n」、bug n 还是新的也报，用 bug 段读的那份）
  needs-lark.py list    <表> [--owner 名] [--status a,b] [--id 编号 | record_id] [--ver 版本名] [--all]
                                                             --owner：需求 · 调研 · 待办 = 负责人，链路 = 牵头人或参与人，沟通 = 同 mine 第 1 段，反馈 = 提出人；--status：链路是阶段、别的是状态；
                                                             需求池默认不出已验收、不做；版本默认只出本版，--ver 出那一版，--all 全出；需求不出往期；--id 竖排全部核心列、关联带对方首列；备注只在 --id 出，有字才出
  needs-lark.py add     <表> <json 文件 | -> [--note]         编号工具发（撞号读回换号）；需求默认进需求池、状态待确认，add 版本自动带本版名、排期本版（没有本版拒），
                                                             链路默认线索、调研默认待调研、反馈默认新；一行不过整批不写。JSON 是一个数组、每行一个对象、键是列名：
                                                             [{"需求": "能搜", "链路": "S35", "模块": "案件,往来"}]；待办 · 沟通 · 反馈要带 "提出人": "claude by <你>"
                                                             调研来源「AI 产品评审」的提案从「待讨论」开始，报告、原型和待弄清不填决策。
                                                             沟通只留档用 --note，一次写入「关了」，给谁和类型留空。人名写在内容里。明确发送的提问或知会用普通 add。
                                                             待办另写负责人、期望交付，可带截止日期 YYYY-MM-DD、优先级（默认中）、关联沟通 R-001。待办和沟通都写「标题」一句话点明事情，「内容」详写背景、影响、约定和下一步，保留关键原话、日期和链接
  needs-lark.py set     <表> <编号 | record_id>[,<编号>…] <列>=<值> | <列>+=<值>… [--by 人名]
                                                             逗号隔开几个编号（全角也认，重复的去掉）= 这几行写一样的值，只给待办 · 沟通 · 反馈，别的表一条一条改；
                                                             每行照单条全核，有一行找不到或不过一行都不写，都过了一次写完；
                                                             值写空 = 清掉；值有空格的整个参数加单引号；待办改待确认要有交付结果，退回写备注；提出人可直接改已完成（自动填完成日期），取消或重开也可不写说明；
                                                             做完写 状态=待测试；测试负责人测过，状态=待验收 要一起写 验收证据=… 复核人=…，证据写着没测到的拒（界面上的原文放进「」）；
                                                             卡住写 状态=阻塞，没过写 状态=验收未过，一起带上 还差什么+=…；
                                                             状态=已验收 要带 --by：--by 产品经理（测过了，没做这条的会话对照原需求验过，只改状态和备注，进度接「<日期> 产品经理（AI）验收过了」），
                                                             或 --by <人名>（[people] 里的、在对话里明说这条过了的人，进度接「<日期> <人名> 说验收过了」）；
                                                             += 接在旧值后面，只给需求的任务 · 进度 · 还差什么 · 来源 · PR、链路的来源 · 现状与差距 · 做成的样子、调研的结论、反馈的处理、需求 · 沟通 · 待办的备注；
                                                             备注一条一行：'备注+=12-24 felix：先不做，等试点反馈'，用 = 会盖掉别人写的；
                                                             调研 决策=已转需求 会核对需求「来源」里的「调研 DY-xxx」，自动把对应需求编号接到结论；
                                                             需求的 进度+= 不是日期打头的，工具在前面补今天（团队时区）；
                                                             多选列 += 是加选项（参与人+=lydia）；关联写对方编号（链路=S35）；待办、沟通连需求写 需求=NO.004,NO.012
  needs-lark.py move    <编号…> --to 版本|需求池 [--ver 版本名] [--note 话]
                                                             唯一会删行的：新行建好读回对上、旧行没人动、对面的反向列连上新行才删旧行，任一步不对就停、不删；
                                                             进度自动追加「<日期> 排进 <版本>」或「<日期> <版本> 收回需求池」（--note 接在后面）；
                                                             不带 --ver 排进本版：要有负责人、链路线索 / 待排改在做；--ver 给的不是本版名就排进那个后续版本（排期写后续，
                                                             链路阶段不动）；没有本版拒（表里也没有后续的行就照 --ver 开第一版、排期写本版）；已在版本表的原地改版本 · 排期，
                                                             往期的排回来是重开；进行中 · 阻塞 · 待测试 · 待验收 · 验收未过的不能回需求池、不能排到后面；往期的不回需求池；
                                                             中途停了照提示重跑（方向照进度里那句认、进后续的带 --ver，--note 不用带一样的）；挪完末行打排这版的人（该知会谁）；
                                                             排进后续版本时按版本号起页签的表加个「后续 <版本名>」页签（needs_views.add_tab，做不成只说一句）；新版本名先补进「版本」列的选项
  needs-lark.py progress <NO.号> [--check <文件 | ->] [--run <轮次目录>]   只读一条需求。--check 用原件核对当前范围、任务和验收，预览变化和核对码
  needs-lark.py deliver <NO.号> <文件 | -> --expect <核对码> [--run <轮次目录>]   按预览回写本版一条，见 pm-delivery.md。不会签收或通知
  needs-lark.py review  [--owner 名] [--module 模块] [--chain S号] [--ver 版本名 | --all | --id NO.号]
                                                             产品评审选题，只读。本版有交付线索的需求，--all 含往期和需求池，--id 点查不限制交付状态。只给目标和核查线索，不给验收答案
  needs-lark.py trace   <S号 | NO.号 | DY-号>                 只读，查同链路的调研决定、各版需求和验收证据，按来源补直接关联。点查 NO. 号同时给该条验收场景
  needs-lark.py basis   <PR 链接或 #号>…                     测试依据（qa-inc 写卡前读）：版本 · 需求池「PR」列写着这几个 PR 的需求（往期的也算），带验收场景 · 还差什么
                                                             和挂的链路的做成的样子，出 JSON 数组；只读。给链接的认那个仓的那个号，只给 #号 的认任何仓的那个号
  needs-lark.py basis   --module 模块[,模块] [--ver 版本名]    全量巡检按版本和模块读需求及全部关联链路。默认取唯一的本版，不混入往期或需求池
  needs-lark.py version [--ver <版本名>] [--node <节点名> <列>=<值>…]
                                                             不带参：本版名（没有本版照打、说一句）· 节点和负责人 · 各状态几条 · 每人在做 / 阻塞 / 等测试 / 等人收 / 验收未过 ·
                                                             本版需求连着的没结束的待办 · 后续版本各几条 · 本版测试（[test] tool 按所属版本数 Bug与优化 · 测试用例两张表）；
                                                             --ver 只看指定版的节点（含往期），节点按计划完成排，没定的排最后。
                                                             --node 改本版或 --ver 指定版的节点，没有就建（新版本排后续，往期只读），只许写 计划开始 · 计划完成 · 进度 · 负责人。
  needs-lark.py version --close [新版本名] [--backup-only]    不带名看收口清单，只读，带 30 条抽查（AI 收的需求和复测关掉的 bug 里随机抽）。带名先把整份多维表格复制到「收版备份」文件夹，再收本版。加 --backup-only 只备份。
                                                             做完的记往期，没做完的带到新版，后续那版转本版，沿用提前排的节点，一行都没有才照旧版建，
                                                             版本表页签和总看板的卡换到新版（needs_views.switch），没关的 bug（处理状态不是已修 · 不修）所属版本改成新版
                                                             （[test] tool 的 set Bug与优化 <编号,…>）；这两样做不成只说一句；停了重跑同一条接着做
  needs-lark.py patrol  [--send <claude|codex|gemini> [<编号>…]]
                                                             巡视（15.15.4）：我派出去的活卡在谁手上。该催的：我提的待办今天 · 明天到期或逾期 · 我提的提问开着满两天；我是排这版的人
                                                             再加本版需求计划完成到期 · 待确认满两天 · 等测试满两天（照更新时间）。只报不催：每人手上几件 · 进度三天没动 · 阻塞 · 下个节点 ·
                                                             没人认的高严重度 bug · 等我收的。不带 --send 只读；--send 每件写一条催办（沟通类型「催办」，给谁一人，提出人 <AI> by <我>（巡视），
                                                             标题「<编号> <名字> · <卡在哪>」），表里已有同一件同一个卡点的催办就不发（谁发的都算）；带编号只发这几件；「催办」选项没有先补
  needs-lark.py ref     [<表>…] [--chain S<号>] [--need 编号] [--module 模块] [--json]（JSON 输出全部匹配行，供 qa-inc 读）
                                                             只读「参考」里的规则表（[test] ref 配表名；没配说一句就完，15.4.15）：不给表名读 ref 里全部；
                                                             --chain 带上这条链路的模块，--need 带上这条需求的模块和链路；每张表照最贴的一样筛：连着这条需求的行 →
                                                             连着这条链路的 → 这些模块的（「模块」列），头一样有行就用它、标题写照哪样；三样都不沾的表（分级标准这类）整张出；
                                                             一张出来超过 40 行的只说行数、叫加筛选；从不写表

表 = 版本 | 需求池 | 需求（两张一起）| 链路 | 调研 | 待办 | 沟通 | 反馈，按表名找、不认 table_id；「当前版本」（15.3.0 之前的名）照认作版本。
版本表放所有排过版本的需求，「排期」列分本版 · 后续 · 往期；本版名 = 排期是本版的行的「版本」，只许一个（收版本做到一半时是两个，各动作叫人重跑）。
版本 · 排期 · 节点只由工具写。表的链接读 workflow/config.toml [test] base（和测试记录同一份多维表格；不读 config.local.toml），每个动作都能加 --base <链接> 覆盖
（自测和冒烟用）。要先装 lark-cli 并 `lark-cli auth login`。人名、选项不分大小写，写进表照表里的写法；时间一律按 [test] tz（团队时区，
缺省 Asia/Singapore，不看本机时区）：更新时间照它显示，日期照列的格式显示，写 2026-12-20（列带时刻的可写 2026-12-20 10:00），工具写的日期也照它。
状态照一条流水线走（15.17.0）：待确认 → 已确认 → 进行中 → 待测试 → 待验收 → 已验收，没过改「验收未过」写明还差什么，回到做的人。每个状态归哪个岗位见 needs_schema.TURN。
add · set 拒写的：编号 · 已验收（set 带 --by 的除外）· 没测过就写待验收 · 选项外的值 · 模块不在 [owners] · 改成某状态缺它要的格（只在这次改了状态或改空那格时核）·
把排在后续 / 往期的改成进行中 · 阻塞 · 待测试 · 待验收 · 验收未过 · 需求没挂链路 ·
链路重名或没模块 · 提问 · 催办的给谁不是一个人 · 用沟通记待办 · 知会 · 催办写已回 · 反馈改成看过 · 改了 · 不改而处理空着 · 提出人不是「<AI> by <认出的你>」· 节点行；改了别人当前置的行只提醒。
"""
import argparse, hashlib, json, os, re, subprocess, sys, time
from collections import Counter
from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from records_common import check_mods, conf, conf_path, die, md, modules, numbers, split_mods
from hive_schema import HANDED_IN
from lark_common import add_fields, add_options, find, items, lark, names, paint, plain, records, throttled, token, two_words
from needs_identity import TOOK, author, folks, inbox, me, one, person, state, thisver
from needs_backup import backup
from needs_schema import (AI_PASSED, COLORS, FEEDBACK, FILL, ID, MODULES, NEED, NEED_TABLES, PEOPLE, PM, READONLY, RESEARCH, REVIEW_SOURCE, SEED, STATUS,
                          STATUS_COL, TABLES, TURN_COL, todo_fields, turn, turn_field)
from needs_views import add_tab, behind, switch, talk, todo as todo_views, views
from needs_notify import notify
import pm_delivery as pm
from pm_delivery import CHECKING, phase

UNSET = "没开需求表：要飞书多维表格，链接填 workflow/config.toml [test] base（和测试记录同一份）"
NONE = "没开需求表：[test] base 那份多维表格里还没建（版本 · 需求池 · 链路 · 调研 · 沟通五张表由人建，表名和列见 tools/needs_schema.py），建了就开"
ZONE = ZoneInfo("Asia/Singapore")  # 团队时区：main 照 [test] tz 换
STOP = {}  # move · version --close 做到第几步（say · step · redo）：Ctrl-C 时打「停在第几步：重跑…」
CUT = 60  # list 的长文本截到几个字；mine 的沟通内容：要回的截 80、只看的截 200
TITLE = 16  # 编号后面带的需求名截到几个字
BUGS = 15  # mine 归我的 bug 最多列几条（高的在前），多的说一句
HEAD_BUG = "## 归我或没人认的 bug\n"
OPEN = ("进行中", "阻塞", *CHECKING, "验收未过")  # 只该在本版里的状态
DONE = ("已验收", "不做")  # list 需求池默认不出（和页签一致）
NODE_COLS = ("计划开始", "计划完成", "进度", "负责人")  # version --node 只许写这几格
ALIAS = {"当前版本": "版本"}  # 15.3.0 之前的表名，命令行照认
NOW, LATER, PAST = STATUS["排期"]  # 版本表的排期：本版 · 后续 · 往期
WAIT = float(os.environ.get("NEEDS_LARK_WAIT", "2"))  # 写完读不到时隔几秒重读（飞书异步生效）；自测设 0
SLOW = "：一条要几十秒（每步读回核对）"  # move 头一行进度提示带上，只说一次
APPEND = {"需求": {"任务": ",", "进度": "\n", "还差什么": "\n", "来源": "\n", "PR": "\n", "备注": "\n"}, "链路": {"来源": "\n", "现状与差距": "\n", "做成的样子": "\n"},
          "调研": {"结论": "\n"}, "反馈": {"处理": "\n"}, "沟通": {"备注": "\n"}, "待办": {"备注": "\n"}}  # 列+= 只给这几列：接在旧值后面（任务是 /hive 短名，逗号隔开）；多选列 += 另算，是加选项
NEEDS = {"已确认": ("负责人", "验收场景"), "进行中": ("任务", "验收场景"), "待测试": ("任务",), "待验收": ("任务",), "有结论": ("结论",),  # 改成这个状态要先有的格；怎么算做好（验收场景）派之前就要写（15.17.0）
         **dict.fromkeys(("看过", "改了", "不改"), ("处理",))}  # 反馈：哪次复盘看的、改了什么或为什么不改
NOTIFY = ("需求", "验收场景", "负责人")  # 改了这些（或改成不做），把它当前置的行该知会
CLASH = "{} 重号：版本、需求池各一行，是两条不同的需求：先在表里把其中一行的编号改掉（mine --all 给了空着的号）"
NEED_LINKS = ("版本里的需求", "需求池里的需求")  # 待办、沟通对外只认一个键「需求」，照编号在哪张表分到这两列
TODO_DONE = ("已完成", "已取消")
MINE = tuple(t for t in TABLES if t != "反馈")  # mine 读的表：反馈只由复盘读（老表还没建也不挡开工一屏）
PREFIX = "DY-"  # 调研编号的前缀：和需求的 NO. 分开；15.4.0 是 D-，和下游项目自己的决策编号 D-xxx 同名，15.4.1 改 DY-
SHUT = ("已修", "不修")  # bug 关了的处理状态；别的（空 · 新 · 已排 · 重开 · 待验收）收版本带到新版
REF_CAP = 40  # ref：一张参考表出来超过这么多行就只说行数（功能基线整张 128 行、8 万多字）
NUDGE = "催办"  # 沟通的一种（15.15.4）：巡视发的，一件一行，标题「<编号> <名字> · <卡在哪>」，同一件同一个卡点表里有了就不再发
WAITED = 2  # 巡视：提问没回 · 待认领 · 等测试满几天才催
SAMPLE = 30  # 收版本：从 AI 收的里随机抽几条给人看（Felix 12-25 定）
STILL = 3  # 巡视只报：在做的需求进度几天没动
HANDLE = re.compile(r"(DB-\d+|NO\.\d+|R-\d+)(?!\d)")  # 催办标题打头的编号：待办 · 需求 · 沟通
AIS = ("claude", "codex", "gemini")


def kind(f):
    if f.get("type") == "select":
        return "多选" if f.get("multiple") else "单选"
    return f"关联 → {f.get('link_table')}" if f.get("type") == "link" else "公式" if f.get("type") == "formula" else f.get("type")


def init(base, owners):
    if not owners:
        die("先配 config.toml [owners]：人名和模块选项照它补")
    ids = {x["id"]: x["name"] for x in items(lark("+table-list", "--base-token", base))}
    have = {t: fields(base, t) for t in TABLES if t in ids.values()}
    bad = [f"缺表「{t}」" for t in TABLES if t not in have and t not in ("反馈", "待办")] + [b for t in have for b in shape(t, have[t], ids, before_init=True)]
    if "待办" not in have and any("待办" in have.get(t, {}) for t in NEED_TABLES):
        bad.append("需求表已有人建的「待办」列，先改名，给新表的反向关联列留出名字")
    if bad:
        die("需求表的结构和引擎要的不一样，什么都没改（建表、建列、改类型由人在表里做）：\n" + "\n".join(f"  {b}" for b in bad))
    odd = [c for t, names in MODULES.items() for c in names if two_words(t, c, have[t][c], modules(owners))]  # 先核完再写：有一列两套词就什么都不补
    if odd:
        die(f"没核过：{len(odd)} 个模块列和 [owners] 是两套词，什么都没补（人名也没补）：照上面「要人改」几行改好再跑 init")
    said, rows = 0, {}
    missing = [{"name": c, **TABLES["调研"][c], "options": [{"name": name} for name in opts]}
               for c, opts in RESEARCH.items() if c not in have["调研"]]
    if missing:
        lark("+field-create", "--base-token", base, "--table-id", "调研", "--json", json.dumps(missing, ensure_ascii=False))

        def check_research():
            have["调研"] = fields(base, "调研")
            return shape("调研", have["调研"], ids)

        if bad := again(check_research):
            die("补调研列后读回不对，核实后重跑 init：" + "、".join(bad))
        print("+ 调研表加了单选列：" + "、".join(f["name"] for f in missing))
    for t, live in have.items():  # 逐张补，读回对了再下一张：半路断了重跑，只补还缺的
        lack = [turn_field(t) if c == TURN_COL else {"name": c, **TABLES[t][c], "description": about} for (tab, c), about in FILL.items() if tab == t and c not in live]
        if not lack:
            continue
        add_fields(base, t, lack)
        if bad := again(lambda t=t: shape(t, fields(base, t), ids)):
            die(f"给{t}补列后读回不对，核实后重跑 init：" + "、".join(bad))
        for f in lack:
            print(f"+ {t}表加了" + ("公式列「轮到谁」（状态一改自己变，不用填，可在飞书拖到「状态」旁边）" if f["name"] == TURN_COL else
                                 f"文本列「{f['name']}」（旧行没动{'，可在飞书拖到「内容」旁边' if f['name'] == '标题' else ''}）"))
    if "反馈" not in have:  # 人对 AI 和流程的夸 · 吐槽，15.4.14 从沟通拆出来：新表没有数据，init 直接建
        lark("+table-create", "--base-token", base, "--name", "反馈", "--fields", json.dumps(FEEDBACK, ensure_ascii=False))
        have["反馈"] = fields(base, "反馈")
        print("+ 建了反馈表（夸 · 吐槽记这里，/hive 复盘读；在左边栏最后，要挪位置手拖）")
        try:  # 飞书给新表的页签叫 Grid：和别的表一样叫「全部」，改不成不挡
            tab = views(base, "反馈")
            if len(tab) == 1 and tab[0]["name"] != "全部":
                lark("+view-rename", "--base-token", base, "--table-id", "反馈", "--view-id", tab[0]["id"], "--name", "全部")
        except SystemExit:
            pass
        for b in shape("反馈", have["反馈"], ids):  # 建出来的和要的不一样（飞书没认某个设置）：说一句，不挡
            print(f"要人改 · {b}")
            said += 1
    if "待办" not in have:
        cols = todo_fields(owners, {name: tid for tid, name in ids.items()})
        lark("+table-create", "--base-token", base, "--name", "待办", "--fields", json.dumps(cols, ensure_ascii=False))
        add_fields(base, "待办", [turn_field("待办")])  # 公式要引用「状态」，表建好才加得了
        have["待办"] = fields(base, "待办")
        if bad := shape("待办", have["待办"], ids):
            die("建待办表后读回不对，核实后重跑 init：" + "、".join(bad))
        print("+ 建了待办表（请拖到沟通前面，旧待办迁移见 MIGRATIONS 15.4.22）")
    for cols, want, people in ((PEOPLE, list(owners), True), (MODULES, modules(owners), False)):
        for t, names in cols.items():
            for c in names:
                said += options(base, t, c, want, have[t][c], people, lambda t=t: rows[t] if t in rows else rows.setdefault(t, read(base, t)))
    for (t, c), want in SEED.items():  # 只补缺的，表里多的不动。状态插在流水线该在的位置
        if have[t].get(c):
            add_options(base, t, list(want), column=c, seen=have[t][c], colors=COLORS.get((t, c)), ordered=c == STATUS_COL[t])
    for (t, c), want in COLORS.items():  # 状态 · 分级列的颜色照模板改（飞书随手配的会误导：验收未过是绿、高低同色），只改颜色
        if (have[t].get(c) or {}).get("type") == "select":
            paint(base, t, c, want, seen=have[t][c])
    head = next((x.get("text") for x in (have["调研"]["编号"].get("style") or {}).get("rules") or [] if x.get("type") == "text"), None)
    if head and head != PREFIX:
        print(f"要人改 · 调研「编号」：自动编号还是 {head} 开头，照 MIGRATIONS 15.4.1 在飞书把前缀改成 {PREFIX}（应用到已有记录）")
        said += 1
    for line in talk(base) + todo_views(base):  # 页签与卡片做不成只提醒，不挡其他步骤
        print(line)
    print("核过了：七张表和核心列都在" + (f"；{said} 处要人在表里改（上面「要人改」几行）" if said else ""))


def shape(t, live, ids, *, before_init=False):
    """一张表的核心列和要的对不对：缺列、类型不对各一句（live：+field-list 读到的 {列名: 定义}；ids：table_id → 表名）。"""
    out = []
    for c, want in TABLES[t].items():
        got = live.get(c)
        if not got:
            if before_init and ((t, c) in FILL or t == "调研" and c in RESEARCH):  # init 补，已有同名列仍核类型
                continue
            out.append(f"{t}：缺列「{c}」（要{kind(want)}）")
            continue
        got = {**got, "link_table": ids.get(got.get("link_table"), got.get("link_table"))}  # 线上关联记的是 table_id
        if any(got.get(k) != v for k, v in want.items()):
            out.append(f"{t}：「{c}」是{kind(got)}，要{kind(want)}" + ("（把它改个名，再跑 init 会另加一列）" if c in ("备注", TURN_COL) else ""))
        elif t == "待办" and c in NEED_LINKS and not got.get("bidirectional"):
            out.append(f"待办：「{c}」要双向关联，挪需求时待办才能跟着走")
    return out


def options(base, table, col, want, field, people, rows):
    """补 [owners] 里有、选项里没有的；不分大小写比（读写都不分，只差大小写的不算缺）。人名列补的照这一列多数的首字母大小写，
    一列里首字母大小写不统一的报一行。表里多出来的只报不动，带上几行在用（rows()：这张表的行，要时才读）。返回报了几行。"""
    have = {o["name"].casefold(): o["name"] for o in field.get("options") or []}
    miss = [w for w in want if w.casefold() not in have]
    said = 0
    if people:
        up, low = [h for h in have.values() if h[:1].isupper()], [h for h in have.values() if h[:1].islower()]
        big = len(up) >= len(low)  # 照这一列的多数：首字母大写的不比小写的少就大写（迁来的表是 Alex），补的和「要人改」同一条规则
        if up and low:  # 迁来的 Alex 和后补的 felix 混在一列：读写不分大小写，只是表里看着乱
            odd, rest = (low, up) if big else (up, low)
            fix = [h[:1].upper() + h[1:] if h[:1].islower() else h[:1].lower() + h[1:] for h in odd]
            print(f"要人改 · {table}「{col}」：{'、'.join(odd)} 和别的选项（{'、'.join(rest[:3])}）首字母写法不一样，在界面改名成 {'、'.join(fix)}")
            said += 1
        if up or low:  # 一列空着的照 [owners] 的写法
            miss = [(w[:1].upper() if big else w[:1].lower()) + w[1:] for w in miss]
    extra = [h for k, h in have.items() if k not in {w.casefold() for w in want}]
    if extra:
        use = lambda h: [label(r) for r in sorted(rows(), key=order) if h in (r.get(col) or [])]
        seen = [(h.replace("\n", "⏎"), use(h)) for h in extra]  # 线上有带换行的脏选项
        print(f"要人改 · {table}「{col}」：不在 [owners]、没删：" + "、".join(
            f"{h}（{len(u)} 行在用：{' · '.join(u[:3])}{' …' if len(u) > 3 else ''}，先改这几行或把它加进 [owners]）" if u else f"{h}（没人用，在表里删掉这个选项）"
            for h, u in seen))
        said += 1
    if miss:
        add_options(base, table, miss, col)
    return said


def read(base, table, only=()):
    return records(base, table, only=only, raw=True)


def blank(v):
    return not (v.strip() if isinstance(v, str) else v)


def label(r):
    return r.get("编号") or r["record_id"]  # 人在表里直接加的行没有编号，认 record_id


def named(r):
    """给人看的编号带名字（光编号看不出是哪条）：NO.038 档案列表加筛选 · R-012 登录页报错谁来看。需求取需求名，沟通、待办取标题，调研取题目；
    命令里、主键照用 label；别的表、没读到这几列的照 label。"""
    t = next((s for col in ("需求", "标题", "题目") if (s := " ".join(plain(r.get(col)).split()))), "")
    return f"{label(r)} {cut(t, TITLE)}" if t else label(r)


def order(r):
    m = re.search(r"\d+", r.get("编号") or "")
    return (not m, int(m[0]) if m else 0, r["record_id"])


def cut(s, n=CUT):
    return s if len(s) <= n else s[:n] + "…"


def whose(table, r):
    """这一行轮到哪个岗位。照状态算，不读那一列：没跑 init 的表也有，刚写完的也不用等飞书重算。"""
    return turn(table, state(table, r), pm.tested(r)) if TURN_COL in TABLES[table] else ""


def show(table, col, v, refs=None, f=None):
    """一格 → 给人读的字：选项连成逗号、日期照列的格式（f：+field-list 读到的这一列）、关联换成对方编号（refs：record_id → 编号）。"""
    kind = TABLES[table].get(col, {}).get("type")
    if v is None or v == "" or v == []:
        return ""
    if kind == "link":
        return ", ".join((refs or {}).get(x["id"], x["id"]) for x in v)
    if kind == "checkbox":
        return "是" if v else "否"
    if kind == "number" and isinstance(v, (int, float)):
        return str(int(v)) if float(v).is_integer() else str(v)
    if kind in ("datetime", "updated_at", "created_at"):
        return when(v, kind == "datetime", f)
    return plain(v)


def when(v, date=True, f=None):
    """时间 → 给人读的字。date：日期列，照列的格式（f 的 style.format）：带时刻的按团队时区（ZONE）到分钟；不带的只出日期，正好 UTC 零点的
    （工具写的只有日期）照 UTC 日期，别的（人在界面点的是那人本地零点）照团队时区的日期。读不到格式的：UTC 零点当只有日期。更新时间只到「12-08 19:11」。"""
    d, fmt = utc(v), ((f or {}).get("style") or {}).get("format")
    zero = (d.hour, d.minute) == (0, 0)
    if date and (fmt and "H" not in fmt or not fmt and zero):
        return (d if zero else d.astimezone(ZONE)).strftime("%Y-%m-%d")
    return d.astimezone(ZONE).strftime("%Y-%m-%d %H:%M" if date else "%m-%d %H:%M")


def today():
    return datetime.now(ZONE).strftime("%Y-%m-%d")


BYTOOL = re.compile(r"\d{4}-\d{2}-\d{2} (?:排进 |[^\n：，]+ 收回需求池|[^\n：，]+ 没做完，留到 |[^\n：，]+，重开排进 )")  # 工具自己往进度里写的几种句子（节点行那句「从 <旧> 收过来」came 另认）


def notes(r):
    """进度里人写的行（工具写的排进 · 收回需求池 · 没做完留到 · 重开那几句不算），和全部的行。"""
    every = [x.strip() for x in plain(r.get("进度")).splitlines() if x.strip()]
    return [x for x in every if not BYTOOL.match(x)], every


def latest(r):
    """进度最新一行：取人写的最后一行，没有人写的再用工具写的（收版本给每条接了一句，别盖住真进展）。"""
    human, every = notes(r)
    s = (human or every or [""])[-1]
    if s and s == pm.last(r):
        return s.rsplit(" 〔", 1)[0] if pm.current(r, s) else s[:11] + "交付记录已变化，原结论仅作历史"
    return s


def stale(r):
    """「最久没动」照什么算：进度里最后一行人写的日期（行首 YYYY-MM-DD）。没有的不退回更新时间（收版本给每条接一句，更新时间全是收的那一刻），
    当最久、说进度里没写过日期。返回 (可比的时刻或 None, 给人看的字)。"""
    day = next((x[:10] for x in reversed(notes(r)[0]) if re.match(r"\d{4}-\d{2}-\d{2}(?!\d)", x)), "")
    try:
        return datetime.strptime(day, "%Y-%m-%d").replace(tzinfo=ZONE), f"进度停在 {day[5:]}"
    except ValueError:
        return None, "进度里没写过日期"


def utc(v):
    """读出来的时间（毫秒或带时区的串）→ 带时区的 datetime。"""
    if isinstance(v, (int, float)):
        return datetime.fromtimestamp(v / 1000, timezone.utc)
    d = datetime.fromisoformat(str(v).replace("Z", "+00:00"))
    return d if d.tzinfo else d.replace(tzinfo=timezone.utc)


def refs(base, tables, have, full=False):
    """关联格读出来只有对方的 record_id：读对方表换成编号，full 再带对方首列。have 里已经读过的表不重读。"""
    out = {}
    for t in tables:
        first = next(iter(TABLES[t]))
        only = (["编号", first] if t != "沟通" else []) if full else ["编号"]  # 老表可能还没标题列，不能按列名取
        for r in have[t] if t in have else read(base, t, only=only):
            name = r.get(first) or (r.get("内容") if t == "沟通" else "")
            out[r["record_id"]] = label(r) + (f" {cut(plain(name))}" if full and name else "")
    return out


def display_data(base, rows, have, *, full=False):
    """只为这次要显示的非空日期和关联读格式、对方表。筛掉的行不引入额外请求。"""
    dates, links = {}, {}
    for t, row in rows:
        for name, col in TABLES[t].items():
            if col["type"] == "link" and row.get(name):
                links[col["link_table"]] = None
            elif col["type"] == "datetime" and row.get(name) not in (None, ""):
                dates[t] = None
    return {t: fields(base, t) for t in dates}, refs(base, links, have, full)


def owned(table, r, k):
    """list --owner：需求 · 调研 · 待办看负责人，链路看牵头人或参与人，沟通同 mine 第 1 段，反馈看提出人。"""
    if table == "沟通":
        return inbox(r, k)
    if table == "反馈":
        return author(r.get("提出人")) == k
    if table == "链路":
        return k in folks(r.get("牵头人")) | folks(r.get("参与人"))
    return k in folks(r.get("负责人"))


def other(t):
    return NEED_TABLES[NEED_TABLES.index(t) - 1]


MOVED = {"版本": r"\d{4}-\d{2}-\d{2} 排进 [^\n：]+(?:：[^\n]*)?", "需求池": r"\d{4}-\d{2}-\d{2} [^\n：]+ 收回需求池(?:：[^\n]*)?"}  # 进度里那句，不跨行


def grew(old, to):
    """挪进 to 的新行「进度」该是 旧进度 + 换行 + 排进 / 收回那句：哪天、带没带 --note 都认（续跑可能跨天，接手的人不知道上回的 note）。"""
    was = plain(old.get("进度"))
    return re.compile(re.escape(was + "\n" if was else "") + MOVED[to])


def told(r, to):
    """一行进度里挪进 to 的那几句（逐行认）。"""
    return {m[0] for m in re.finditer(f"(?m)^{MOVED[to]}$", plain(r.get("进度")))}


def way(rows):
    """同一编号两张需求表各一行 {表: 行}：认出上回往哪挪、没挪完。一行进度正好是另一行的进度接排进 / 收回那句（别的格之后有人改过也认，
    差异交给 move 打）；或两行「需求」一样，且一行进度里有另一行没有的那句（之后有人给哪行进度补了话），几句取最近的。
    认不出（两条不同的需求同号）回 None。"""
    hit = next((to for to in NEED_TABLES if grew(rows[other(to)], to).fullmatch(plain(rows[to].get("进度")))), None)
    if hit or plain(rows["版本"].get("需求")).strip() != plain(rows["需求池"].get("需求")).strip():
        return hit
    new = {to: max(told(rows[to], to) - told(rows[other(to)], to), default="") for to in NEED_TABLES}
    return max((to for to in NEED_TABLES if new[to]), key=new.get, default=None)


def half(key, hit):
    """同一编号两张需求表都有的几行 [(表, 行)] 给人的话：挪了一半给出整条续跑命令（目标表多建了副本的先删多的）；
    认不出是挪出来的回 None（两条不同的需求同号，该改号、别删）。"""
    d = way(dict(hit)) if {t for t, _ in hit} == set(NEED_TABLES) else None
    extra = sum(t == d for t, _ in hit) - 1
    if d and extra:
        return (f"{key} 挪行没做完、{d}多建了 {extra} 行（两人同时挪）：在表里删掉{d}里编号 {key} 的多的 {extra} 行"
                f"（几行一样就删哪行都行），再重跑 {redo(key, d, [r for t, r in hit if t == d])}")
    return f"{key} 挪行没做完（两张表各一行）：先重跑 {redo(key, d, [r for t, r in hit if t == d])}" if d else None


def redo(key, d, rows):
    """重跑没挪完的那条 move：挪进后续版本的带上 --ver <它的版本>（不带就当进本版，还要负责人）。rows：目标表里这个号的行。"""
    v = next((one(r.get("版本")) for r in rows if one(r.get("排期")) == LATER and one(r.get("版本"))), "") if d == "版本" else ""
    return f"move {key} --to {d}" + (f" --ver {v}" if v else "")


def locate(got, key):
    """[(表, 行)] 里按编号或 record_id 找一行；两张需求表各一行（挪行没做完或同号）、一张表里重号都拒。"""
    hit = [(t, r) for t, r in got if key in (r.get("编号"), r["record_id"])]
    if not hit:
        die(f"{'、'.join(dict.fromkeys(t for t, _ in got)) or '表'}里没有 {key}" + research(got, key))
    if len({t for t, _ in hit}) > 1:
        die(half(key, hit) or CLASH.format(key))
    if len(hit) > 1:
        die(f"{hit[0][0]} 里编号 {key} 有 {len(hit)} 行（有人在表里改重了），先在表里改成不重的再来")
    return hit[0]


def research(got, key):
    """调研编号查不到时接半句：表的前缀还没改成 DY-（还是 NO. 或 15.4.0 的 D-），或人写的是 15.4.0 的 D-x。"""
    m = re.fullmatch(r"(?i)(DY-|D-)(\d+)", key)
    heads = {re.sub(r"\d+$", "", plain(r.get("编号"))) for t, r in got if t == "调研" and plain(r.get("编号"))}
    if not m or not heads or m[1].upper() in heads:
        return ""
    if PREFIX in heads:
        return f"：调研编号 15.4.1 起是 {PREFIX} 开头，{key} 就是 {PREFIX}{m[2]}"
    head = sorted(heads)[0]
    return f"：调研表编号还是 {head} 开头，照 MIGRATIONS 15.4.1 在飞书把前缀改成 {PREFIX}；改前调研 {key} 就是 {head}{m[2]}"


def listing(base, a, owners):
    tabs = NEED_TABLES if a.table == "需求" else (a.table,)
    kind = "需求" if tabs[0] in NEED_TABLES else a.table
    want = [x.strip() for x in (a.status or "").split(",") if x.strip()]
    bad = [x for x in want if x not in STATUS[kind]]
    if bad:
        die(f"--status 只认 {' · '.join(STATUS[kind])}（{kind}{'的阶段' if kind == '链路' else ''}）：{'、'.join(bad)}")
    k = person(owners, a.owner).casefold() if a.owner else None
    have = {t: read(base, t) for t in tabs}
    got = [(t, r) for t in tabs for r in have[t] if not r.get("节点")]  # --id 也只查需求
    if a.id:  # 竖排全部核心列，长文本不截（续行缩两格，整格写回时去掉）
        hit = [(t, r) for t, r in got if a.id in (r.get("编号"), r["record_id"])]
        both = len({t for t, _ in hit}) > 1  # 两张表各一行：都竖排出来给人看，末行说怎么办
        rows = hit if both else [locate(got, a.id)]
        live, ref = display_data(base, rows, have, full=True)
        for t, r in rows:
            print(f"编号：{label(r)}" + (f"\n在哪：{t}" if a.table == "需求" else ""))
            for c in TABLES[t]:
                if c != "编号" and (c != "备注" or not blank(r.get(c))):  # 备注有字才出：老表没这列，也不多一行空的
                    print(f"{c}：{whose(t, r) if c == TURN_COL else show(t, c, r.get(c), ref, live.get(t, {}).get(c))}".replace("\n", "\n  "))
            if both:
                print()
        if both:
            print(half(a.id, hit) or CLASH.format(a.id))
        return
    if a.ver and a.table != "版本":
        die("--ver 只配 list 版本")
    plan = lambda r: (a.all or (one(r.get("版本")) == a.ver if a.ver else  # 版本表：只出本版，--ver 出那一版，--all 全出；list 需求不出往期
                               one(r.get("排期")) == NOW if a.table == "版本" else one(r.get("排期")) != PAST))
    keep = lambda t, r: ((state(t, r) in want if want else not (a.table == "需求池" and state(t, r) in DONE))
                         and (t != "版本" or plan(r)) and (k is None or owned(t, r, k)))
    cols = [c for c in (NEED if a.table == "需求" else TABLES[a.table]) if c not in ("编号", "节点", "备注")]
    rows = sorted(((t, r) for t, r in got if keep(t, r)), key=lambda x: order(x[1]))
    live, ref = display_data(base, rows, have)
    if "版本" in have and len(thisver(have["版本"])) > 1 and (hit := resumed(have["版本"], live.get("版本") or fields(base, "版本"))):
        print(redo_close(hit))  # 收到一半：首行就说，照列
    cell = lambda t, r, c: (latest(r) if c == "进度" and t in NEED_TABLES else whose(t, r) if c == TURN_COL else  # 进度出最新一行
                            show(t, c, r.get(c), ref, live.get(t, {}).get(c)))
    print(md(["编号", *cols] + (["在哪"] if a.table == "需求" else []),
             [[label(r), *(cut(cell(t, r, c)) for c in cols)] + ([t] if a.table == "需求" else []) for t, r in rows]))


def reference(base, a, test):
    """ref：读「参考」里 AI 只读的规则表（[test] ref 配表名），按链路 · 需求 · 模块筛出相关的行。只读，15.4.15。"""
    want = test.get("ref") or []
    want = [want] if isinstance(want, str) else want
    if not isinstance(want, list) or not all(isinstance(t, str) and t.strip() for t in want):
        die('[test] ref 写表名的列表，如 ref = ["分级标准", "判级规则"]')
    if not want:
        print("{}" if a.json else "没配 [test] ref：没有参考表要读，照常做（「参考」里 AI 只读的规则表名填进 ref，见 MIGRATIONS 15.4.15）")
        return
    asked = a.tables or want
    bad = [t for t in asked if t not in want]
    if bad:
        die(f"不在 [test] ref 里：{'、'.join(bad)}（配的是 {'、'.join(want)}）")
    ids = {x["id"]: x["name"] for x in items(lark("+table-list", "--base-token", base))}
    mods, chains, need, have = set(split_mods(a.module or "")), set(), None, {}
    if a.need:  # 需求的模块和链路一起带上
        have = {t: read(base, t, only=["编号", "模块", "链路"]) for t in NEED_TABLES if t in ids.values()}
        _, r = locate([(t, r) for t in have for r in have[t]], a.need)
        need, chains = r["record_id"], {x["id"] for x in r.get("链路") or []}
        mods |= set(split_mods(plain(r.get("模块"))))
    if a.chain:
        have["链路"] = read(base, "链路", only=["编号", "模块"])
        _, r = locate([("链路", r) for r in have["链路"]], a.chain)
        chains.add(r["record_id"])
        mods |= set(split_mods(plain(r.get("模块"))))
    nums = {t: {r["record_id"]: label(r) for r in rows} for t, rows in have.items()}  # 关联换编号用：读过的不重读
    gone = [t for t in asked if t not in ids.values()]
    data = {}
    for t in (t for t in asked if t not in gone):
        live = fields(base, t)
        to = {c: ids.get(f.get("link_table")) for c, f in live.items() if f["type"] == "link"}
        hit = lambda r, kinds, rids: any(x["id"] in rids for c, k in to.items() if k in kinds for x in r.get(c) or [])
        checks = [(why, check) for ok, why, check in (  # 最贴的在前：连着这条需求的 → 连着这条链路的 → 这些模块的，头一样有行就用它
            (need and set(NEED_TABLES) & set(to.values()), f"连着 {a.need}", lambda r: hit(r, NEED_TABLES, {need})),
            (chains and "链路" in to.values(), "连着" + "和".join(([f" {a.chain} "] if a.chain else []) + (["这条需求的链路"] if a.need else [])).rstrip(),
             lambda r: hit(r, ("链路",), chains)),
            (mods and "模块" in live, f"模块 {'、'.join(sorted(mods))}", lambda r: mods & set(split_mods(plain(r.get("模块")))))) if ok]
        rows, why = read(base, t), "整张"
        if checks:
            why, rows = next(((w, k) for w, c in checks if (k := [r for r in rows if c(r)])), (" · ".join(w for w, _ in checks) + "：都没有", []))
        if not a.json and len(rows) > REF_CAP:
            print(f"## {t}（{len(rows)} 行，{why}，太多不列：加 --chain、--need 或 --module 缩小）\n")
            continue
        for x in {k for k in to.values() if k in TABLES} - nums.keys():  # 关联到引擎表的换成编号；连到别的表的不出
            nums[x] = {r["record_id"]: label(r) for r in read(base, x, only=["编号"])}
        if a.json:
            data[t] = []
            for r in rows:
                row = {c: value for c, f in live.items()
                       if f["type"] not in ("person", "user", "attachment", "created_by", "updated_by", "url", "phone", "email")
                       and not re.search("口令|密码|账号|负责人|创建人|修改人|链接|附件|邮箱|电话|代码依据|源码", c)
                       and (value := ref_cell(f, r.get(c), nums.get(to.get(c), {}), full_time=True))}
                row.setdefault("编号", label(r))
                data[t].append(row)
            continue
        print(f"## {t}（{len(rows)} 行，{why}）")
        for r in rows:
            got = [(c, v) for c, f in live.items() if (v := ref_cell(f, r.get(c), nums.get(to.get(c), {})))]
            print("\n".join(("- " if i == 0 else "  ") + f"{c}：{v}" for i, (c, v) in enumerate(got)))
        print()
    if a.json:
        print(json.dumps(data, ensure_ascii=False))
    if gone:
        die(f"表里没有：{'、'.join(gone)}（改 [test] ref 或表名）")


CJK = r"[　-〿㐀-鿿＀-￯]"


def ref_cell(f, v, nums, full_time=False):
    """参考表一格 → 一行字：关联只出引擎表的编号，日期照列的格式，硬换行去掉（两边是中文的直接接上）。"""
    if v is None or v == "" or v == []:
        return ""
    if f["type"] == "link":
        return ", ".join(nums[x["id"]] for x in v if x.get("id") in nums)
    if f["type"] == "checkbox":
        return "是" if v else "否"
    if f["type"] in ("datetime", "created_at", "updated_at"):
        if full_time:
            return utc(v).isoformat()
        return when(v, f["type"] == "datetime", f)
    return re.sub(r"\s*\n\s*", " ", re.sub(rf"(?<={CJK})\n(?={CJK})", "", plain(v).strip()))


def wrong(have, k=None, live=None, found=None):
    """mine 第 3 段：表里不对的。k 给了只列和他有关的（需求负责人 · 沟通给谁或提出人 · 链路牵头人 · 调研负责人）。节点行不查，编号空的不算重号。
    found：bug 段读的那份（没配、读不成是 None），查需求接走了、bug 还是新的（taken）。"""
    def rel(t, r):
        if k is None or t in ("沟通", "待办") and author(r.get("提出人")) == k:
            return True
        col = {"沟通": "给谁", "链路": "牵头人"}.get(t, "负责人")
        return k in folks(r.get(col))

    out, halfway = [], set()
    now = thisver(have["版本"])
    if len(now) > 1:  # 挡住 add 版本 · move 进版本：和谁都有关
        hit = resumed(have["版本"], live or {})
        out.append(redo_close(hit) if hit else f"版本表里排期是本版的行用了 {'、'.join(now)} {len(now)} 个版本名：要人在表里把不是本版的行排期改成后续或往期")
    for fmt in dict.fromkeys(ID.values()):  # 同一格式的表共一串号
        got = [(t, r) for t in ID if ID[t] == fmt for r in have[t] if not r.get("节点") and r.get("编号")]
        by, free = {}, max((order(r)[1] for _, r in got), default=0)
        for t, r in got:
            by.setdefault(r["编号"], []).append((t, r))
        for n, hit in sorted(by.items()):
            if len(hit) < 2:
                continue
            say = half(n, hit)  # 挪了一半（进度里有排进 / 收回那句）；目标表多出来的是两人同时挪的副本：删多的，别改号
            if say:
                halfway.add(n)
            else:
                free += 1  # 不管列不列都往后数，--all 和只看自己的建议同一个号
                say = f"{n} 重号（{'、'.join(t for t, _ in hit)} 共 {len(hit)} 行）：要人在表里把其中一行的编号改成 {fmt % free}（工具不写编号）"
            if any(rel(t, r) for t, r in hit):
                out.append(say)
    for t in NEED_TABLES:
        for r in sorted(have[t], key=order):
            if r.get("节点") or not rel(t, r) or r.get("编号") in halfway:  # 挪了一半的重跑 move 就好，不逐格报
                continue
            st, say, no = state(t, r), [], label(r)
            miss = [c for c in ("验收证据", "复核人") if blank(r.get(c))]
            if st == "已验收" and miss:
                say.append(f"已验收而{'、'.join(miss)}空着，在表里补上")
            if st in OPEN and t == "需求池":
                say.append(f"{st}却在需求池，排进版本或改回已确认")
            plan = one(r.get("排期"))
            if t == "版本" and not plan:
                say.append(f"排期空着：做完的在表里填往期，没做完的 move {no} --to 版本")
            elif t == "版本" and st in OPEN and plan != NOW:
                say.append(f"{st}却排在{plan}：move {no} --to 版本 排进本版，或把状态改回已确认")
            if st == "已确认" and blank(r.get("负责人")):
                say.append("已确认而负责人空着，补负责人或改回待确认")
            if blank(r.get("链路")):
                say.append("没挂链路，在表里挂上")
            if say:
                out.append(f"{named(r)}（{t}）：{'；'.join(say)}")
    out += taken(have, found or [], k)
    for t, bad, say in (("链路", lambda r: blank(r.get("模块")), "没填模块，在表里补上"),
                        ("调研", lambda r: state(t, r) == "有结论" and blank(r.get("结论")), "有结论而结论空着，补结论或改回待调研"),
                        ("沟通", lambda r: state(t, r) == "已回" and blank(r.get("回复")), "已回而回复空着，补回复或改回开着")):
        out += [f"{label(r)}（{t}）：{say}" for r in sorted(have[t], key=order) if rel(t, r) and bad(r)]
    for r in have["沟通"]:
        if one(r.get("类型")) == "待办" and state("沟通", r) != "关了" and rel("沟通", r):
            out.append(f"{label(r)}（沟通）：旧待办「{plain(r.get('标题')) or cut(plain(r.get('内容')))}」，先核对待办表，迁好后关原行")
    ids = {t: {r["record_id"] for r in have[t]} for t in have}
    for t, c in ((t, c) for t in have for c, f in TABLES[t].items() if f["type"] == "link"):  # 对面那行删了，关联还指着它
        for r in sorted(have[t], key=order):
            gone = [x["id"] for x in r.get(c) or [] if x["id"] not in ids[TABLES[t][c]["link_table"]]]
            if gone and rel(t, r):
                out.append(f"{named(r)}（{t}）：「{c}」连着找不到的行 {', '.join(gone)}（那行删了？改连别的或清掉）")
    return out


def taken(have, found, k=None):
    """表里不对的一类：需求（版本 · 需求池，节点行和不做的不查）「来源」写了「bug #n」，bug n 却还是新（空着同此）、处理去向不是转需求、
    「需求」里也没这条（只接一部分的照规矩只填需求、状态不动，不报）。重开的有人特意开过，不在这查。一条 bug 一行，同号两行（挪了一半）只算一次；
    k 给了只列 bug 归属是他或空着的、或接走它的需求负责人是他的。found：bug 段读的那份（新 · 重开 · 待验收），不另读。"""
    still = {int(r["编号"]): r for r in found if r.get("编号", "").isdigit() and (r.get("处理状态") or "新") == "新" and r.get("处理去向") != "转需求"}
    took = {}
    for t in NEED_TABLES:
        for r in sorted(have[t], key=order):
            if r.get("节点") or not r.get("编号") or state(t, r) == "不做":
                continue
            for n in map(int, TOOK.findall(plain(r.get("来源")))):  # 按数算：「bug #041」也对上 41
                if n in still and r["编号"] not in cell_list(still[n], "需求"):
                    took.setdefault(n, {}).setdefault(r["编号"], r)
    out = []
    for n, needs in sorted(took.items()):
        f, nos = still[n], list(needs)
        if k is not None and not owns_bug(f, k) and not any(k in folks(r.get("负责人")) for r in needs.values()):
            continue
        both = ",".join(dict.fromkeys(cell_list(f, "需求") + nos))
        out.append(f"{bug_name(f)}：{'、'.join(nos)} 已经接走（来源写了它），这边还是「新」。整条接走的照转需求改：set Bug与优化 {n} 处理状态=不修 处理去向=转需求 "
                   f"需求={both}，备注原文后接「转需求 {'、'.join(nos)}」（只接了一部分的只填需求）")
    return out


def ask(s):
    """mine 要回的提问截 80 字；带「期望交付：」的保住最后那处（要人回什么写在末尾，前面可能复述过上一轮），半角冒号也认。"""
    i = max(s.rfind("期望交付："), s.rfind("期望交付:"))
    return cut(s, 80) if i < 0 or len(s) <= 80 else cut(s[:i].rstrip(), 40) + " " + cut(s[i:], 80)


def call(test, *args):
    """子进程调 [test] tool（文件版也能用）：(打的话, None) 或 (None, 没成的原因)。"""
    root = conf_path().parent.parent
    if test["tool"].endswith("records-lark.py") and test.get("base"):
        args = (*args, "--base", test["base"])
    try:
        r = subprocess.run([str(root / test["tool"]), *args], cwd=root, capture_output=True, text=True)
    except OSError as e:
        return None, f"{e.strerror}：{test['tool']}"
    if r.returncode:
        return None, ((r.stderr or r.stdout).strip().splitlines() or ["退出码 %d" % r.returncode])[-1].removeprefix("✗ ")
    return r.stdout, None


def tests(test, *args):
    """[test] tool 的 list，读回它打的 markdown 表：返回 ([{列: 格}], None) 或 (None, 没读成的原因)。"""
    out, err = call(test, "list", *args)
    if err:
        return None, err
    rows = [[c.strip() for c in re.split(r"(?<!\\)\|", l.strip())[1:-1]] for l in out.splitlines() if l.startswith("|")]
    return [dict(zip(rows[0], x)) for x in rows[2:]], None


def bugs(test):
    """mine 的 bug 几段：读一次 [test] tool 的 list Bug与优化 --status 新,重开,待验收（不带 --owner，在本地分归我、我提的）。
    回 (行, None) 或 (None, 一句为什么没有)；读不成只报一句，不挡别的段。"""
    if not test.get("tool") or not test.get("base"):
        return None, "没配测试记录，bug 不列"
    rows, err = tests(test, "Bug与优化", "--status", "新,重开,待验收")
    return (None, f"没读成（{err}）") if err else (rows, None)


def bug_text(r, n=CUT):
    """markdown 表里读回的格：换行和竖线还原，截短。"""
    return cut(" ".join(r.get("原话", "").replace("<br>", " ").replace("\\|", "|").split()), n)


def cell_list(r, c):
    """markdown 表里读回的逗号列（Bug与优化 的「需求」「归属」）→ 几个值。"""
    return split_mods(r.get(c, "").replace("<br>", ",").replace("\\|", "|"))


def owns_bug(r, k):
    """bug 归属是 k（小写）或空着。"""
    return not r.get("归属") or k in {x.casefold() for x in cell_list(r, "归属")}


def bug_name(r):
    return f"bug {r.get('编号', '')} {bug_text(r, TITLE)}".rstrip()


def few(rows, name, n=8):
    """一行里列的 bug 最多 n 条，多的接「… 等 N 条」（全的看 list Bug与优化）。"""
    return " · ".join(map(name, rows[:n])) + (f" … 等 {len(rows)} 条" if len(rows) > n else "")


def mine_bugs(rows, why, who):
    """mine 的 bug：(要我做的那几行, 在等别人的那一行或 None)。rows, why：bugs() 读回的。归我的 = 归属是我或空着、处理状态 新 · 重开（空着当新）；
    等我看修好没的 = 提出人是我、待验收；我修的等提出人看的 = 归属是我、待验收、提出人不是我。"""
    if rows is None:
        return [HEAD_BUG, why], None
    k = who.casefold()
    owns = lambda r: owns_bug(r, k)
    st = lambda r: r.get("处理状态") or "新"
    todo = sorted((r for r in rows if st(r) in ("新", "重开") and owns(r)),
                  key=lambda r: ({"高": 0, "中": 1, "低": 2}.get(r.get("严重度"), 3), int(r["编号"]) if r.get("编号", "").isdigit() else 0))
    look = [r for r in rows if st(r) == "待验收" and author(r.get("提出人")) == k]
    wait = [r for r in rows if st(r) == "待验收" and r.get("归属") and owns(r) and author(r.get("提出人")) != k]
    out = [HEAD_BUG]
    if todo:
        out.append(md(["编号", "严重度", "模块", "原话", "处理状态"],
                      [[r.get("编号", ""), r.get("严重度", ""), r.get("模块", ""), bug_text(r), st(r)] for r in todo[:BUGS]]))
        more = f"还有 {len(todo) - BUGS} 条没列（list Bug与优化 --owner {who} --status 新,重开）；" if len(todo) > BUGS else ""
        out.append(f"\n{more}接 /hive 修 bug 整理一批，或 /hive bug <号> 修这一条")
    else:
        out.append("没有")
    if look:
        out.append(f"\n等你看修好没的 {len(look)} 条：{few(look, bug_name)}（装上后看一眼，好了说「<号> 好了」，没好说「<号> 没好」）")
    by = lambda r: author(r.get("提出人")) or "提出人没写"
    tail = (f"我修的、等提出人看的 bug {len(wait)} 条：{few(wait, lambda r: f'{bug_name(r)}（{by(r)}）')}"
            f"（装好的版本上复测过就改「已修」，他们说好了也算）") if wait else None
    return out, tail


def tested(test, ver):
    """按所属版本数 Bug 和用例快照；实测覆盖另从测试轮次读取。"""
    if not test.get("tool") or not test.get("base"):
        return "本版测试：没配测试记录"
    got = {}
    for t in ("Bug与优化", "测试用例"):
        got[t], err = tests(test, t, "--version", ver)
        if err:
            return f"本版测试：没读成（{err}）"
    live = [r for r in got["Bug与优化"] if (r.get("处理状态") or "新") in ("新", "已排", "重开")]
    counts = Counter(r.get("结果") for r in got["测试用例"])
    return (f"本版测试：bug 开着 {len(live)} 条（高 {sum(r.get('严重度') == '高' for r in live)}）· "
            f"待复测 {sum(r.get('处理状态') == '待验收' for r in got['Bug与优化'])} 条；"
            f"用例快照 {sum(counts.values())} 条（通过 {counts['通过']} · 有问题 {counts['有问题']} · "
            f"部分通过 {counts['部分通过']} · 阻塞 {counts['阻塞']} · 未执行 {counts['未执行']} · 无结果 {counts[None]+counts['']}）")


def show_runs(base, test, ver, *, closing=False):
    if ver and test.get("runs"):
        from run_lark import summary
        try:
            print(summary(base, ver, closing))
        except SystemExit as e:
            print(f"测试轮次没读成（{e}）")


def unclosed(test, ver):
    """所属版本是 ver、还没关的 bug（处理状态不是已修 · 不修）；没配测试记录或读不成回 None。"""
    if not ver or not test.get("tool") or not test.get("base"):
        return None
    rows, err = tests(test, "Bug与优化", "--version", ver)
    return None if err else [r for r in rows if r.get("处理状态") not in SHUT]


def split_bugs(rows):
    """没关的 bug → 一句：开着几条（高几条）· 待复测几条。"""
    live = [r for r in rows if r.get("处理状态") != "待验收"]
    return f"开着 {len(live)}（高 {sum(r.get('严重度') == '高' for r in live)}）· 待复测 {len(rows) - len(live)}"


def behind_tests(test, prev, ver):
    """version 本版测试那行接半句：本版是从 prev 收过来的，prev 名下还有没关的 bug（收版本带过来了，剩的是没带成或后来写进去的）。"""
    got = unclosed(test, prev)
    return f"；上一版 {prev} 还有 {len(got)} 条没关的 bug 没带过来（重跑 version --close {ver} 带过来）" if got else ""


def carry_bugs(test, old, new):
    """收版本 ⑧：所属版本是 old、还没关的 bug 改成 new，像没做完的需求一样带过去（[test] tool 的 set Bug与优化 <编号,…> 所属版本=<新>）。
    做不成只说一句、不挡收版本；重跑照现场接着带。回 (带了几条, 给人的一行或 None)。"""
    if not test.get("tool") or not test.get("base"):
        return 0, None
    rows, err = tests(test, "Bug与优化", "--version", old)
    left = [r for r in rows or [] if r.get("处理状态") not in SHUT and r.get("编号")]
    if not err and left:
        err = call(test, "set", "Bug与优化", ",".join(r["编号"] for r in left), f"所属版本={new}")[1]
    if err:
        return 0, f"⚠ {old} 没关的 bug 没带到 {new}（{err}）：重跑 version --close {new}，或在 Bug与优化表把它们的「所属版本」改成 {new}"
    return len(left), f"bug：{old} 没关的 {len(left)} 条带到 {new}（{split_bugs(left)}）" if left else None


def mine_nodes(base, rows):
    versions = thisver(rows)
    if len(versions) != 1:  # 收到一半不把两版日期拼在一起，末段会说怎么续
        return
    nodes = [r for r in node_rows(rows, versions[0], NOW) if r.get("计划完成")]
    if not nodes:
        return
    day, parts = today(), []
    for r, end in by_deadline(nodes, fields(base, "版本").get("计划完成")):
        due = end[:10]
        mark = "（已过）" if due < day else "（今天）" if due == day else ""
        parts.append(f"{plain(r.get('需求'))} {due}{mark}")
    print(f"\n{versions[0]} 节点：" + " · ".join(parts))


def mine_todos(rows, k):
    """负责的和派给别人的分开列。今天按团队时区算，未定放最后；待确认要等提出人看结果。"""
    day = today()
    mine, sent = [], []
    for r in rows:
        st = state("待办", r)
        if st in TODO_DONE:
            continue
        own = k in folks(r.get("负责人"))
        if not own and author(r.get("提出人")) != k:
            continue
        due, mark = deadline(r, day)
        line = [label(r), one(r.get("负责人")), due + mark if due else "未定", one(r.get("优先级")), st,
                plain(r.get("标题")), cut(plain(r.get("期望交付"))), cut(plain(r.get("交付结果")))]
        (mine if own else sent).append((not due, due, order(r), line))
    for head, group in (("我的待办", mine), ("我安排给别人的待办", sent)):
        print(f"## {head}\n")
        print(md(["编号", "负责人", "截止日期", "优先级", "状态", "标题", "期望交付", "交付结果"],
                 [x[-1] for x in sorted(group)]) if group else "没有")
        print()


def deadline(r, day):
    """待办截止日期 →（日期, 「（逾期）」「（今天）」或空）；没定回 ("", "")。"""
    due = when(r["截止日期"])[:10] if r.get("截止日期") else ""
    return due, "（逾期）" if due and due < day else "（今天）" if due == day else ""


def ver_todos(base, rows, head, note=""):
    """version · 收口清单那段：连着 rows（本版需求行）、还没结束的待办，按截止日期排、没定的最后，标出需求都已收（已验收 · 不做）的。
    只认待办「版本里的需求」，不另设版本列（15.4.28）。没有待办表、读不成只说一句，不挡别的段。回需求已收的几条。"""
    try:
        todos = read(base, "待办")
    except SystemExit as e:
        try:
            gone = not throttled(e) and "待办" not in names(lark("+table-list", "--base-token", base))
        except SystemExit:
            gone = False
        print(f"\n{head}：" + ("没有待办表（跑一次 needs-lark.py init 建）" if gone else f"待办表读不成（{str(e).removeprefix('✗ ')[:120]}），这段没列"))
        return 0
    ids, day, hit = {r["record_id"]: r for r in rows}, today(), []
    for t in todos:
        need = [ids[x["id"]] for x in t.get("版本里的需求") or [] if x.get("id") in ids]
        if need and state("待办", t) not in TODO_DONE:
            due, mark = deadline(t, day)
            hit.append((not due, due, order(t), t, need, due + mark if due else "未定", all(state("版本", r) in DONE for r in need)))
    hit.sort(key=lambda x: x[:3])
    late = sum("逾期" in x[5] for x in hit)
    print(f"\n{head} {len(hit)} 条" + (f"（逾期 {late} 条）" if late else "") + note + "：" if hit else f"\n{head}：没有")
    for _, _, _, t, need, due, shut in hit:
        print(f"- {label(t)} · {cut(plain(t.get('标题')))} · 负责人 {one(t.get('负责人')) or '没填'} · 截止 {due} · {state('待办', t)} · "
              f"连着 {'、'.join(named(r) for r in need)}" + ("（需求已收）" if shut else ""))
    return sum(x[-1] for x in hit)


def mine(base, a, test, owners, people):
    who = person(owners, a.owner or me(people, "，或加 --owner <名>"))
    k = who.casefold()
    have = {}
    for t in MINE:
        try:
            have[t] = read(base, t)
        except SystemExit as e:
            if t != "待办" or throttled(e) or "待办" in names(lark("+table-list", "--base-token", base)):
                raise
            have[t] = None  # 还没升级的旧表不挡其他段
    ref = {r["record_id"]: named(r) for t in NEED_TABLES for r in have[t]}
    print(f"# 要我做的（{who}）\n")
    if have["待办"] is None:
        print("还没有待办表，跑一次 needs-lark.py init 建表。\n")
        have["待办"] = []
    else:
        mine_todos(have["待办"], k)
    to_me = sorted((r for r in have["沟通"] if inbox(r, k)), key=order)
    print("## 给我的沟通\n")
    def action(r):
        if state("沟通", r) == "已回":
            return "核回复"
        if one(r.get("类型")) == "提问":
            return "回"
        return "看完关" if folks(r.get("给谁")) == {k} else "看"
    full = lambda r: re.sub(r"\s*\n\s*", " ", plain(r.get("内容")).strip() + (f" → 回复：{plain(r.get('回复')).strip()}" if state("沟通", r) == "已回" else ""))
    print(md(["编号", "类型", "该我", "提出人", "标题", "内容", "关联需求"],  # 该我：开着的提问要回；给全员或几个人的只看，一人关了别人看不到；
             [[label(r), one(r.get("类型")), action(r), plain(r.get("提出人")), plain(r.get("标题")),  # 我提的已回问题打全文带回复，核对后续再关
               ask(plain(r.get("内容"))) if action(r) == "回" else cut(plain(r.get("内容")), 200) if action(r) == "看" else full(r),  # 看：收口知会要看得到退回几条
               ", ".join(dict.fromkeys(ref.get(x["id"], x["id"]) for c in NEED_LINKS for x in r.get(c) or []))] for r in to_me]) if to_me else "没有")
    work = sorted((r for r in have["版本"] if not r.get("节点") and one(r.get("排期")) == NOW and k in folks(r.get("负责人"))),
                  key=lambda r: (state("版本", r) not in ("验收未过", "阻塞"), r.get("优先顺序") is None, r.get("优先顺序") or 0, order(r)))
    mine_nodes(base, have["版本"])
    print("\n## 本版我的需求\n")
    print(md(["编号", "需求", "状态", "任务", "进度", "更新时间"],
             [[label(r), plain(r.get("需求")), state("版本", r), plain(r.get("任务")), cut(latest(r)),  # 进度只出最新一行（人写的）
               show("版本", "更新时间", r.get("更新时间"))] for r in work]) if work else "没有" if thisver(have["版本"]) else "没有本版（版本表里没有排期是本版的行）")
    hit = lambda n: [(t, r) for t in NEED_TABLES for r in have[t] if r.get("编号") == n and not r.get("节点")]
    both = {n for n in {r.get("编号") for r in have["版本"]} & {r.get("编号") for r in have["需求池"]} - {None}
            if half(n, hit(n))}  # 挪了一半的：表里不对的叫人重跑 move，这两行不列
    pool = sorted((r for r in have["需求池"] if k in folks(r.get("负责人")) and state("需求池", r) not in DONE and r.get("编号") not in both), key=order)
    wait = sorted((r for r in work if state("版本", r) == "待确认" and r.get("编号") not in both), key=order)
    pending = {}
    for r in sorted(work, key=order):
        if state("版本", r) in CHECKING and r.get("编号") not in both:
            pending.setdefault(phase(r), []).append(r)
    say = lambda rows, fmt, name=named: "\n" + fmt.format(len(rows), " · ".join(map(name, rows)))
    for rows, fmt in ((pool, "需求池里归你的 {} 条：{}（要做打 /hive 开发 <编号>）"), (wait, "等你认的 {} 条：{}（认了就说，或打 /hive 开发 <编号>）")):
        if rows:
            print(say(rows, fmt))
    live = fields(base, "版本") if len(thisver(have["版本"])) > 1 else None  # 收到一半时照选项先后兜底
    found, why = bugs(test)  # 读一次：bug 段列，表里不对的查需求接走了、bug 还是新的
    lines, tail = mine_bugs(found, why, who)
    print("\n" + "\n".join(lines))
    topic = lambda r: f"{label(r)} {cut(' '.join(plain(r.get('题目')).split()), TITLE)}" + (f"（{one(r.get('类型'))}）" if one(r.get("类型")) else "")
    chain = lambda r: f"{label(r)} {cut(' '.join(plain(r.get('链路')).split()), TITLE)}"
    dig = sorted((r for r in have["调研"] if k in folks(r.get("负责人")) and state("调研", r) == "待调研"), key=order)
    lead = sorted((r for r in have["链路"] if k in folks(r.get("牵头人")) and state("链路", r) in ("线索", "待排")), key=order)
    if dig or lead:
        print("\n## 调研和链路")
        for rows, fmt, name in ((dig, "我的待调研 {} 条：{}（接着查打 /hive 探索 DY-<号>）", topic),
                                (lead, "我牵头还没拆的链路 {} 条：{}（定样子、拆需求打 /hive 探索 S<号>）", chain)):
            if rows:
                print(say(rows, fmt, name))
    print("\n# 在等别人的\n")
    asked = sorted((r for r in have["沟通"] if author(r.get("提出人")) == k and one(r.get("类型")) == "提问" and state("沟通", r) == "开着"
                    and folks(r.get("给谁")) != {k}), key=order)
    print("## 我发出去还开着的提问\n")
    whom = lambda v: "、".join(v if isinstance(v, list) else [v] if v else []) or "所有人"  # 给谁空着 = 给所有人
    print(md(["编号", "给谁", "标题", "内容", "开了几天"], [[label(r), whom(r.get("给谁")), plain(r.get("标题")), ask(plain(r.get("内容"))), age(r.get("日期"))] for r in asked])
          if asked else "没有")
    for step in ("等测试", *pm.PENDING, "等人收"):
        if step in pending:
            hint = {"等测试": "合回装上后打 /hive 验收 <编号>，测试负责人来测",
                    "等人收": "测过了，打 /hive 产品验收 <编号> 由产品经理收。你看过也能直接说「<编号> 过了」，没过说「<编号> 验收没过」"}.get(step, pm.NEXT[step])
            print(say(pending[step], step + "的 {} 条：{}（" + hint + "）"))
    if tail:
        print("\n" + tail)
    bad = wrong(have, None if a.all else k, live, found)
    print(f"\n# 表里不对的（{'全表' if a.all else '和我有关的；查全表加 --all'}）\n")
    print("\n".join(f"- {b}" for b in bad) if bad else "没有")
    if not a.owner and not a.read_only and not throttled(why) and (got := notify(base, who)):  # 仅本人接提醒，额度不足不再探表或写自动化
        print("\n" + "\n".join(got))


def since(v):
    """建行 · 更新时间到今天几天（团队时区）；读不到回 None。"""
    return (datetime.now(ZONE).date() - utc(v).astimezone(ZONE).date()).days if v else None


def age(v):
    """沟通「日期」（建行时间）到今天几天：今天 · 3 天；读不到的空着。"""
    n = since(v)
    return "" if n is None else "今天" if n <= 0 else f"{n} 天"



def nudged(r):
    """一行催办 → (编号, 卡在哪)：同一件同一个卡点只催一次的键；标题对不上的回 None。"""
    title = plain(r.get("标题")).strip()
    m = HANDLE.match(title)
    if m and " · " in title:
        at = title.rsplit(" · ", 1)[-1]
        return m[1], "待测试" if at == "待验收" else at  # 15.17.0 之前做完没测的催办写「待验收」
    return None


def patrol(base, a, test, owners, people):
    """巡视（15.15.4）：我派出去的活卡在谁手上，该催的列一屏，--send 才写催办（同一件同一个卡点表里有了就不发）。
    只写沟通表，别的表、别人的行一格不动；门槛写死（到期 = 今天 · 明天 · 已过；提问 · 认领 · 验收满 WAITED 天）。"""
    if a.ids and a.send is None:
        die("只发几件要带 --send <AI>：patrol --send claude " + " ".join(a.ids))
    who = person(owners, me(people))
    k, day, now = who.casefold(), datetime.now(ZONE).date(), today()
    rows, talk = read(base, "版本"), read(base, "沟通")
    try:
        todos = read(base, "待办")
    except SystemExit as e:
        if throttled(e) or "待办" in names(lark("+table-list", "--base-token", base)):
            raise
        todos = []  # 还没升级的旧表：待办那几类不看
    vers = thisver(rows)
    work = sorted((r for r in rows if not r.get("节点") and one(r.get("排期")) == NOW), key=order) if len(vers) == 1 else []
    boss = next((one(r.get("负责人")) for r in rows if r.get("节点") and plain(r.get("需求")) == "发版" and one(r.get("排期")) == NOW), "")
    note = ("本版收到一半，先重跑收版本" if len(vers) > 1 else "没有本版" if not vers else "这版还没人排（「发版」那行没填负责人）" if not boss
            else f"这版是 {boss} 排的" if boss.casefold() != k else "")
    lead = not note
    cap = {o.casefold(): o for o in owners}
    hits, seen, nameless = [], set(), 0

    def left(due):
        n = (datetime.strptime(due, "%Y-%m-%d").date() - day).days
        return n, "今天到期" if n == 0 else "明天到期" if n == 1 else f"逾期 {-n} 天" if n < 0 else f"还有 {n} 天"

    def hit(r, to, why, say, body):
        nonlocal nameless
        if not HANDLE.fullmatch(label(r)):
            nameless += 1  # 表里直接加的没编号：认不出催没催过，不发
        elif label(r) not in seen:  # 一件一次只催一个卡点，先到期
            seen.add(label(r))
            hits.append(dict(row=r, handle=label(r), name=named(r), to=to, why=why, say=say, body=body))

    for t in sorted(todos, key=order):
        due = deadline(t, now)[0]
        if author(t.get("提出人")) == k and state("待办", t) in ("待办", "进行中") and due and (x := left(due))[0] <= 1:
            hit(t, one(t.get("负责人")), f"截止 {due}", x[1], f"{named(t)} {x[1]}（截止 {due}），现在{state('待办', t)}。"
                f"期望交付：{plain(t.get('期望交付')).strip() or '没写'}。赶不上就在待办表把截止日期改成新的日子。")
    for r in sorted(talk, key=order):
        to, n = folks(r.get("给谁")), since(r.get("日期"))
        if one(r.get("类型")) == "提问" and author(r.get("提出人")) == k and state("沟通", r) == "开着" and len(to) == 1 and to != {k} \
                and n is not None and n >= WAITED:
            hit(r, one(r.get("给谁")), "提问没回", f"开了 {n} 天", f"{named(r)} 开了 {n} 天还没回。原问：{ask(plain(r.get('内容')))}")
    for r in work if lead else ():
        st, to, n = state("版本", r), one(r.get("负责人")), since(r.get("更新时间"))
        due = when(r["计划完成"])[:10] if r.get("计划完成") else ""
        if due and st in ("待确认", "已确认", "进行中", "验收未过") and (x := left(due))[0] <= 1:
            hit(r, to, f"计划完成 {due}", x[1], f"{named(r)} {x[1]}（计划完成 {due}），现在{st}。赶不上就跟 {boss} 说一声改日期。")
        elif n is not None and n >= WAITED and st == "待确认":
            hit(r, to, "待认领", f"排进本版 {n} 天没认", f"{named(r)} 排给你 {n} 天了还是待确认。接就打 /hive 开发 {label(r)}，接不了跟 {boss} 说一声。")
        elif n is not None and n >= WAITED and phase(r) == "等测试":
            hit(r, to, "待测试", f"做完 {n} 天没测", f"{named(r)} 做完 {n} 天了还没测。合回装上后打 /hive 验收 {label(r)}。")
    done = {}
    for r in sorted(talk, key=order):
        if one(r.get("类型")) == NUDGE and (key := nudged(r)):
            done.setdefault(key, r)
    own = [h for h in hits if h["to"].casefold() == k]
    nobody = [h for h in hits if not h["to"]]
    send = [h for h in hits if h["to"] and h["to"].casefold() != k and (h["handle"], h["why"]) not in done]
    again = [h for h in hits if h["to"] and h["to"].casefold() != k and (h["handle"], h["why"]) in done]
    odd = [h for h in send if h["to"].casefold() not in cap]
    send = [h for h in send if h["to"].casefold() in cap]
    print(f"# 巡视（{who} · {now}）\n\n## 该催的（{len(send)} 件）\n")
    print(md(["编号", "给谁", "卡在哪", "怎么了"], [[h["name"], h["to"], h["why"], h["say"]] for h in send]) if send else "没有")
    if again:
        ago = lambda r: "今天" if (since(r.get("日期")) or 0) <= 0 else f"{since(r.get('日期'))} 天前"
        print(f"\n催过还卡着的 {len(again)} 件，不再发，要追你自己找他：" + " · ".join(
            f"{h['name']}（{h['to']}，{h['say']}，{ago(d)}催过 {label(d)}）" for h in again for d in [done[h["handle"], h["why"]]]))
    if odd:
        print(f"\n给谁不在 [owners] 的 {len(odd)} 件没法催：" + " · ".join(f"{h['name']}（{h['to']}）" for h in odd))
    if nameless:
        print(f"\n没编号的 {nameless} 件没法催（表里直接加的行）：先在表里补编号")
    if note:
        print(f"\n需求那几类（计划完成到期 · 待认领 · 待测试）只替排这版的人催：{note}")
    patrol_mine(own, nobody, work if lead else [], todos, k)
    patrol_team(base, test, owners, rows, work, todos, talk, day, vers)
    if a.send is None:
        if send:
            print("\n要发就说「催一下」：每件一条催办给那个人，飞书照沟通提醒推；同一件同一个卡点只催这一次")
        return
    if a.ids:
        want = {x.upper() for x in a.ids}
        miss = sorted(want - {h["handle"].upper() for h in send})
        if miss:
            die(f"{'、'.join(miss)} 不在这回该催的里（催过的、给自己的、没到点的都不发），什么都没写")
        send = [h for h in send if h["handle"].upper() in want]
    if not send:
        print("\n没有要发的")
        return
    add_options(base, "沟通", [NUDGE], column="类型", seen=fields(base, "沟通").get("类型"))
    data = [{"标题": f"{h['name']} · {h['why']}", "内容": f"{h['body']}\n（{who} 让 AI 巡视时发的；这件这个卡点只催这一次，看完就关）",
             "类型": NUDGE, "给谁": h["to"], "提出人": f"{a.send} by {who}（巡视）",
             **({"需求": h["handle"]} if h["handle"].startswith("NO.") else {})} for h in send]
    got = insert(base, "沟通", data, people, owners)
    print(f"\n已催 {len(got)} 件（飞书照沟通提醒推给没停提醒的人）：")
    for (no, _, _), h in zip(got, send):
        print(f"- {no} → {h['to']}：{h['name']} · {h['why']}")


def patrol_mine(own, nobody, work, todos, k):
    """巡视「你自己的」：卡在我手上的（不催自己）· 没负责人的 · 排这版的人才有的等人收 · 我派的待办等我确认。"""
    out = [f"{h['name']} · {h['say']}" for h in own] + [f"{h['name']} · {h['say']} · 没负责人，先定给谁" for h in nobody]
    out += [f"{named(r)} 测过了等人收（打 /hive 产品验收 {label(r)}，或看过说「{label(r)} 过了」）" for r in work if phase(r) == "等人收"]
    out += [f"{named(t)} 等你确认（{one(t.get('负责人')) or '没填负责人'} 交了：{cut(plain(t.get('交付结果')).strip(), 40)}）"
            for t in sorted(todos, key=order) if author(t.get("提出人")) == k and state("待办", t) == "待确认"]
    if out:
        print("\n## 你自己的\n\n" + "\n".join(f"- {x}" for x in out))


def patrol_team(base, test, owners, rows, work, todos, talk, day, vers):
    """巡视只报不催的：每人手上 · 进度几天没动 · 阻塞 · 下个节点 · 没人认的高严重度 bug。全队都看，只读。"""
    print("\n# 只报给你的\n\n## 每人\n")
    found, why = bugs(test)
    late = lambda due: bool(due) and due < day.isoformat()
    doing_ = ("待确认", "已确认", "进行中", "阻塞", "验收未过")
    for p in owners:
        pk = p.casefold()
        need = [r for r in work if pk in folks(r.get("负责人")) and state("版本", r) in doing_]
        todo = [t for t in todos if pk in folks(t.get("负责人")) and state("待办", t) in ("待办", "进行中")]
        n = {"逾期": sum(late(deadline(t, "")[0]) for t in todo) + sum(late(when(r["计划完成"])[:10]) for r in need if r.get("计划完成")),
             "欠回复": sum(one(r.get("类型")) == "提问" and state("沟通", r) == "开着" and folks(r.get("给谁")) == {pk} for r in talk),
             "等他收": sum(author(t.get("提出人")) == pk and state("待办", t) == "待确认" for t in todos)
             + sum((b.get("处理状态") or "新") == "待验收" and author(b.get("提出人")) == pk for b in found or [])}
        print(f"- {p}：" + (f"手上 需求 {len(need)} · 待办 {len(todo)}" if need or todo else "手上空着")
              + "".join(f" · {x} {c}" for x, c in n.items() if c))
    if why and found is None and test.get("tool") and test.get("base"):
        print(f"（bug {why}，等他收没算 bug）")
    still = []
    for r in work:
        when_, says = stale(r)
        if state("版本", r) == "进行中" and (when_ is None or (day - when_.date()).days >= STILL):
            still.append(f"{named(r)}（{one(r.get('负责人')) or '没负责人'}，{says}）")
    if still:
        print(f"\n## 进度 {STILL} 天以上没动的\n\n" + "\n".join(f"- {x}" for x in still) + "\n\n没动不等于没在干，要问你去问，巡视不催")
    ids = {r.get("编号"): r for r in rows if r.get("编号") and not r.get("节点")}
    stuck = []
    for r in work:
        if state("版本", r) == "阻塞":
            pre = [ids[x] for x in re.findall(r"NO\.\d+", plain(r.get("前置"))) if x in ids]
            on = "、".join(f"{named(x)}（{one(x.get('负责人')) or '没负责人'}，{state('版本', x)}）" for x in pre)
            stuck.append(f"{named(r)}（{one(r.get('负责人')) or '没负责人'}）" + (f" 卡在 {on}" if on else
                         f" 前置：{cut(plain(r.get('前置')).strip(), 40)}" if plain(r.get("前置")).strip() else "，没写卡在哪"))
    if stuck:
        print("\n## 阻塞的\n\n" + "\n".join(f"- {x}" for x in stuck))
    if len(vers) == 1:
        nodes = [r for r in node_rows(rows, vers[0], NOW) if r.get("计划完成")]
        ahead = [(r, end[:10]) for r, end in by_deadline(nodes, fields(base, "版本").get("计划完成")) if end[:10] >= day.isoformat()] if nodes else []
        open_ = Counter(state("版本", r) for r in work if state("版本", r) in doing_)
        if ahead:
            r, due = ahead[0]
            n = (datetime.strptime(due, "%Y-%m-%d").date() - day).days
            print(f"\n## 下个节点\n\n{plain(r.get('需求'))} {due}（{'今天' if n == 0 else f'还有 {n} 天'}），本版还有 {sum(open_.values())} 条没交"
                  + ("：" + " · ".join(f"{s} {open_[s]}" for s in doing_ if open_[s]) if open_ else "") + "；挪不挪版你定")
        elif nodes:
            print(f"\n## 下个节点\n\n本版节点都过了，还有 {sum(open_.values())} 条没交；要排新日期说「排版本」")
    high = [b for b in found or [] if b.get("严重度") == "高" and (b.get("处理状态") or "新") in ("新", "重开") and not b.get("归属")]
    if high:
        print(f"\n## 没人认的高严重度 bug（{len(high)} 条）\n\n" + few(high, bug_name) + "\n\n派给谁你定：说「bug <号> 给 <名>」")

def typed(f, s):
    """命令行的一格 → 写进表的值，照 +field-list 读到的线上类型转；空 = 清掉（null）。选项外的值自己拦（批量写飞书单选 · 多选都拒，12-09 核过）。"""
    col, kind = f["name"], f.get("type")
    if kind in READONLY:
        die(f"「{col}」是只读列（{kind}），不写")
    if s == "":
        return None
    if kind == "text":
        return s
    if kind == "number":
        try:
            n = float(s)
        except ValueError:
            die(f"「{col}」要数字：{s}")
        return int(n) if n.is_integer() else n
    if kind == "datetime":
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?", s):
            die(f"「{col}」要日期（2026-12-20 或 2026-12-20 10:00）：{s}")
        if len(s) > 10 and "H" not in ((f.get("style") or {}).get("format") or "H"):  # 列只到天：带时刻的存进去会照 UTC 零点挪一天
            die(f"「{col}」只到天，写 {s[:10]}")
        try:
            value = datetime.strptime(s, "%Y-%m-%d" if len(s) == 10 else "%Y-%m-%d %H:%M")
        except ValueError:
            die(f"「{col}」要有效日期：{s}")
        return s if len(s) == 10 else int(value.replace(tzinfo=ZONE).timestamp() * 1000)  # 带时刻的按团队时区
    if kind == "select":
        have = [o["name"] for o in f.get("options") or []]
        fold = Counter(h.casefold() for h in have)  # 不分大小写对得上一个选项的，照表里的写法写（迁来的表是 Alex）
        vals = [next((h for h in have if h.casefold() == v.casefold()), v) if v not in have and fold[v.casefold()] == 1 else v
                for v in (split_mods(s) if f.get("multiple") else [s])]
        miss = [v for v in vals if v not in have]
        if miss:
            seed = any(c == col and set(miss) & set(w) for (_, c), w in SEED.items())  # 新版补的选项：升级后没跑 init
            die(f"{col} 没有选项 {'、'.join(miss)}，现有：{'、'.join(have)}" + ("（跑一次 needs-lark.py init 补上）" if seed else ""))
        return vals
    die(f"「{col}」是 {kind}，工具不写")


def readback(base, table, want, *, exact_dates=False):
    """写完读回核：want = {record_id: {列: 写进去的值}}。节点日期核到天或时刻，别的日期照旧只核空不空。
    读不到隔 WAIT 秒重读，最多两次。返回读到的整张表（这几列加编号：发号查重、调研拿自动编号接着用）。"""
    got = {}

    def differs(c, actual, expected):
        if TABLES[table][c]["type"] != "datetime":
            return show(table, c, actual) != show(table, c, expected)
        if not exact_dates or not actual or not expected:
            return bool(actual) != bool(expected)
        return when(actual)[:10] != expected if isinstance(expected, str) else stamp(actual) != expected

    def check():
        got.clear()
        got.update((r["record_id"], r) for r in read(base, table, only=sorted({c for v in want.values() for c in v} | {"编号"})))
        return [f"{label(got.get(rid) or {'record_id': rid})} {c}" for rid, cols in want.items() for c, v in cols.items()
                if differs(c, got.get(rid, {}).get(c), v)]
    bad = again(check)
    if bad:
        die(f"写了、读回不对（{'、'.join(bad)}）：去表里看一眼")
    return list(got.values())


def fields(base, table):
    return {f["name"]: f for f in items(lark("+field-list", "--base-token", base, "--table-id", table))}


def family(table):
    return "需求" if table in NEED_TABLES else table


def fetch(base, have, table):
    """一个动作里每张表只读一次：读过的放在 have 里。"""
    if table not in have:
        have[table] = read(base, table)
    return have[table]


def arg(v):
    """add 的 JSON 值 → 和 set 的 <列>=<值> 同一种字符串，再走同一套转换。"""
    return "是" if v is True else "否" if v is False else "" if v is None else ",".join(map(str, v)) if isinstance(v, list) else str(v)


def cells(base, table, raw, old, live, have, owners):
    """raw = {列: (字符串, 是不是 +=)} → 写进表的 {列: 值}。只认核心列（项目自加的列人在表里填）；关联写对方编号，读对方表换成 [{id}]；
    别的照 +field-list 读到的线上类型转（typed，选项外的值在这拦）；模块列另照 [owners] 核。"""
    fam, out = family(table), {}
    for c, (s, more) in raw.items():
        if c == "编号":
            die("编号由工具发，不能写；要挪到另一张表用 move")
        if c in SAME:
            die(f"「{c}」不由 add / set 写：add 版本自动带本版名和排期，排进后续版本用 move <编号> --to 版本 --ver <版本名>，节点行用 version --node")
        if c in NEED_LINKS:  # 两头都是双向关联：从链路这头改会绕过「需求要挂链路」
            die(f"{table}连需求写成 需求=NO.004,NO.012" if table in ("沟通", "待办") else "链路连哪些需求由需求那头写：set 需求 <编号> 链路=S<号>")
        if table == "沟通" and c == "类型" and s == "待办":
            die("待办已独立建表，请用 add 待办，给谁改写负责人，补期望交付")
        if table in ("沟通", "待办") and c == "需求":
            got = [(t, r) for t in NEED_TABLES for r in fetch(base, have, t)]
            hit = [locate(got, x) for x in split_mods(s)]
            out.update({col: [{"id": r["record_id"]} for t, r in hit if t == to] or None for to, col in zip(NEED_TABLES, NEED_LINKS)})
            continue
        spec = TABLES[table].get(c)
        if not spec:
            ok = [k for k, v in TABLES[table].items() if v["type"] not in READONLY and k not in ("编号", *SAME, *NEED_LINKS)]
            die(f"不认的列：{c}（{table}能写的：{' · '.join(ok + (['需求'] if table in ('沟通', '待办') else []))}；项目自加的列人在表里填）")
        if more and spec.get("multiple"):  # 多选列 += 是加选项
            s = ",".join(dict.fromkeys(split_mods(plain(old.get(c))) + split_mods(s)))
        elif more:
            sep = APPEND[fam].get(c) or die(f"「{c}」不能 +=，整格写用 {c}=（能追加的：{' · '.join(APPEND[fam])}；多选列 += 是加选项）")
            was = plain(old.get(c)).strip()
            if fam == "需求" and c == "进度" and not re.match(r"\d{4}-\d{2}-\d{2}", s):
                s = f"{today()} {s}"  # 进度逐行带日期：没写的工具补今天（团队时区）
            if fam == "需求" and c in ("任务", "PR"):
                s = pm.append_unique(c, was, s)
            else:
                s = was + sep + s if was else s
        f = live.get(c) or die(f"{table}没有「{c}」列：先跑 init")
        if table == "调研" and c in RESEARCH and (f.get("type") != "select" or f.get("multiple")):
            die(f"调研「{c}」要单选列：先跑 init 核对")
        if (c == "备注" or table in ("沟通", "待办") and c in ("标题", "内容")) and f.get("type") != "text":
            die(f"{table}「{c}」要文本列：先跑 init 核对")
        if spec["type"] == "link":
            got = [(spec["link_table"], r) for r in fetch(base, have, spec["link_table"])]
            out[c] = [{"id": locate(got, x)[1]["record_id"]} for x in split_mods(s)] or None
            continue
        out[c] = typed(f, s)
        if c in MODULES.get(table, ()) and owners:
            check_mods(s, owners, col=c)
    return out


def guard(table, old, new, chains, who, by=None, *, raw=None):
    """拒写：合上旧行（add 是 {}）和这次写的格整行看。状态那条只在这次改了状态、或把那个状态要的格改空时核：
    迁来的旧行本来就不成立的，不挡它上面无关的改动。chains：链路表的行（核重名）；who()：认出的「我」，核提出人时才认；
    by：set --by 给的人名（人在对话里明说这条过了）或「产品经理」（update 核过测试那一步），有它才许写已验收。"""
    fam, col, row = family(table), STATUS_COL[table], {**old, **new}
    st = one(row.get(col))
    # set 的说明只认这次写的字。+= 会带上旧话，进度还会自动补日期、归档旧证据。
    said = new if raw is None else {c: value for c, (value, _) in raw.items()}
    if table == "调研" and {"来源", "类型", "决策"} & new.keys():
        decision = one(row.get("决策"))
        if not old and decision == "已转需求":
            die("已有提案并拆出需求后，用 set 调研 <编号> 决策=已转需求")
        if one(row.get("来源")) == REVIEW_SOURCE:
            if one(row.get("类型")) != "提案" and decision:
                die("AI 产品评审只给提案填决策")
            if not old and one(row.get("类型")) == "提案" and decision != "待讨论":
                die("AI 产品评审新提案的决策从待讨论开始")
    if fam == "需求" and one(new.get("状态")) == "已验收" and not by:
        die(f"已验收要带 --by。测过了，由没做这条的会话照产品经理的规矩对照原需求验过，用 --by {PM}；人在对话里明说过了，用 --by <他的名>。做的人自己验过不算")
    need = NEEDS.get(st, ()) if fam in ("需求", "调研", "反馈") else ()
    asked = col in new and st != one(old.get(col)) or any(c in new and blank(new[c]) for c in need)
    if asked and st == "进行中" and table == "需求池":
        die("进行中的需求要在本版：先排进本版：" + (f"move {old['编号']} --to 版本" if old.get("编号") else "add 版本"))
    if table == "版本" and old and one(new.get("状态")) in OPEN and one(old.get("排期")) != NOW:
        p, v = one(old.get("排期")), one(old.get("版本"))
        die(f"{f'它排在{p} {v}' if p else '它的排期空着'}：先 move {label(old)} --to 版本 排进本版")
    if asked and (miss := [c for c in need if blank(row.get(c))]):
        die(f"状态「{st}」要先有{'、'.join(miss)}")
    if fam == "需求" and asked and st == "待验收" and not pm.tested(row):
        proof = plain(row.get("验收证据")).strip()
        die("做完先改「待测试」。测试负责人测过，带上验收证据和复核人，才到「待验收」" + (
            "" if not proof or pm.proven(proof) or pm.DELIVERED.match(proof) else "。这份证据写着没测到，补测完再写。界面上的原文放进「」"))
    if fam == "需求" and st == "验收未过" != one(old.get(col)) and blank(said.get("还差什么")):
        die("没过的写明差什么，一起带上 '还差什么+=<哪条场景、看到什么、应该怎样>'")
    if fam == "需求" and st == "阻塞" != one(old.get(col)) and blank(said.get("还差什么")) and blank(said.get("进度")):
        die("阻塞要在「还差什么」或「进度」里写明卡在哪")
    if fam == "需求":
        miss = [] if old else [c for c in ("需求", "链路", *(("负责人",) if table == "版本" else ())) if blank(row.get(c))]
        if miss:
            die(f"加{'进本版的' if table == '版本' else ''}需求要有{'、'.join(miss)}")
        if old and "链路" in new and blank(new["链路"]):
            die("需求要挂链路，不能把链路改空")
    if table == "链路":
        miss = [] if old else [c for c in ("链路", "模块") if blank(row.get(c))]
        if miss:
            die(f"新起链路要有{'、'.join(miss)}")
        name = plain(new.get("链路")).strip()
        same = [r for r in chains if name and r is not old and plain(r.get("链路")).strip() == name]
        if same:
            die(f"链路「{name}」和 {same[0].get('编号') or '这批里另一条'} 重名：进度按链路名字连，换个名字")
    if table == "沟通":
        typ, st = one(row.get("类型")), state("沟通", row)
        if typ in ("提问", NUDGE) and (not old or {"类型", "给谁"} & set(new)) and len(folks(row.get("给谁"))) != 1:
            die(f"{typ}的「给谁」要恰好一个人")
        if typ in ("知会", NUDGE) and {"类型", "状态"} & set(new) and st == "已回":
            die(f"{typ}不用回，不能写已回")
    if table in ("待办", "沟通"):
        if not old or {"标题", "内容"} & new.keys():
            for c in ("标题", "内容"):
                if (not old or c in new) and blank(new.get(c)):
                    die(f"{table}「{c}」不能为空：标题一句话点明事情，内容写清背景、影响和下一步")
            if "标题" in new and new["标题"].splitlines() != [new["标题"]]:
                die(f"{table}「标题」只写一行，详情写在「内容」")
            if plain(row.get("标题")).strip() == plain(row.get("内容")).strip():
                die(f"{table}「内容」不能只重复标题，补上背景、影响和下一步")
    if table == "待办":
        if "提出人" in new and not blank(old.get("提出人")) and author(old["提出人"]) != author(new["提出人"]):
            die("待办不能改成别的提出人")
        for c in ("负责人", "期望交付", "状态", "优先级"):
            if (not old or c in new) and blank(new.get(c)):
                die(f"待办「{c}」不能为空")
        if {"状态", "交付结果"} & new.keys() and st in HANDED_IN and blank(row.get("交付结果")):
            die(f"待办改成「{st}」要填写交付结果")
        if "完成日期" in new:
            die("完成日期由工具在改成已完成时填写")
        if "状态" in new and st != one(old.get("状态")):
            if (st == "进行中" and one(old.get("状态")) in HANDED_IN
                    and blank(said.get("备注")) and who().casefold() not in folks(old.get("负责人"))):
                die("退回待办要写明还差什么，一起带上 '备注+=<哪里没过、还差什么>'")
            if st == "已完成":
                if author(old.get("提出人") or row.get("提出人")) != who().casefold():
                    die("待办由提出人确认完成；负责人交付后先改待确认")
                new["完成日期"] = today()
            elif old.get("完成日期"):
                new["完成日期"] = None
    if table in ("沟通", "反馈", "待办"):
        if not old and blank(new.get("提出人")):
            die("要写提出人：<AI> by <你>（如 claude by matt）")
        if "提出人" in new and (not re.search(r"\sby\s", plain(new["提出人"]), re.I) or author(new["提出人"]) != who().casefold()):
            die(f"提出人写成 <AI> by {who()}（认出的你）：{plain(new['提出人'])}")


def remind(have, table, old, new):
    """只提醒不拒：改了需求 · 验收场景 · 负责人，或改成不做，而别的行把它写在「前置」里。"""
    no = old.get("编号")
    hit = any(c in new and show(table, c, new[c]) != show(table, c, old.get(c)) for c in NOTIFY)
    if not no or not (hit or one(new.get("状态")) == "不做" and one(old.get("状态")) != "不做"):
        return
    pat = re.compile(re.escape(no) + r"(?!\d)")
    by = sorted((r for t in NEED_TABLES for r in have[t] if r is not old and not r.get("节点") and pat.search(plain(r.get("前置")))), key=order)
    if by:
        print(f"{'、'.join(named(r) for r in by)} 把它当前置（负责人 {'、'.join(dict.fromkeys(one(r.get('负责人')) or '没填' for r in by))}），该在沟通表知会")


def renumber(base, table, mine, back):
    """撞号换号：mine = {record_id: 发的号}，back = 刚读回的本表。同号的对方 record_id 较小，自己换；自己较小，隔 WAIT 秒再读一次，
    对方仍同号（它读回时没看见我、已经收工）也自己换。两边可能都换（空一个号），不会都不换。最多换 3 次。表里没有创建时间列，不按谁后建判。"""
    fmt = ID[table]
    series, waited, turns = [t for t in ID if ID[t] == fmt], set(), 0
    while True:
        rows = [r for t in series for r in (back if t == table and back else read(base, t, only=["编号"]))]
        back = None
        same = {rid: o for rid, no in mine.items() if (o := [r for r in rows if r.get("编号") == no and r["record_id"] != rid])}
        if not same:
            return mine
        now = [rid for rid, o in same.items() if rid in waited or any(r["record_id"] < rid for r in o)]
        if not now:
            waited |= set(same)
            time.sleep(WAIT)
            continue
        if turns == 3:
            print(f"{'、'.join(mine[r] for r in now)} 换了 3 次号还在撞（别人同时在加）：先留着，mine 会报重号")
            return mine
        turns += 1
        top = max(order({"编号": no, "record_id": ""})[1] for no in [r.get("编号") for r in rows] + list(mine.values()))
        new = {rid: fmt % n for n, rid in enumerate(now, top + 1)}
        lark("+record-batch-update", "--base-token", base, "--table-id", table, "--json",
             json.dumps({"update_records": {rid: {"编号": no} for rid, no in new.items()}}, ensure_ascii=False))
        readback(base, table, {rid: {"编号": no} for rid, no in new.items()})
        mine.update(new)
        waited -= set(now)


def current(rows, live, ver=None, need=True):
    """本版名：排期是本版的行的「版本」，只许一个。没有本版：need=False 回 None；表里没有后续的行（新表）且给了 ver（move --ver）
    就用它开第一版；别的拒。不从「版本」列的选项猜（没用过的选项可能是下一版）。"""
    if "排期" not in live:
        die("版本表没有「排期」列：照 MIGRATIONS 15.3.0 在表里加上（单选：本版 · 后续 · 往期），再跑 init")
    used = thisver(rows)
    if len(used) > 1:  # 先认是不是收版本做到一半，不是才叫人在表里改
        hit = resumed(rows, live)
        die(f"{redo_close(hit)}；什么都没改" if hit else
            f"本版定不了：排期是本版的行用了 {'、'.join(used)} {len(used)} 个版本名，要人在表里把不是本版的行排期改成后续或往期")
    if used or not need:
        return used[0] if used else None
    if any(one(r.get("排期")) == LATER for r in rows):
        die("没有本版（版本表里没有排期是本版的行）、有后续的行：先在表里把下一版的排期改成本版；什么都没改")
    if ver:
        return ver
    die("没有本版（版本表里没有排期是本版的行）：开第一版用 move <编号…> --to 版本 --ver <版本名>（新需求先 add 需求池）；什么都没改")


def plan_of(r):
    return one(r.get("排期"))


def ver_of(r):
    return one(r.get("版本"))


def ordered(names, live):
    """版本名照「版本」列选项的先后排（选项是一版一版往后加的），不在选项里的排最后。只当最后的退路，先认表里的证据。"""
    opts = [o["name"] for o in (live.get("版本") or {}).get("options") or []]
    return sorted(dict.fromkeys(names), key=lambda v: (opts.index(v) if v in opts else len(opts), v))


def carried(r, old, new):
    """一行进度里有没有收版本带过来的那句「<日期> <旧> 没做完，留到 <新>」（整行认）。"""
    return not r.get("节点") and bool(re.search(rf"(?m)^\d{{4}}-\d{{2}}-\d{{2}} {re.escape(old)} 没做完，留到 {re.escape(new)}$", plain(r.get("进度"))))


def from_version(r):
    """每个节点只转入本版一次。② 追加的标记在预排进度之后，后续节点的进度还不能作证。"""
    if r.get("节点") and plan_of(r) in (NOW, PAST):
        marks = re.findall(r"(?m)^\d{4}-\d{2}-\d{2} 从 (.+) 收过来$", plain(r.get("进度")))
        if marks:
            return marks[-1]


def came(rows):
    """本版节点行进度里第 ② 步写的「<日期> 从 <旧> 收过来」：{新版名: 旧版名}。"""
    return {ver_of(r): old for r in rows if plan_of(r) == NOW and (old := from_version(r))}


def aged(rows, names, live):
    """本版的两个版本名 → (旧, 新)。选项先后不等于版本先后（后续版本可能先排）。
    先认 ② 新建或转成本版的节点行里「从 <旧> 收过来」，再认 ③ 需求进度里「<A> 没做完，留到 <B>」。
    没了标记才兜底：有往期行的是旧、还有后续行的是新、只有本版节点而没有本版需求的可能是新，最后才照选项先后。"""
    a, b = ordered(names, live)
    src = came(rows)
    for x, y in ((a, b), (b, a)):
        if src.get(y) == x:
            return x, y
    for x, y in ((a, b), (b, a)):
        if any(carried(r, x, y) for r in rows):
            return x, y
    has = lambda v, p: any(ver_of(r) == v and plan_of(r) == p for r in rows)
    work = lambda v: any(ver_of(r) == v and plan_of(r) == NOW and not r.get("节点") for r in rows)
    for hit, is_old in ((lambda v: has(v, PAST), True), (lambda v: has(v, LATER), False), (lambda v: not work(v), False)):
        if hit(a) != hit(b):  # 只有一个名有这条证据
            x, y = (a, b) if hit(a) else (b, a)
            return (x, y) if is_old else (y, x)
    return a, b


def resumed(rows, live):
    """本版的行有两个版本名时，认是不是上回 version --close 没做完，回 (旧, 新)，认不出回 None（人在表里改了「版本」）。哪个旧哪个新照 aged 认。
    证据：新名的节点行里有「从 <旧> 收过来」（第 ② 步写的）；或新名在本版有节点行，且旧名的节点行还在本版（第 ④ 步没做），
    或进度里有「<旧> 没做完，留到 <新>」，或旧名的节点行已记往期、旧名剩在本版的都做完了（第 ④ 步做了一半）。"""
    names = thisver(rows)
    if len(names) != 2:
        return None
    old, new = aged(rows, names, live)
    node = lambda v, p: any(r.get("节点") and ver_of(r) == v and plan_of(r) == p for r in rows)
    rest = [r for r in rows if plan_of(r) == NOW and ver_of(r) == old and not r.get("节点")]
    if came(rows).get(new) == old or node(new, NOW) and (node(old, NOW) or any(carried(r, old, new) for r in rows)
                                                         or node(old, PAST) and all(state("版本", r) in DONE for r in rest)):
        return old, new
    return None


def redo_close(hit):
    """收版本做到一半：各动作报同一句。"""
    return (f"上回收版本没做完：重跑 version --close {hit[1]}（本版的行还有 {hit[0]}、{hit[1]} 两个版本名）；"
            f"也可能正有人在收：不是你收的，先问排这版的人，别自己收")


def mixed(rows, live):
    """本版的行不止一个版本名、又不是收到一半：给人的话。本版节点行在谁名下谁是本版，别的行逐条叫人改回。"""
    now = [r for r in rows if plan_of(r) == NOW and ver_of(r)]
    names = ordered((ver_of(r) for r in now), live)
    keep = [v for v in names if any(r.get("节点") and ver_of(r) == v for r in now)]
    if len(keep) != 1:
        return f"本版的行「版本」有 {'、'.join(names)} {len(names)} 个名，像是在表里改的：在表里改成同一个（本版节点行的那个名）"
    odd = sorted((r for r in now if ver_of(r) != keep[0]), key=order)
    return (f"本版是 {keep[0]}，{'、'.join(f'{named(r)} 却写着 {ver_of(r)}' for r in odd)}，像是在表里改的：在表里改回 {keep[0]}"
            f"（要排到后面那版的，改回后 move {label(odd[0])} --to 版本 --ver {ver_of(odd[0])}）")


def doing(base, ids, rows=None):
    """排进本版的需求连着的链路：线索、待排的改在做（add 版本 · move 进本版 · version --close 共用）。rows：读好的链路表 {record_id: 行}。"""
    ids = list(dict.fromkeys(ids))
    if rows is None:
        rows = {r["record_id"]: r for r in read(base, "链路")} if ids else {}
    up = {rid: rows[rid] for rid in ids if rid in rows and one(rows[rid].get("阶段")) in ("线索", "待排")}
    if up:
        val = typed(fields(base, "链路").get("阶段") or die("链路没有「阶段」列：先跑 init"), "在做")
        lark("+record-batch-update", "--base-token", base, "--table-id", "链路", "--json",
             json.dumps({"update_records": {rid: {"阶段": val} for rid in up}}, ensure_ascii=False))
        readback(base, "链路", {rid: {"阶段": val} for rid in up})
        for r in up.values():
            print(f"链路 {label(r)} 阶段 {one(r.get('阶段'))} → 在做")


def add(base, a, link, owners, people):
    table = "需求池" if a.table == "需求" else a.table  # 需求默认进需求池
    if a.note and table != "沟通":
        die("--note 只用于沟通纪要")
    try:
        with (open(a.file, encoding="utf-8") if a.file != "-" else sys.stdin) as f:
            data = json.load(f, strict=False)  # 字符串里的真换行照收（zsh 的 echo 会把 \n 变成换行）
    except OSError as e:
        die(f"读不到 {a.file}：{e.strerror}")
    except ValueError as e:
        die(f"不是合法的 JSON：{e}；写成一个数组、每行一个对象、键是列名，如 [{{\"需求\": \"能搜\", \"链路\": \"S35\"}}]")
    data = data if isinstance(data, list) else [data]
    if not data:
        die("没有要加的行")
    got = insert(base, table, data, people, owners, note=a.note)
    for no, head, _ in got:
        print(f"{no} · {head}")
    if table == "版本":  # 直接进本版：连着的链路和 move 进本版一样改在做
        doing(base, [y["id"] for _, _, new in got for y in new.get("链路") or []])
    print(f"表 {link}")


def insert(base, table, data, people, owners, *, note=False):
    """一批行核过（一行不过整批不写）、发号、写、读回：回 [(编号或 record_id, 首列, 写进去的格)]。add 和 patrol --send 共用。"""
    fam, first, fmt = family(table), next(iter(TABLES[table])), ID.get(table)
    series = [t for t in ID if fmt and ID[t] == fmt]  # 同一串号的表都读：取最大 +1
    have = {t: read(base, t) for t in series}
    live, todo = fields(base, table), []
    for i, r in enumerate(data, 1):  # 一行不过整批不写
        try:
            if not isinstance(r, dict):
                die(f"要是一个对象：{r!r}")
            raw = {k: (arg(v), False) for k, v in r.items()}
            if table == "调研" and arg(r.get("来源")).casefold() == REVIEW_SOURCE.casefold() and arg(r.get("类型")) == "提案":
                raw.setdefault("决策", ("待讨论", False))
            for t, c, v in (("需求", "状态", "待确认"), ("链路", "阶段", "线索"), ("调研", "状态", "待调研"), ("反馈", "状态", "新"),
                            ("待办", "状态", "待办"), ("待办", "优先级", "中")):
                if fam == t:
                    raw.setdefault(c, (v, False))
            if table == "沟通":
                if note:
                    # 已安装的飞书提醒看「给谁」和「已回」。创建时就清空收件人并归档。
                    for col in ("给谁", "类型"):
                        if arg(r.get(col)):
                            die(f"沟通纪要的「{col}」应留空，把交谈对象和原话写在内容里")
                        raw[col] = ("", False)
                status = "关了" if note else "开着"
                if raw.setdefault("状态", (status, False))[0] != status:
                    die("沟通纪要的状态必须是关了" if note else "add 沟通一律开着")
            new = cells(base, table, raw, {}, live, have, owners)
            guard(table, {}, new, have.get("链路", []) + todo, lambda: me(people))
        except SystemExit as e:
            die(f"第 {i} 条：{str(e.code).removeprefix('✗ ')}")
        todo.append(new)
    if table == "版本":
        ver = current(fetch(base, have, "版本"), live)
        for new in todo:
            new["版本"], new["排期"] = [ver], [NOW]
    if fmt:
        top = max((order(r)[1] for t in series for r in have[t]), default=0)
        for n, new in enumerate(todo, top + 1):
            new["编号"] = fmt % n
    got = lark("+record-batch-create", "--base-token", base, "--table-id", table, "--json", json.dumps({"create_records": todo}, ensure_ascii=False))
    rids = find(got, "record_id_list") or []
    if len(rids) != len(todo):
        die(f"写了 {len(todo)} 行、只回了 {len(rids)} 个 record_id：别重跑 add，先 list {table} 查")
    back = readback(base, table, dict(zip(rids, todo)), exact_dates=table == "待办")
    nos = renumber(base, table, {rid: new["编号"] for rid, new in zip(rids, todo)}, back) if fmt else {r["record_id"]: r.get("编号") for r in back}
    return [(nos.get(rid) or rid, plain(new.get(first)), new) for rid, new in zip(rids, todo)]


def proposal_ids(row):
    """只认需求来源里的「调研 DY-xxx」，与转需求的反查同口径。"""
    return sorted(set(re.findall(r"调研[ \t]*(DY-\d+)(?![A-Za-z0-9])", plain(row.get("来源")))))


def link_proposal(base, old, new):
    """人确认整条提案已转需求后才调。以需求来源为准，不能拿提案正文里提及的需求充数。"""
    key = plain(old.get("编号"))
    if not re.fullmatch(r"DY-\d+", key):
        die("转需求要有调研编号 DY-xxx，先核对调研表的编号前缀")
    ids, seen = set(), Counter()
    for table in NEED_TABLES:
        cols = ["编号", "来源"] + (["节点"] if table == "版本" else [])
        for row in read(base, table, only=cols):
            number = plain(row.get("编号"))
            if row.get("节点"):
                continue
            seen[number] += 1
            if key in proposal_ids(row):
                if not re.fullmatch(r"NO\.\d+", number):
                    die(f"有需求引用调研 {key} 但编号不完整，没改决策")
                ids.add(number)
    for number in sorted(ids):
        if seen[number] > 1:
            die(f"{number} 重号或挪行未完成，先核对再转需求，没改决策")
    if not ids:
        die(f"没有需求在来源里写「调研 {key}」，没改决策。先核对需求池和版本表")
    note = "转需求 " + "、".join(sorted(ids))
    was = plain(new.get("结论", old.get("结论")))
    if note not in was.splitlines():
        new["结论"] = (was + "\n" if was else "") + note


def need_changes(old, new, raw):
    """普通 set 复用已经读到的行。重开时把旧证据留进度，没核清多任务不能直接交齐。"""
    row = {**old, **new}
    before, after = one(old.get("状态")), one(row.get("状态"))
    if after in CHECKING and before != after:
        if before in (*DONE, "验收未过"):
            die("先确认重开范围，状态改进行中并保留原签收或失败记录")
        many = len(pm.scope(row)[3]) > 1 or len(pm.scope(old)[3]) > 1
        if many and (before not in CHECKING or after == "待验收" and phase(old) in ("待核对", "等合并", "等装入")):
            die("有多项任务，先 progress <编号> --check <文件> 核对，再用 deliver 回写。只交一项可先追加 PR 和进度")
    changed = pm.scope(old) != pm.scope(row)
    if changed and (before, after) == CHECKING:
        die("测过的是原来的范围。先只改范围，照新的测过再写「待验收」")
    reopen = after == "进行中" and before in (*DONE, *CHECKING, "验收未过") or after == "待测试" and before == "待验收"  # 后一种是退回重测
    if changed and before in DONE and after == before:
        die("已经结束，改范围或任务前先明确重开")
    if (changed or reopen) and (old.get("验收证据") or old.get("复核人") or before in (*DONE, "验收未过")):
        if new.get("验收证据") or new.get("复核人"):
            die("改范围或重开后要重新核对验证依据，不能同时沿用旧结论")
        if "进度" in raw and not raw["进度"][1]:
            die("改范围或重开请用进度+=，保留原记录")
        record = pm.archive(old, today())
        new["进度"] = "\n".join(filter(None, (plain(row.get("进度")), record)))
        for col in ("验收证据", "复核人"):
            if old.get(col):
                new[col] = None


def repeated(old, new, raw):
    """只对同一任务或 PR 的追加重放去重。整格覆盖和显式清空仍走原检查。"""
    refs = raw.keys() & {"任务", "PR"}
    if not refs or not all(raw[k][1] for k in refs) or new.keys() - {"任务", "PR", "状态", "进度"}:
        return False
    if any(plain(old.get(k)) != plain(new[k]) for k in new.keys() - {"进度"}):
        return False
    if "进度" not in raw:
        return True
    was = plain(old.get("进度")).strip()
    note = plain(new["进度"]).removeprefix(was + "\n")
    return raw["进度"][1] and bool(note) and (was == note or was.endswith("\n" + note))


def pairs(ps, t):
    """set 的 <列>=<值> · <列>+=<值> → {列: (字符串, 是不是 +=)}。"""
    raw = {}
    for p in ps:
        m = re.fullmatch(r"([^=+]+)(\+?)=(.*)", p, re.S)
        if not m:
            die(f"要写成 <列>=<值> 或 <列>+=<值>：{p}")
        col, val, more = m[1].strip(), m[3], bool(m[2])
        if t in NEED_TABLES and col in ("任务", "PR") and more and col in raw and raw[col][1]:
            val = pm.append_unique(col, raw[col][0], val)
        raw[col] = (val, more)
    return raw


MULTI = ("待办", "沟通", "反馈")  # set 几个编号一起改只给这三张：别的表 set 有跨行动作（重开 · 挪行中间态 · 调研转需求回写），一次写几行容易写一半


def update_many(base, a, keys, owners, people):
    """set 几个编号写一样的值：表只读一次，每行照单条全核（cells · guard），有一行找不到或不过就一行都不写；都过了一次写、一次读回。"""
    if a.table not in MULTI:
        die(f"几个编号一起改只给待办、沟通、反馈，别的一条一条改（{a.table} 一次给一个编号）")
    if a.by is not None:
        die("--by 只给 set 需求 <编号> 状态=已验收 用")
    t = a.table
    have = {t: read(base, t)}
    raw, live, todo = pairs(a.pairs, t), fields(base, t), {}
    for key in keys:
        try:
            old = locate([(t, r) for r in have[t]], key)[1]
            new = cells(base, t, raw, old, live, have, owners)
            guard(t, old, new, [], lambda: me(people), raw=raw)
        except SystemExit as e:
            die(f"{key} 不过，{len(keys)} 条一条都没改：{str(e).removeprefix('✗ ')}")
        todo.setdefault(old["record_id"], (old, new))  # 编号和 record_id 指到同一行的只写一次
    want = {rid: new for rid, (_, new) in todo.items()}
    lark("+record-batch-update", "--base-token", base, "--table-id", t, "--json", json.dumps({"update_records": want}, ensure_ascii=False))
    readback(base, t, want, exact_dates=t == "待办")
    for old, _ in todo.values():
        print(f"{named(old)} 改了 {'、'.join(raw)}")


def update(base, a, owners, people):
    keys = numbers(a.id)
    if len(keys) > 1:
        return update_many(base, a, keys, owners, people)
    key = keys[0]
    tabs = NEED_TABLES if family(a.table) == "需求" else (a.table,)  # 需求两张都读：找行、核挪行中间态、提醒前置
    have = {t: read(base, t) for t in tabs}
    t, old = locate([(t, r) for t in tabs for r in have[t]], key)
    if a.table in NEED_TABLES and t != a.table:
        die(f"{key} 在{t}，不在{a.table}（表名写「需求」两张一起找）")
    if old.get("节点"):
        die("节点行只能经 version --node 写")
    raw = pairs(a.pairs, t)
    by = a.by and a.by.strip()
    if a.by is not None:  # 人在对话里明说这条过了，AI 照他的话代改；或者测过了，产品经理对照原需求收。进度记是谁收的
        if t not in NEED_TABLES or raw.get("状态", ("",))[0] != "已验收":
            die("--by 只给 set 需求 <编号> 状态=已验收 用")
        if "进度" in raw:
            die("带 --by 时进度由工具接「<日期> <谁> 验收过了」，别另写进度")
        if by == PM:
            if extra := raw.keys() - {"状态", "备注"}:
                die(f"{PM}收的时候只改状态，别同时改{'、'.join(sorted(extra))}。范围或证据变了要重新测过再收")
            if one(old.get("状态")) != "待验收" or phase(old) != "等人收":
                die(f"{named(old)} 现在{one(old.get('状态')) or '状态没填'}，{'还没测过' if phase(old) == '等测试' else pm.NEXT.get(phase(old), '还没到验收')}。"
                    f"测试负责人测过、写了验收证据和复核人，{PM}才能收")
            raw["进度"] = (AI_PASSED, True)
        else:
            by = next((k for k in people if k.casefold() == by.casefold()), None) or die(
                f"--by {a.by} 不在 [people] 里（有：{'、'.join(people) or '没配'}）：写说这条过了的那个人，或 {PM}")
            raw["进度"] = (f"{by} 说验收过了", True)
    live = fields(base, t)
    if t == "版本" and len(thisver(have["版本"])) > 1 and (hit := resumed(have["版本"], live)):
        print(redo_close(hit), file=sys.stderr)  # 收到一半：说一句，照写
    new = cells(base, t, raw, old, live, have, owners)
    if t in NEED_TABLES:
        need_changes(old, new, raw)
    if t == "调研" and one(new.get("决策")) == "已转需求":
        link_proposal(base, old, new)
    guard(t, old, new, have.get("链路", []), lambda: me(people), by, raw=raw)
    if t in NEED_TABLES and repeated(old, new, raw):
        print(f"{named(old)} 已记录，无变化")
        return
    rid = old["record_id"]
    lark("+record-batch-update", "--base-token", base, "--table-id", t, "--json", json.dumps({"update_records": {rid: new}}, ensure_ascii=False))
    readback(base, t, {rid: new}, exact_dates=t == "待办")
    print(f"{named(old)} 改了 {'、'.join(dict.fromkeys([*raw, *new]) if t in NEED_TABLES else raw)}")
    if t in NEED_TABLES:
        remind(have, t, old, new)


SAME = ("版本", "排期", "节点")  # 两张需求表只差这三列，只由工具写


def stamp(v):
    """日期 → 毫秒：读出来是带时区的串，挪行写回也用毫秒，免得照表的时区挪一天。"""
    return int(v) if isinstance(v, (int, float)) else int(utc(v).timestamp() * 1000)


def norm(f, v):
    """挪行比对：一格 → 可比的值，空的（null · "" · [] · 不勾）都是 None。照线上类型，项目自加的列也比得了。"""
    if v is None or v is False or v == "" or v == []:
        return None
    if f.get("type") == "link":
        return sorted(x["id"] for x in v)
    if f.get("type") == "datetime":
        return stamp(v)
    return sorted(v) if isinstance(v, list) and all(isinstance(x, str) for x in v) else v


def carry(f, v):
    """读出来的一格 → 原样写进另一张表的值：关联只留 id，日期写毫秒。"""
    if norm(f, v) is None:
        return None
    return [{"id": x["id"]} for x in v] if f["type"] == "link" else stamp(v) if f["type"] == "datetime" else v


def say(f, v, whole=False):
    n = norm(f, v)
    if n is None:
        return "空"
    if f.get("type") == "datetime":
        return when(n)  # 不照列的格式：同一天不同时刻也要看得出差在哪
    s = ",".join(map(str, n)) if isinstance(n, list) else str(n)
    return (s if whole else cut(s)).replace("\n", "⏎")


def tell(s):
    print(f"… {s}", file=sys.stderr, flush=True)  # move 一步十几秒：打到 stderr，人知道没卡住


def differ(cols, a, b, progress=None):
    """两行逐格比，返回对不上的列；progress 给了，b 的「进度」照它认。"""
    return [c for c, f in cols.items()
            if (not progress.fullmatch(b.get(c) or "") if progress and c == "进度" else norm(f, a.get(c)) != norm(f, b.get(c)))]


def again(check):
    """写完读不到时隔 WAIT 秒重读，最多两次；返回最后一次查出的问题（空 = 对了）。"""
    for i in range(3):
        bad = check()
        if not bad or i == 2:
            return bad
        time.sleep(WAIT)


def move(base, a, people):
    """挪行，唯一会删行的动作：宁可停、不可丢。新行建好、读回对上、旧行没被人动、对面的反向列连上新行，才删旧行（删行时飞书自己把旧行
    从对面摘掉）；任一步不对就停、不删，最坏是同一编号两张表各一行、关联都在。不留本机日志：重跑照现场接着做（方向照新行进度里那句认；
    两行对得上、连的一样（旧行关联都空着的不比），从第 4 步接着，对不上停下让人定）。"""
    to = a.to
    src = next(t for t in NEED_TABLES if t != to)
    live = {t: fields(base, t) for t in NEED_TABLES}
    put = {t: {c: f for c, f in live[t].items() if f.get("type") not in READONLY} for t in NEED_TABLES}  # 可写列
    cols = {c: f for c, f in put[src].items() if c not in SAME}
    off = [f"只{t}有：{'、'.join(sorted(x))}" for t, x in ((src, set(cols) - set(put[to])), (to, set(put[to]) - set(cols) - set(SAME))) if x]
    off += [f"「{c}」{src}是{kind(f)}、{to}是{kind(put[to][c])}" for c, f in cols.items() if c in put[to] and kind(f) != kind(put[to][c])]
    if off:
        die("两张需求表能写的列除版本 · 排期 · 节点外要一样，挪行才不丢格；什么都没改，人在表里补齐再挪：\n" + "\n".join(f"  {x}" for x in off)
            + ("\n「备注」不用手加：跑一次 needs-lark.py init 就补上" if ("备注" in cols) != ("备注" in put[to]) else ""))
    links = {c: f for c, f in cols.items() if f["type"] == "link"}
    only = lambda a, b: [c for c, f in links.items() if set(norm(f, a.get(c)) or []) - set(norm(f, b.get(c)) or [])]  # a 连着、b 没连的列
    flat = {c: f for c, f in cols.items() if f["type"] not in ("link", "attachment")}  # 两行对不对得上只比这些：关联另核（lack）、附件不搬
    lack = lambda o, n: [] if all(norm(f, o.get(c)) is None for c, f in links.items()) else [  # 两行连的不一样的列；旧行关联都空着
        c for c, f in links.items() if norm(f, o.get(c)) != norm(f, n.get(c))]  # （15.0.0 的 move 清过）只要新行连着就过
    STOP.update(say="move ", step="1", redo=f"move {' '.join(dict.fromkeys(a.ids))} --to {to}" + (f" --ver {a.ver}" if a.ver else ""))
    have = {t: read(base, t) for t in NEED_TABLES}  # 1. 读源行，这份就是快照
    if to != "版本" and a.ver:
        die("--ver 只配 --to 版本；什么都没改")
    aim = []

    def target():
        """进版本写的 (版本, 排期)：不带 --ver 或正好是本版名进本版，别的名进那个后续版本；没有本版、表里也没有后续的行，带了 --ver 就开第一版。
        只在建新行、原地改时认：续跑挪了一半的照新行现在的版本走，收版本做到一半时也能续。"""
        if not aim:
            now = current(have["版本"], live["版本"], a.ver)
            ver = a.ver or now
            if closed(have["版本"], ver):
                die(f"{ver} 是往期的版本，排不进去；什么都没改")
            aim.extend((ver, NOW if ver == now else LATER))
        return aim
    if a.note and re.search(r"[\r\n]", a.note):
        die("--note 只写一行（进度里那句逐行认，带换行的续跑认不出）；什么都没改")
    day, note = today(), f"：{a.note}" if a.note else ""
    hold = lambda no, st: die(f"{no} 是{st}，不能排到后面的版本：先 set 需求 {no} 状态=已确认（任务、进度留着）再挪；什么都没改")
    todo = []  # 每个编号：no · old（快照）· new · line（进度追加的那句）· step（从第几步做）· again（接上回的）· was（原地改前的排期 · 版本）
    for no in dict.fromkeys(a.ids):
        at = {t: [r for r in have[t] if r.get("编号") == no and not r.get("节点")] for t in NEED_TABLES}
        old, new = (at[src] or [None])[0], (at[to] or [None])[0]
        if len(at[to]) > 1 and old and all(way({src: old, to: r}) == to and not differ(flat, old, r, grew(old, to)) for r in at[to]):
            n = len(at[to])  # 都是从旧行挪出来的副本：留一行，删多的（界面上看不到 record_id，几行一样删哪行都行）
            die(f"{to}多建了 {n - 1} 行（两人同时挪）：在表里删掉{to}里编号 {no} 的任意 {n - 1} 行（这 {n} 行一样），再重跑这条 move；什么都没改")
        for t, hit in at.items():
            if len(hit) > 1:
                die(f"{t}里编号 {no} 有 {len(hit)} 行（有人在表里改重了），先在表里改成不重的再来；什么都没改")
        x = {"no": no, "old": old, "new": new}
        todo.append(x)
        if not old:
            if not new:
                die(f"版本、需求池里都没有 {no}；什么都没改")
            x["step"] = 6  # 已经挪完（或本来就在）：只照跑第 6、7 步
            if to == "版本" and (plan_of(new), ver_of(new)) != (target()[1], target()[0]):  # 已在版本表：原地改版本 · 排期
                ver, plan = target()
                st, p, v = state(to, new), plan_of(new), ver_of(new)
                if plan == LATER and st in OPEN:
                    hold(no, st)
                if plan == NOW and blank(new.get("负责人")):
                    die(f"{no} 没有负责人，进不了本版：先 set 需求 {no} 负责人=<名> 再挪；什么都没改")
                x["was"] = (p, v)
                why = (a.note or "").removeprefix("重开").lstrip("：: ")  # 那句已带「重开」，--note 开头再写一遍的去掉
                x["line"] = f"{day} {v or '往期'} {st or '状态空'}，重开排进 {ver}{'：' + why if why else ''}" if p == PAST else f"{day} 排进 {ver}{note}"
            continue
        if to == "需求池" and not new and plan_of(old) == PAST:
            die(f"{no} 排在往期 {ver_of(old)}。往期的行不回需求池（那一版的记录会少一条）：要重做先 move {no} --to 版本 排回本版；什么都没改")
        if new:  # 两张表各一行：先照进度里那句认是不是挪了一半、往哪挪，再核负责人、状态（同号的两条需求先叫人改号）
            d = way({src: old, to: new})
            if not d:
                die(f"{no} {src}、{to}各有一行，「需求」不一样或进度里没有排进 / 收回那句，是两条不同的需求同号：人在表里把其中一行的编号改掉"
                    "（mine --all 给了空着的号，工具不写编号）；什么都没改")
            if d != to:
                die(f"{no} 上回是挪进{d}、没挪完：重跑 {redo(no, d, [{src: old, to: new}[d]])}；什么都没改")
        st, was = state(src, old), state(to, new) if new else ""  # 续跑（新行已在）时 set 拒挪了一半的行：叫人在表里改，照新行现在的值
        if to == "需求池" and st in OPEN:
            own = only(new, old) if new else []
            die(f"{no} 是{st}，不能挪回需求池：" + (
                f"在表里把{src}那行的状态改回和{to}那行一样（{was}）再重跑这条 move；要留在本版就在表里删掉{to}那行"
                + (f"（「{'、'.join(own)}」只有它连着，先在{src}那行连上）" if own else "") if was and was not in OPEN else
                "在表里把两行的状态都改成已确认（任务、进度留着）再重跑这条 move" if new else
                f"先 set 需求 {no} 状态=已确认（任务、进度留着）再挪") + "；什么都没改")
        if to == "版本" and not new and target()[1] == LATER and st in OPEN:
            hold(no, st)
        aimed = plan_of(new) if new and len(thisver(have["版本"])) > 1 else target()[1] if to == "版本" else None  # 续跑照 --ver 核（收版本做到一半认不出本版时照新行）
        if aimed == NOW and blank(old.get("负责人")):
            them = "、".join(new.get("负责人") or []) if new and isinstance(new.get("负责人"), list) else (new or {}).get("负责人") or ""
            die(f"{no} 没有负责人，进不了本版：" + (f"在表里给{src}那行填上和{to}那行一样的负责人（{them}）再重跑这条 move" if them else
                                                    "在表里给两行填上同一个负责人再重跑这条 move" if new else
                                                    f"先 set 需求 {no} 负责人=<名> 再挪") + "；什么都没改")
        files = [c for c, f in cols.items() if f["type"] == "attachment" and norm(f, old.get(c))]
        if files:
            die(f"{no} 的{'、'.join(files)}有附件，工具不搬附件：人在表里挪这一行；什么都没改")
        x["line"] = (f"{day} 排进 {ver_of(new) if new else target()[0]}{note}" if to == "版本"
                     else f"{day} {one(old.get('版本')) or '本版'} 收回需求池{note}")
        if not new:
            if blank(old.get("链路")):  # add · set 都要挂链路：空着的是人手加的行，或关联被 15.0.0 的 move 清过、新行又被删了
                die(f"{no} 在{src}没挂链路：先 set 需求 {no} 链路=S<号> 再挪（关联被 move 清过的，照这行的「修改记录」把沟通、项目表的关联也在表里补上）；什么都没改")
            miss = [f"「{c}」没有选项 {v}" for c, f in cols.items() if f["type"] == "select"
                    for v in norm(f, old.get(c)) or [] if v not in {o["name"] for o in put[to][c].get("options") or []}]
            if miss:  # 单选 · 多选写没有的值飞书都拒：先拦
                die(f"{no} 挪不过去：{to}{'、'.join(miss)}（先跑 init 或人在表里加选项）；什么都没改")
            x["step"] = 2
            continue
        bad = differ(flat, old, new, grew(old, to))
        if bad:  # 进度打全文：长了截前面两边一样，看不出差在哪
            diff = "\n".join(f"  {c}：{src}「{say(flat[c], old.get(c), c == '进度')}」 / {to}「{say(flat[c], new.get(c), c == '进度')}」" for c in bad)
            if "进度" in bad:  # 进度不能抄成一样：那句只该在新行，抄过去就认不出是挪了一半
                diff += (f"\n  进度别抄成一样：{to}那行改成{src}那行的进度、换行、再接「{max(told(new, to) - told(old, to), default=x['line'])}」，"
                         f"这句别抄进{src}那行")
            if "需求" in bad:  # 可能是同一条被改过字，也可能是两条不同的需求同号、进度碰巧接得上：分不清，不叫删行
                die(f"{no} {src}、{to}各有一行，「需求」不一样；什么都没删：\n{diff}\n是同一条需求被改过字：在表里改成一样后重跑这条 move。"
                    "是两条不同的需求同号：把其中一行的编号改掉（mine --all 给了空着的号，工具不写编号），别删行")
            more, less = only(new, old), only(old, new)  # 只有新行 / 只有旧行连着的
            die(f"{no} {src}、{to}各有一行，对不上（上回 move 没做完，之后有人改过）；什么都没删：\n{diff}\n人定留哪边：在表里把差的格改成一样后重跑这条 move" +
                (f"。两行都别删：「{'、'.join(less)}」只有{src}那行连着、「{'、'.join(more)}」只有{to}那行连着，删哪行都丢关联" if more and less else
                 f"；或删{src}那行（留挪过去的）。别删{to}那行：「{'、'.join(more)}」只有它连着，删了就没了" if more else
                 f"；或删掉不要的那行，一般是{to}那行（上回没挪完建的新行），{src}的旧行内容和关联都还在，删了重跑就从头挪"))
        short = lack(old, new)
        if short:
            name = {r["record_id"]: label(r) for c in short for r in read(base, links[c]["link_table"])}  # 关联显示成对方编号（没编号的认 record_id）
            diff = "\n".join(f"  {c}：" + " / ".join(f"{t}「{', '.join(name.get(i, i) for i in norm(links[c], r.get(c)) or []) or '空'}」"
                                                    for t, r in ((src, old), (to, new))) for c in short)
            die(f"{no} {src}、{to}两行连的不一样；什么都没删：\n{diff}\n人在表里改成一样后重跑这条 move")
        x["step"], x["again"] = 4, True

    def look(x, now):
        """挪到一半的一行：旧行还是快照，目标表同号的正好是新行那一行、和旧行对得上。返回问题。"""
        no, o = x["no"], next((r for r in now[src] if r["record_id"] == x["old"]["record_id"]), None)
        same = [r for r in now[to] if r.get("编号") == no]
        out = [f"{no} {src}的旧行不见了"] if o is None else [f"{no} 旧行「{c}」改了" for c in differ(put[src], x["old"], o)]
        if [r["record_id"] for r in same] != [x["new"]["record_id"]]:
            out.append(f"{no} {to}里同号的有 {len(same)} 行，不是只有挪过去的那行")
        else:
            out += [f"{no} 新行「{c}」和旧行对不上" for c in differ(flat, x["old"], same[0], grew(x["old"], to))]
            out += [f"{no} 新行「{c}」和旧行连的不一样" for c in lack(x["old"], same[0])]
        return out

    STOP["step"] = "2"
    if to == "版本" and any(x.get("was") or x["step"] == 2 for x in todo):  # 新版本名先补进「版本」列的选项：单选写没有的值飞书拒
        add_options(base, "版本", [target()[0]], "版本", seen=live["版本"].get("版本") or die("版本表没有「版本」列：先跑 init"))
    here = [x for x in todo if x.get("was")]
    if here:  # 已在版本表的：原地改版本 · 排期，进度接一句，不建不删
        ver, plan = target()
        ups = {x["new"]["record_id"]: {"版本": [ver], "排期": [plan], "进度": (plain(x["new"].get("进度")) + "\n" if x["new"].get("进度") else "") + x["line"]}
               for x in here}
        lark("+record-batch-update", "--base-token", base, "--table-id", to, "--json", json.dumps({"update_records": ups}, ensure_ascii=False))
        readback(base, to, ups)
        for x in here:
            x["new"] = {**x["new"], **ups[x["new"]["record_id"]]}
    fresh = [x for x in todo if x["step"] == 2]
    if fresh:  # 2. 目标表建新行：可写列原样带（含关联、项目自加的列），进度追加一句
        tell(f"在{to}建新行{SLOW}")
        rows = []
        for x in fresh:
            row = {c: carry(f, x["old"].get(c)) for c, f in cols.items() if f["type"] != "attachment"}
            row["进度"] = (x["old"]["进度"] + "\n" if x["old"].get("进度") else "") + x["line"]
            rows.append({**row, "版本": [target()[0]], "排期": [target()[1]], "节点": False} if to == "版本" else row)
        got = lark("+record-batch-create", "--base-token", base, "--table-id", to, "--json", json.dumps({"create_records": rows}, ensure_ascii=False))
        rids = find(got, "record_id_list") or []
        if len(rids) != len(rows):
            die(f"{to}建了 {len(rows)} 行、只回了 {len(rids)} 个 record_id；旧行都没动，重跑这条 move 会照现场接着做")
        for x, rid, row in zip(fresh, rids, rows):
            x["new"] = {"record_id": rid, **row}

        STOP["step"] = "3"

        def made():  # 3. 读回新行，和要写的逐格比
            got = {r["record_id"]: r for r in read(base, to)}
            return [f"{x['no']} {c}" for x in fresh for c, v in x["new"].items()
                    if c != "record_id" and norm(live[to][c], got.get(x["new"]["record_id"], {}).get(c)) != norm(live[to][c], v)]
        bad = again(made)
        if bad:
            die(f"{to}建了新行、读回和要写的对不上（{'、'.join(bad)}）；旧行没删。去表里看一眼，改对了重跑这条 move")
    late = [x for x in todo if x["step"] <= 4]
    STOP["step"] = "4"
    if late:  # 4. 再读两张需求表和连着的表（链路、沟通、项目表）：旧行没人动、新行还在且对得上、对面的反向列连上了新行
        tell("核旧行没人动、关联跟到了新行" + ("" if fresh else SLOW))
        far, seen = {}, {}
        for c, f in live[to].items():
            if f.get("type") == "link" and f.get("bidirectional"):
                other = seen[f["link_table"]] = seen.get(f["link_table"]) or fields(base, f["link_table"])
                back = next((n for n, g in other.items() if g.get("id") == f.get("bidirectional_link_field_id")), None)
                if not back:
                    die(f"{to}「{c}」是双向关联，对面却找不到反向列：没法核关联有没有跟过去，旧行没删；去表里看一眼")
                far.setdefault(f["link_table"], []).append((c, back))

        def follow():
            now, rows = {t: read(base, t) for t in NEED_TABLES}, {tid: read(base, tid) for tid in far}
            bad = [b for x in late for b in look(x, now)]
            for x in late:  # 旧行还连着是对的：删行时飞书自己把它从对面摘掉
                n, rid = next((r for r in now[to] if r["record_id"] == x["new"]["record_id"]), {}), x["new"]["record_id"]
                bad += [f"{x['no']}「{c}」对面的「{back}」没跟上新行" for tid, sides in far.items() for c, back in sides
                        if sorted(r["record_id"] for r in rows[tid] if rid in {y["id"] for y in r.get(back) or []}) != (norm(live[to][c], n.get(c)) or [])]
            return bad
        bad = again(follow)
        if bad:
            die(f"删旧行前核到不对（{'；'.join(bad)}）；旧行没删。重跑这条 move 会比两张表的行，对不上就停下让人定")
        tell(f"删{src}的旧行")
        STOP["step"] = "5"
        lark("+record-delete", "--base-token", base, "--table-id", src, *(k for x in late for k in ("--record-id", x["old"]["record_id"])), "--yes")  # 5.
    nos = [x["no"] for x in todo]
    STOP["step"] = "6"

    def left():  # 6. 读回：编号只剩目标表一行
        now = {t: [r.get("编号") for r in read(base, t, only=["编号"])] for t in NEED_TABLES}
        return [f"{no}（{to} {now[to].count(no)} 行、{src} {now[src].count(no)} 行）" for no in nos if (now[to].count(no), now[src].count(no)) != (1, 0)]
    bad = again(left)
    if bad:
        die(f"挪完读回，编号不是只在{to}一行：{'、'.join(bad)}；去表里看一眼")
    STOP["step"] = "7"
    sched = lambda x: (plan_of(x["new"]), ver_of(x["new"]))  # 新行在版本表的排期和版本
    for x in todo:
        if x["step"] == 6 and not x.get("was"):
            print(f"{x['no']} 已在{to}")
        else:
            print(f"{x['no']} · {plain((x['old'] or x['new']).get('需求'))} → " + (" ".join(filter(None, sched(x))) if to == "版本" else to)
                  + (f"（原来{x['was'][0] or '排期空着'} {x['was'][1]}）" if x.get("was") else "") + ("（接上回没挪完的）" if x.get("again") else ""))
    cur = thisver(have["版本"])  # 排进后续版本：按版本号起页签的表给这版加个页签（做不成只说一句，不挡挪行）
    for v in dict.fromkeys(sched(x)[1] for x in todo if to == "版本" and sched(x)[0] == LATER):
        for line in add_tab(base, v, cur[0] if len(cur) == 1 else None):
            print(line)
    chains = list(dict.fromkeys(y["id"] for x in todo for y in x["new"].get("链路") or []))
    rows = {r["record_id"]: r for r in read(base, "链路")} if chains else {}  # 7. 进本版：链路是线索、待排的改在做；进后续版本不动；回需求池：只提醒
    doing(base, [y["id"] for x in todo if to == "版本" and sched(x)[0] == NOW for y in x["new"].get("链路") or []], rows)
    for x in todo:  # 往期重开排回本版：连着的链路停在做成 / 搁置的只提醒
        if (x.get("was") or ("",))[0] == PAST and sched(x)[0] == NOW:
            for r in (rows.get(y["id"]) for y in x["new"].get("链路") or []):
                if r and one(r.get("阶段")) in ("做成", "搁置"):
                    print(f"链路 {label(r)} 是{one(r.get('阶段'))}，它的需求 {x['no']} 重开排回本版了：要不要改回在做由人定，工具不改")
            st = state("版本", x["new"])
            if st in DONE:  # 不改的话收口清单照旧算它做完了
                print(f"{x['no']} 状态还是{st}：要重做 set 需求 {x['no']} 状态=进行中 任务+=<新短名>，不然收版本照旧算它做完")
    for r in (rows.get(rid) for rid in chains if to == "需求池"):
        if r and blank(r.get("版本里的需求")):
            print(f"链路 {label(r)} 在版本表里没有别的需求了（阶段 {one(r.get('阶段')) or '空'}）：要不要改阶段人定，工具不改")
    STOP.clear()
    boss = next((one(r.get("负责人")) for r in have["版本"] if r.get("节点") and plain(r.get("需求")) == "发版" and one(r.get("排期")) == NOW), "")  # 8. 该知会谁
    try:
        i = me(people).casefold()
    except SystemExit:  # 认不出我也照打
        i = None
    if boss.casefold() != i:
        print(f"排这版的人：{boss}（不是你就知会他）" if boss else "这版还没人排（「发版」那行没填负责人），没人可知会")


def node_rows(rows, ver, plan=None):
    return [r for r in rows if r.get("节点") and ver_of(r) == ver and (plan is None or plan_of(r) == plan)]


def by_deadline(nodes, field):
    """按表里显示的计划完成排。同一天的日期和没有日期的各自留原顺序。"""
    dated = [(r, show("版本", "计划完成", r.get("计划完成"), f=field)) for r in nodes]
    return sorted(dated, key=lambda pair: (not pair[1], pair[1]))


def create_nodes(base, ver, rows):
    rids = find(lark("+record-batch-create", "--base-token", base, "--table-id", "版本", "--json",
                     json.dumps({"create_records": rows}, ensure_ascii=False)), "record_id_list") or []
    if len(rids) != len(rows):
        die(f"建了 {len(rows)} 行节点、只回了 {len(rids)} 个 record_id：去表里看版本 {ver} 的节点行，多建的删掉")
    return node_rows(readback(base, "版本", dict(zip(rids, rows)), exact_dates=True), ver)


def matching_node(nodes, name, where):
    squash = lambda x: re.sub(r"\s+", "", x)  # 「全部PR提交」也认「全部 PR 提交」
    hit = [r for r in nodes if squash(plain(r.get("需求"))) == squash(name)]
    if len(hit) > 1:
        die(f"{where}里叫「{name}」的节点行有 {len(hit)} 行（节点行：{'、'.join(plain(r.get('需求')) for r in nodes)}）"
            "：两人同时收版本会多建，在表里删掉多的、留一行")
    return hit[0] if hit else None


def write_node(base, got, live, a):
    if not a.pairs:
        die("要写哪几格：version --node <节点名> <列>=<值>…")
    now = current(got, live, need=not a.ver)  # 收到一半时叫人先重跑，不把两版同名的节点当重行
    ver = a.ver or now
    if closed(got, ver):
        die(f"{ver} 是往期的版本，只能看节点，不能改；什么都没改")
    where = ver if a.ver else "本版"
    hit = matching_node(node_rows(got, ver), a.node, where)
    cols = {}
    for p in a.pairs:
        c, eq, v = p.partition("=")
        if not eq or c not in NODE_COLS:
            die(f"节点行只许写 {' · '.join(NODE_COLS)}，写成 <列>=<值>：{p}")
        cols[c] = typed(live.get(c) or die(f"版本表没有「{c}」列：先跑 init"), v)
    if hit:
        if plan_of(hit) == PAST:
            die(f"{ver} 的节点「{a.node}」在往期，不能改")
        patch(base, {hit["record_id"]: cols})
        print(f"节点「{plain(hit.get('需求'))}」改了 {'、'.join(cols)}")
        return
    add_options(base, "版本", [ver], "版本", seen=live.get("版本") or die("版本表没有「版本」列：先跑 init"))
    plan = NOW if ver == now else LATER
    row = {"需求": a.node, "节点": True, "版本": [ver], "排期": [plan], **cols}
    matching_node(create_nodes(base, ver, [row]), a.node, where)  # 两人同时加了同名节点也报
    print(f"{plan} {ver} 建了节点「{a.node}」，填了 {'、'.join(cols)}")


def version(base, a, owners, test, people):
    if a.backup_only and not (a.close or "").strip():
        die("--backup-only 要和 --close <新版本名> 一起用")
    if a.close is not None and a.ver is not None:
        die("--close 不和 --ver 一起用：version --close <新版本名> 收本版")
    if a.close is not None and (a.node is not None or a.pairs):
        die("--close 不和 --node 一起用：version --close 看收口清单，version --close <新版本名> 收")
    if a.pairs and not a.node:
        die("看指定版的节点用 version --ver <版本名>，填节点用 version --node <节点名> <列>=<值>…")
    got, live = read(base, "版本"), fields(base, "版本")  # 日期照列的格式显示，--node 照它转类型
    if a.close is not None:
        if not a.close.strip():
            return closing(base, got, live, people, test)
        folder = None if a.base else test.get("folder")
        return close(base, a.close.strip(), got, live, test, folder, a.backup_only)
    if a.node:
        return write_node(base, got, live, a)
    half = resumed(got, live)
    if half:
        print(redo_close(half))
    ver = a.ver or (half[0] if half else current(got, live, need=False))
    nodes = node_rows(got, ver, None if a.ver else NOW)
    print("版本：" + (ver or "没有本版（版本表里没有排期是本版的行）"))
    print("\n节点：" + ("" if nodes else "没有"))
    for r, end in by_deadline(nodes, live.get("计划完成")):
        start = show("版本", "计划开始", r.get("计划开始"), f=live.get("计划开始"))
        print(f"- {plain(r.get('需求'))} · 负责人 {one(r.get('负责人')) or '没填'}"
              + (f" · 计划开始 {start}" if start else "") + f" · 计划完成 {end or '没定'} · 进度 {cut(plain(r.get('进度'))) or '空'}")
    if a.ver:
        return
    if any(blank(r.get("计划完成")) for r in nodes):
        print("节点日期没定：跟人说「日期说给我，我来填」；人说了就 version --node <节点名> 计划完成=<日期>")
    work = [r for r in got if not r.get("节点") and plan_of(r) == NOW]
    n = Counter(state("版本", r) or "没填" for r in work)
    print("\n各状态：" + (" · ".join(f"{s} {n[s]}" for s in (*STATUS["需求"], "没填") if n[s]) or "没有需求"))
    print("\n每人：")
    by, names = {}, {o.casefold(): o for o in owners}
    for r in work:
        by.setdefault(one(r.get("负责人")).casefold(), []).append(r)
    for p in sorted(by, key=lambda p: (p == "", list(names).index(p) if p in names else len(names), p)):
        c = Counter(phase(r) for r in by[p])
        old = min((r for r in by[p] if state("版本", r) not in DONE), key=lambda r: (stale(r)[0] is not None, stale(r)[0] or EPOCH), default=None)  # 照人写的进度日期，收版本接的那句不算动
        ids = lambda s: f"（{'、'.join(named(r) for r in sorted(by[p], key=order) if phase(r) == s)}）" if c[s] and s != "进行中" else ""
        steps = ("进行中", "阻塞", *(s for s in pm.PENDING if c[s]), "等测试", "等人收", "验收未过")
        print(f"- {names.get(p) or p or '没负责人'}：" + " · ".join(f"{'在做' if s == '进行中' else s} {c[s]}{ids(s)}" for s in steps)
              + (f"；进度最久没动的是 {named(old)}（{stale(old)[1]}）" if old else ""))
    ver_todos(base, work, "本版需求连着的待办（没结束的）")
    later = Counter(one(r.get("版本")) or "没填版本" for r in got if not r.get("节点") and one(r.get("排期")) == LATER)
    print("\n后续：" + (" · ".join(f"{v} {later[v]} 条" for v in sorted(later, key=numeric)) or "没有"))
    print("\n" + (tested(test, ver) if ver else "本版测试：没有本版") + (behind_tests(test, came(got).get(ver), ver) if ver and not half else ""))
    show_runs(base, test, ver)


EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


def numeric(v):
    """版本名按里面的数排（0.2.0 在 0.10.0 前）。"""
    return [int(d) for d in re.findall(r"\d+", v)], v


def both_tables(have):
    """两张需求表同号的（挪了一半，或两条不同的需求同号）：[给人的话]。"""
    hit = lambda n: [(t, r) for t in NEED_TABLES for r in have[t] if r.get("编号") == n and not r.get("节点")]
    nos = {r.get("编号") for r in have["版本"] if not r.get("节点")} & {r.get("编号") for r in have["需求池"]} - {None}
    return [half(n, hit(n)) or CLASH.format(n) for n in sorted(nos)]


def closing(base, got, live, people, test):
    """version --close 不带名：收口清单，只读。末尾几句是给会话的：怎么问人、人说收以后怎么做（卡片只指到这）。"""
    ver = current(got, live)
    have = {"版本": got, "需求池": read(base, "需求池")}
    now = [r for r in got if plan_of(r) == NOW]
    work = sorted((r for r in now if not r.get("节点")), key=order)
    n = Counter(state("版本", r) for r in work)
    boss = next((one(r.get("负责人")) for r in now if r.get("节点") and plain(r.get("需求")) == "发版"), "")
    try:
        i = me(people).casefold()
    except SystemExit:  # 认不出我也照打
        i = None
    print(f"收版本 {ver}（清单，只读，什么都没写）\n")
    prev = came(got).get(ver)
    if prev and behind(base, prev, ver):  # 上回断在 ⑦、提示没人看见：不说就再也换不过来
        print(f"上回从 {prev} 收到 {ver} 没做完（版本表页签还叫「本版 {prev} …」）：先重跑 version --close {ver} 把页签和卡换完\n")
    print("排这版的人：" + ("空着（「发版」那行的负责人）：先问这版是不是他来排，是就 version --node 发版 负责人=<名>" if not boss else
                           f"{boss}（就是你）" if boss.casefold() == i else f"{boss}（他说收才收{'；不是你：只看清单' if i else ''}）"))
    print(f"做完的：已验收 {n['已验收']} 条 · 不做 {n['不做']} 条（收了记往期）")
    check = [r for r in work if state("版本", r) in CHECKING]
    print(f"\n待测试 {n['待测试']} 条 · 待验收 {n['待验收']} 条（按上次核对看下一步，合回装上再测，等人收的由产品经理或人决定，未收的带到下一版）")
    for r in check:
        print(f"- {label(r)} · {cut(plain(r.get('需求')))} · 负责人 {one(r.get('负责人')) or '没填'} · 复核人 {plain(r.get('复核人')) or '没填'} · {phase(r)}")
    left = [r for r in work if state("版本", r) not in (*DONE, *CHECKING)]
    back = [r for r in left if state("版本", r) == "待确认" and not notes(r)[0]]  # 没人认、进度里也没人写过一句
    print(f"\n没做完 {len(left)} 条（默认带到下一版；标「可退回」的是待确认、进度里没人写过的，才推荐退回需求池）")
    for r in left:
        print(f"- {label(r)} · {cut(plain(r.get('需求')))} · {state('版本', r) or '状态没填'} · {one(r.get('负责人')) or '没负责人'} · "
              f"{cut(latest(r)) or '进度空'}" + ("（可退回）" if r in back else ""))
    shut = ver_todos(base, work, "本版需求连着、没结束的待办", "（不挡收版本：需求带到下一版或退回需求池的，待办跟着走；"
                                                         "标「需求已收」的，知会里点名负责人办完或取消）")
    blank_plan = sorted((r for r in got if ver_of(r) == ver and not plan_of(r) and not r.get("节点")), key=order)
    if blank_plan:
        print(f"\n{ver} 名下排期空着的 {len(blank_plan)} 条（收版本不管它们：做完的在表里把排期填成往期，没做完的 move <编号> --to 版本）："
              + " · ".join(f"{named(r)}（{state('版本', r) or '状态没填'}）" for r in blank_plan))
    later = Counter(ver_of(r) for r in got if plan_of(r) == LATER and not r.get("节点"))
    print("\n后续：" + (" · ".join(f"{v} {later[v]} 条" for v in sorted(later, key=numeric)) + "（下一版叫这个名就接上）" if later else "没有"))
    nobody = {}  # 后续那版转本版时不核负责人：先说
    for r in sorted(got, key=order):
        if plan_of(r) == LATER and not r.get("节点") and blank(r.get("负责人")):
            nobody.setdefault(ver_of(r), []).append(named(r))
    for v in sorted(nobody, key=numeric):
        print(f"{v} 里没负责人的 {len(nobody[v])} 条：{' · '.join(nobody[v])}（转进本版前补：set 需求 <编号> 负责人=<名>）")
    every, missed = tests(test, "Bug与优化", "--version", ver) if test.get("tool") and test.get("base") else ([], None)
    every = every or []
    bugs = [r for r in every if r.get("处理状态") not in SHUT]
    if bugs:
        print(f"\n{ver} 没关的 bug {len(bugs)} 条（{split_bugs(bugs)}）：收的时候所属版本改成新版，像没做完的需求一样带过去")
    spot_check(ver, work, every, missed)
    show_runs(base, test, ver, closing=True)
    chains = read(base, "链路")
    need = lambda rid: [(t, r) for t in NEED_TABLES for r in have[t] if not r.get("节点") and rid in {y["id"] for y in r.get("链路") or []}]
    done = [c for c in sorted(chains, key=order) if one(c.get("阶段")) == "在做" and (hit := need(c["record_id"]))
            and all(state(t, r) in DONE for t, r in hit) and any(state(t, r) == "已验收" for t, r in hit)
            and any(t == "版本" and plan_of(r) == NOW for t, r in hit)]
    print("\n可记「做成」的链路（连着的需求全收完了；人定了 set 链路 S<号> 阶段=做成）：" +
          (" · ".join(f"{label(c)} {plain(c.get('链路'))}" for c in done) or "没有"))
    tasks = [r for r in work if state("版本", r) == "已验收" and not blank(r.get("任务"))]
    print("\n已验收带任务的（核代码在不在要发的提交里：先 fetch，逐个 git ls-tree <提交> workflow/tasks/<短名>/，没输出的就是不在）："
          + (" · ".join(f"{label(r)} {plain(r.get('任务'))}" for r in tasks) or "没有"))
    halfway = both_tables(have)
    if halfway:
        print("\n挪了一半的（先把 move 跑完再收）：\n" + "\n".join(f"- {h}" for h in halfway))
    who = boss or "排这版的人"
    name = f"人没说就用后续里的 {next(iter(later))}，回话里写明" if len(later) == 1 else "人没说就问一句再收"
    wait = f"；标可退回的 {len(back)} 条都退要等约 {-(-len(back) * 40 // 60)} 分钟，先说一句" if len(back) > 1 else ""
    print(f"\n问人（一屏问齐，每问带推荐；只有排这版的人说收才收，别人打的只回这屏）：\n"
          f"- 要发的提交或 tag：只认人给的，别推荐、别自己取 HEAD；人没给的，知会里写「提交 / tag：待 {who} 给」\n"
          f"- 没做完的：默认带到下一版，只推荐退回标「可退回」的\n"
          f"- 哪几条链路记「做成」\n"
          f"- 下一版叫什么：{name}\n" + ("- 后续里没负责人的谁来做（不补照收）\n" if nobody else "") +
          f"人给了提交：照「已验收带任务的」那行核代码；不在的同一屏问「先收还是等它合进来」，人只说收就照收，知会里写「NO.x 代码不在 <提交>，待核」\n"
          f"人说收以后：有退回或记做成的，先 version --close <新版本名> --backup-only，拿到备份链接再改表。"
          f"要退回的 move <编号> --to 需求池（一条约 40 秒{wait}；进行中 · 阻塞 · 验收未过的先 set 需求 <编号> 状态=已确认），"
          f"记做成的 set 链路 S<号> 阶段=做成，最后 version --close <新版本名>（约 2 分钟：跑前先跟人说一句，Bash 超时给 5 分钟；被超时打断就原样重跑）；收完给全员发一条知会（给谁空着）当收口记录，"
          f"头一句照它打的「知会头一句」，再写哪天、提交 / tag、退回几条" + ("、点名「需求已收」那几条待办的负责人" if shut else "") + "，提醒接 /hive 复盘、/hive 排版本")


def by_ai(r):
    """这条需求最后一次是产品经理（AI）收的，不是人说过的。"""
    return state("版本", r) == "已验收" and next((AI_PASSED in x for x in reversed(plain(r.get("进度")).splitlines()) if x.endswith("验收过了")), False)


def retested(r):
    """复测栏里有话才算复测关的。只有 PR，或只有 hive 交回时那行的，是交付记录。"""
    return any(x and not re.match(r"(?:https?://\S+/pull/\d+\S*|PR ?#?\d+)$|Hive [0-9a-f]{16}", x) for x in map(str.strip, r.get("复测", "").split("<br>")))


def spot_check(ver, work, bugs, missed=None):
    """收口清单里给人抽查的：AI 收的需求和复测关掉的 bug，随机抽 SAMPLE 条。照版本名和编号算先后，重跑还是同样几条。"""
    pool = {label(r): named(r) for r in work if by_ai(r)} | {f"bug {r['编号']}": bug_name(r) for r in bugs if r.get("处理状态") == "已修" and retested(r)}
    if missed:
        print(f"\nbug 没读成（{missed}）：没关的 bug 和下面的抽查里都没算，修好再跑一次这份清单")
    if pool:
        pick = sorted(pool, key=lambda x: hashlib.sha256(f"{ver} {x}".encode()).digest())[:SAMPLE]
        print(f"\n抽查 {len(pick)} 条（AI 收的共 {len(pool)} 条，随机抽的）：{' · '.join(pool[x] for x in sorted(pick))}\n"
              "对不上你要的就说「<编号> 验收没过」或「bug <号> 没好」，说差在哪")


NODES = ("开发完成", "测试完成", "发版")  # 旧版一行节点都没有时，新版照这三行建


def gone(rows):
    """照节点上的收版标记认出已收过的版本，旧版一行都没剩也认得出。"""
    return {old for r in rows if (old := from_version(r))}


def closed(rows, name):
    """还有本版行可能正在收。否则只要有往期行或收版标记就算收过，排期空着的行不影响。"""
    return name not in thisver(rows) and (any(ver_of(r) == name and plan_of(r) == PAST for r in rows) or name in gone(rows))


def backup_before_close(base, folder, old, new):
    tell(f"正在备份 {old} 的整份多维表格")
    tables = set(names(lark("+table-list", "--base-token", base)))
    if "版本" not in tables:
        die("没能列出原表的数据表，无法核对副本")
    copy_token, url = backup(base, folder, old, new)

    def check_copy():
        try:
            missing = tables - set(names(lark("+table-list", "--base-token", copy_token)))
            if missing:
                return "副本里还缺数据表：" + "、".join(sorted(missing))
            versions = thisver(read(copy_token, "版本", only=["排期", "版本"]))
        except SystemExit as e:
            return str(e)
        if versions != [old]:
            return f"副本里读到的本版是{'、'.join(versions) or '空'}，预期是 {old}。核实副本内容有误时，先把它改名留存"

    if error := again(check_copy):
        die(f"收版备份还没核实（{url}）：{error}")
    print(f"收版前整表备份（{old}）：{url}", flush=True)


def roll_nodes(base, rows, old, new, day):
    """② 新版有几行就沿用几行。排期和进度一起改，断到一半重跑只转剩下的后续行。返回是否新建。"""
    nodes = node_rows(rows, new)
    line = f"{day} 从 {old} 收过来"
    if nodes:
        updates = {}
        for r in nodes:
            if plan_of(r) == NOW:
                continue
            if plan_of(r) != LATER:
                die(f"{new} 的节点「{plain(r.get('需求'))}」排期不是后续，请先在表里核对")
            progress = plain(r.get("进度"))
            updates[r["record_id"]] = {"排期": [NOW], "进度": (progress + "\n" if progress else "") + line}
        patch(base, updates)
        return False
    mark = {"节点": True, "版本": [new], "排期": [NOW], "进度": line}
    made = [{"需求": plain(r.get("需求")), "负责人": r.get("负责人") or None, **mark}
            for r in node_rows(rows, old)] or [{"需求": n, **mark} for n in NODES]
    twice = Counter(plain(r.get("需求")) for r in create_nodes(base, new, made) if plan_of(r) == NOW)
    if any(n > 1 for n in twice.values()):
        print(f"{new} 的节点行重了（{'、'.join(f'{k} {n} 行' for k, n in twice.items() if n > 1)}，两人同时收？）：在表里删掉多的，每个留一行")
    return True


def close(base, new, got, live, test, folder, backup_only):
    """version --close <新版本名>：收本版。每步可重跑、照表里现场接着做，不留本机状态：⓪ 备份整表 ① 补选项 ② 沿用或新建新版节点行（进度接「<日期> 从 <旧> 收过来」，
    重跑照它认从哪版收到哪版）③ 没做完的带到新版、后续那版转本版 ④ 旧版做完的和旧节点行记往期 ⑤ 读回核 ⑥ 转进本版的链路改在做 ⑦ 版本表页签 · 总看板的卡换到新版
    （needs_views，做不成只说一句）⑧ 没关的 bug 带到新版（carry_bugs，做不成只说一句）⑨ 打总结。"""
    if "排期" not in live:
        die("版本表没有「排期」列：照 MIGRATIONS 15.3.0 在表里加上（单选：本版 · 后续 · 往期），再跑 init")
    if closed(got, new):
        die(f"{new} 已经收过了（往期里有）：换一个新的版本名；什么都没改" if any(ver_of(r) == new and plan_of(r) == PAST for r in got) else
            f"{new} 已经收过了（节点行里写着从它收过来）：换一个新的版本名；什么都没改")
    now = [r for r in got if plan_of(r) == NOW]
    names, hit = set(map(ver_of, now)), resumed(got, live)
    if "" in names:
        die(f"本版有行「版本」空着（{'、'.join(named(r) for r in sorted(now, key=order) if not ver_of(r))}）：先在表里填上；什么都没改")
    if not names:
        die("本版一行都没有（排期是本版的行），定不了收哪一版：先在表里把这版节点行的排期填成本版；什么都没改")
    if names == {new}:  # 本版已是这个名：认得出刚从哪版收过来（节点行里那句，或带过来的行进度里那句），还有没做完的就接着做完
        was = ordered((m[1] for r in now if not r.get("节点") for m in re.finditer(rf"(?m)^\d{{4}}-\d{{2}}-\d{{2}} (.+) 没做完，留到 {re.escape(new)}$", plain(r.get("进度")))), live)
        old = came(got).get(new) or (was[-1] if was else None)
        if not old:
            die(f"{new} 就是本版，认不出是从哪版收过来的，没收什么：要收 {new} 得给下一版起名（version --close <下一版名>）；"
                f"是上回收到 {new} 没做完（页签或总看板的卡还是旧版的），在本版任一节点行的进度里补一行「{today()} 从 <旧版名> 收过来」"
                f"（version --node <节点名> 进度=…，原有的话带上）再重跑 version --close {new}；什么都没改")
    elif hit and hit[1] == new or len(names) == 1:
        old = hit[0] if hit else next(iter(names))
    else:
        die(f"上回是收到 {hit[1]} 没做完：重跑 version --close {hit[1]}；什么都没改" if hit else f"定不了收哪一版：{mixed(got, live)}；什么都没改")
    if names != {new}:
        prev = came(got).get(old)
        if prev and behind(base, prev, old):
            die(f"上回从 {prev} 收到 {old} 没做完（版本表页签还叫「本版 {prev} …」）：先重跑 version --close {old}，再收 {new}；什么都没改")
        halfway = both_tables({"版本": got, "需求池": read(base, "需求池")})
        if halfway:
            die("有两张表同号的行，先处理完再收；什么都没改：\n" + "\n".join(f"  {h}" for h in halfway))
    if not backup_only:
        tell(f"收版本 {old} → {new}：整条约 2 分钟，做到哪打在这")
    if names == {old}:
        STOP.update(say="收版本", step="⓪", redo=f"version --close {new}" + (" --backup-only" if backup_only else ""))
        backup_before_close(base, folder, old, new)
        got = read(base, "版本")
        if {ver_of(r) for r in got if plan_of(r) == NOW} != {old}:
            die("备份期间本版已变，本次还没改原表。先看 version 核对收版进度")
        STOP.clear()
        if backup_only:
            return
    elif backup_only:
        die(f"已开始从 {old} 收到 {new}：重跑 version --close {new} 接着收")
    else:
        try:
            previous = backup(base, folder, old, new, create=False)
            tell(f"上次的收版前备份：{previous[1]}" if previous else f"本目录没有 {old} → {new} 的收版前副本，可在原收版人的记录里查备份链接")
        except SystemExit as e:
            tell(f"查不到上次的备份链接（{e}），可在原收版人的记录里找")
    day, made = today(), False
    STOP.update(say="收版本", step="①", redo=f"version --close {new}")
    try:
        if names != {new}:
            add_options(base, "版本", [new], "版本", seen=live.get("版本") or die("版本表没有「版本」列：先跑 init"))
            STOP["step"] = "②"
            made = roll_nodes(base, got, old, new, day)
            STOP["step"] = "③"
            got = read(base, "版本")  # 重读：读完表之后别人改的状态、进度照现场
            line = f"{day} {old} 没做完，留到 {new}"
            ups = {r["record_id"]: {"版本": [new], "进度": (plain(r.get("进度")) + "\n" if r.get("进度") else "") + line}
                   for r in got if ver_of(r) == old and plan_of(r) == NOW and not r.get("节点") and state("版本", r) not in DONE}
            turned = {r["record_id"] for r in got if not r.get("节点") and ver_of(r) == new and plan_of(r) == LATER}
            ups |= {rid: {"排期": [NOW]} for rid in turned}
            patch(base, ups)
            STOP["step"] = "④"
            got = read(base, "版本")  # 只记做完的和旧节点行：③ 之后有人排进旧版的没做完的留着，⑤ 报、重跑时 ③ 带走
            patch(base, {r["record_id"]: {"排期": [PAST]} for r in got
                         if ver_of(r) == old and plan_of(r) == NOW and (r.get("节点") or state("版本", r) in DONE)})
            STOP["step"] = "⑤"
            got = read(base, "版本")
            away = [r for r in sorted(got, key=order) if r["record_id"] in turned and plan_of(r) == NOW and ver_of(r) not in (old, new)]
            if away:  # ③ 读完表、写之前有人把后续那版的行挪去别的后续版本：③ 只写了排期，放回后续
                patch(base, {r["record_id"]: {"排期": [LATER]} for r in away})
                for r in away:
                    print(f"{named(r)} 收的时候被挪去 {ver_of(r)}，排期放回后续")
                got = read(base, "版本")
            bad = [named(r) for r in sorted(got, key=order) if plan_of(r) == NOW and ver_of(r) != new]
            if bad:
                die(f"收完读回，本版还有不是 {new} 的行：{'、'.join(bad)}（收的时候有人排进来的）")
        STOP["step"] = "⑥"
        ids = [y["id"] for r in got if plan_of(r) == NOW and ver_of(r) == new and not r.get("节点") for y in r.get("链路") or []]
        chains = {r["record_id"]: r for r in read(base, "链路")} if ids else {}
        rest = names != {new} or any(one(chains[i].get("阶段")) in ("线索", "待排") for i in ids if i in chains)
        doing(base, ids, chains)
    except SystemExit as e:
        step = STOP.pop("step")
        STOP.clear()
        die(f"{str(e.code).removeprefix('✗ ')}\n收版本停在第 {step} 步：重跑 version --close {new}，照表里现场接着做")
    STOP["step"] = "⑦"
    tell("核、换版本表页签和总看板的卡（要换的约 1 分半）")
    views = switch(base, old, new)  # 页签 · 总看板的卡换到新版：做不成只说一句，不挡收版本；已是终态回 []
    STOP["step"] = "⑧"
    bugs, said = carry_bugs(test, old, new)  # 没关的 bug 带到新版：做不成只说一句，不挡收版本；带完了回 (0, None)
    STOP.clear()
    moved = [v for v in views if not v.startswith(("没找到", "已有页签"))]
    if not rest and not moved and not bugs:  # 上回已经收完：不再打旧总结，免得像这次收成了
        print((f"{said}\n" if said else "") + f"{new} 已经是本版（上回从 {old} 收过来），没收什么；要收 {new} 写下一版的名")
        return
    for line in views + ([said] if said else []):
        print(line)
    past = [r for r in got if ver_of(r) == old and plan_of(r) == PAST and not r.get("节点")]
    now = [r for r in got if plan_of(r) == NOW and not r.get("节点")]
    kept = sorted((r for r in now if carried(r, old, new)), key=order)
    nodes = [r for r in got if plan_of(r) == NOW and r.get("节点")]
    done = len(past)
    first = (f"{old} 收了：做完 {done} 条 · 带到 {new} {len(kept)} 条" + (f" · 后续转进 {len(now) - len(kept)} 条" if len(now) > len(kept) else "")
             + (f" · 没关的 bug 带过去 {bugs} 条" if bugs else ""))
    if not rest:  # 本版早就是新名、链路也改完了，这回只换了页签和卡、带了 bug：总结上回打过（断过的可能没打出来，带走的编号再给一遍）
        what = "、".join(w for w, y in (("换页签和卡", moved), ("带 bug", bugs)) if y)
        print(f"上回已从 {old} 收到 {new}，这回只接着{what}；收口知会发过的别再发，没发过的头一句：{first}"
              + (f"（带到 {new} 的：{' · '.join(map(named, kept))}）" if kept else ""))
        return
    print(f"{old} 收了：已验收 {sum(state('版本', r) == '已验收' for r in past)} · 不做 {sum(state('版本', r) == '不做' for r in past)} 记往期；"
          f"{len(kept)} 条带到 {new}{'（' + ' · '.join(map(named, kept)) + '）' if kept else ''}；后续转本版 {len(now) - len(kept)} 条；"
          f"节点 {len(nodes)} 行{'已建' if made else '已在'}（{' · '.join(plain(r.get('需求')) for r in nodes)}；日期用 version --node 填）")
    print(f"知会头一句：{first}")


def patch(base, ups, table="版本"):
    """批量改几行 {record_id: {列: 值}}，写完读回核。没东西改不调。"""
    if ups:
        lark("+record-batch-update", "--base-token", base, "--table-id", table, "--json", json.dumps({"update_records": ups}, ensure_ascii=False))
        readback(base, table, ups, exact_dates=True)


def nonempty(value):
    if not value.strip() or "\n" in value or "\r" in value:
        raise argparse.ArgumentTypeError("名字要写一行，不能空着")
    return value.strip()


def parse(argv):
    use, act = {}, None  # 每个动作的 --help 出文件头里它那几行用法
    for line in __doc__.split("\n\n")[1].splitlines():
        act = (re.match(r"  needs-lark\.py (\w+)", line) or [None, act])[1]
        use.setdefault(act, []).append(line)
    raw = dict(formatter_class=argparse.RawDescriptionHelpFormatter)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n", 2)[1], **raw)
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base", help="多维表格的链接，不给就读 config.toml [test] base")
    sub = ap.add_subparsers(dest="act", required=True)
    act = lambda name: sub.add_parser(name, parents=[common], description="\n".join(use[name]), **raw)
    act("init")
    p = act("mine"); p.add_argument("--owner"); p.add_argument("--all", action="store_true")
    p.add_argument("--read-only", action="store_true", help="只查一屏，不创建飞书提醒和目录")
    tbl = dict(choices=[*TABLES, "需求", *ALIAS])
    p = act("list"); p.add_argument("table", **tbl)
    p.add_argument("--owner"); p.add_argument("--status"); p.add_argument("--id"); p.add_argument("--all", action="store_true"); p.add_argument("--ver")
    p = act("add"); p.add_argument("table", **tbl); p.add_argument("file")
    p.add_argument("--note", action="store_true", help="只把沟通存成纪要，直接归档，不通知")
    p = act("set"); p.add_argument("table", **tbl); p.add_argument("id"); p.add_argument("pairs", nargs="+")
    p.add_argument("--by", help="写 状态=已验收 时：产品经理（测过了、对照原需求验过），或在对话里明说这条过了的人（[people] 里的名）")
    p = act("move"); p.add_argument("ids", nargs="+"); p.add_argument("--to", required=True, choices=[*NEED_TABLES, *ALIAS])
    p.add_argument("--ver"); p.add_argument("--note")
    p = act("review")
    p.add_argument("--owner", type=nonempty)
    p.add_argument("--module", type=nonempty)
    p.add_argument("--chain", type=nonempty)
    scope = p.add_mutually_exclusive_group()
    scope.add_argument("--ver", type=nonempty)
    scope.add_argument("--all", action="store_true")
    scope.add_argument("--id", type=nonempty)
    act("trace").add_argument("id")
    p = act("progress"); p.add_argument("id"); p.add_argument("--check"); p.add_argument("--run")
    p = act("deliver"); p.add_argument("id"); p.add_argument("check"); p.add_argument("--expect", required=True); p.add_argument("--run")
    p = act("basis")
    p.add_argument("prs", nargs="*")
    p.add_argument("--module")
    p.add_argument("--ver")
    p = act("version")
    p.add_argument("--node", type=nonempty); p.add_argument("--ver", type=nonempty)
    p.add_argument("--close", nargs="?", const="")
    p.add_argument("--backup-only", action="store_true", help="先留收版副本，供退回需求和记链路做成前使用")
    p.add_argument("pairs", nargs="*")
    p = act("patrol"); p.add_argument("--send", choices=AIS, help="写催办，带本会话的 AI 名（提出人 <AI> by <我>（巡视））"); p.add_argument("ids", nargs="*")
    p = act("ref"); p.add_argument("tables", nargs="*"); p.add_argument("--chain"); p.add_argument("--need"); p.add_argument("--module")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    for k in ("table", "to"):  # 旧表名照认，往下一律用新名
        if hasattr(a, k):
            setattr(a, k, ALIAS.get(getattr(a, k), getattr(a, k)))
    return a


def main(argv=None):
    sys.stdout.reconfigure(line_buffering=True)  # 被 Bash 超时之类从外面杀掉时，已经打出来的几行还在
    a = parse(sys.argv[1:] if argv is None else argv)
    test, owners, people = conf()
    global ZONE
    try:  # 团队时区：工具写的日期、显示、解析带时刻的日期都照它，不看本机时区
        ZONE = ZoneInfo(test.get("tz") or "Asia/Singapore")
    except (ZoneInfoNotFoundError, ValueError, TypeError, OSError):
        die(f"[test] tz 不认：{test.get('tz')}（写 IANA 时区名，如 Asia/Singapore、America/Los_Angeles）")
    try:
        return act(a, test, owners, people)
    except KeyboardInterrupt:  # Ctrl-C、断网卡住被人打断：和工具自己停下一样说停在哪、重跑哪条
        die(f"{STOP['say']}停在第 {STOP['step']} 步：重跑 {STOP['redo']}，照表里现场接着做（中断了）" if STOP else "中断了：正在写表的，去表里看一眼")
    except SystemExit as e:  # 写过表之后停的（断网之类）：也说重跑哪条；什么都没写的拒、自己说了怎么重跑的照原样
        msg = str(e.code or "")
        if STOP and STOP["step"] != "1" and "重跑" not in msg and "什么都没改" not in msg:
            die(f"{msg.removeprefix('✗ ')}\n{STOP['say']}停在第 {STOP['step']} 步：重跑 {STOP['redo']}，照表里现场接着做")
        raise


def act(a, test, owners, people):
    if "needs_base" in test and test["needs_base"] != test.get("base") and not a.base:  # 15.4.2 之前需求表另配一个链接（空着 = 没开）
        die("[test] needs_base 15.4.2 起不用了：需求表和测试记录放同一份多维表格，链接只填 base（照 MIGRATIONS 15.4.2 改 config.toml）")
    link = a.base or test.get("base", "")
    if not link or not a.base and test.get("tool", "").endswith("records-file.py"):  # 文件版测试记录：base 是 JSON 路径，没有需求表
        die(UNSET)
    base = token(link, "base")
    if a.base and test.get("tool", "").endswith("records-lark.py"):
        test = dict(test, base=link)  # 测副本时不能把关联读写送回正式表
    try:
        return run(a, base, link, test, owners, people)
    except SystemExit as e:  # 读表失败、这份表里又没有版本表：没建需求表 = 没开，别让人对着 lark-cli 的错猜
        if str(e.code).startswith("✗ lark-cli base ") and not throttled(e) and not built(base):
            die(NONE)
        raise


def built(base):
    """这份多维表格里建了需求表没有（有版本表就算）；列不出表的当建了，照原来的错说。"""
    try:
        return "版本" in names(lark("+table-list", "--base-token", base))
    except SystemExit:
        return True


PR_REF = re.compile(r"([\w.-]+/[\w.-]+)/pull/(\d+)")  # PR 链接里的「仓 / 号」：github.com/<owner>/<repo>/pull/<号>


def review(base, a, owners):
    """体验前只给交付线索。验收证据和复核人只看有没有填，不据此推断实装、独立性或成败。"""
    owner = person(owners, a.owner).casefold() if a.owner else None
    mods = set(split_mods(a.module or ""))
    if a.module and not mods:
        die("--module 要给模块名")
    if owners and mods:
        check_mods(a.module, owners)
    chain = None
    cols = ["编号", "需求", "模块", "负责人", "状态", "任务", "PR", "验收证据", "复核人"]
    if a.chain:
        chains = read(base, "链路", only=["编号", "链路"])
        _, chain = locate([("链路", r) for r in chains], a.chain)
        cols.append("链路")
    needs = [(t, r) for t in NEED_TABLES
             for r in read(base, t, only=cols + (["版本", "排期", "节点"] if t == "版本" else [])) if not r.get("节点")]
    counts = Counter(label(r) for _, r in needs)
    if a.id:
        needs = [locate(needs, a.id)]
    candidates, gaps = [], set()
    for t, r in sorted(needs, key=lambda pair: order(pair[1])):
        if owner and not owned(t, r, owner):
            continue
        if mods and mods.isdisjoint(split_mods(plain(r.get("模块")))):
            continue
        if chain and not any(x["id"] == chain["record_id"] for x in r.get("链路") or []):
            continue
        if not a.id:
            in_version = one(r.get("版本")) == a.ver if a.ver else one(r.get("排期")) == NOW
            if not a.all and not in_version:
                continue
            status = state(t, r)
            if status == "不做" or (status not in (*CHECKING, "验收未过", "已验收") and blank(r.get("PR"))):
                continue
        key = label(r)
        if counts[key] > 1 or not re.fullmatch(r"NO\.\d+", key):
            gaps.add(key + (" 重号" if counts[key] > 1 else " 编号待核"))
            continue
        candidates.append({"编号": key, "表": t, "需求": cut(plain(r.get("需求")), 120),
                           **{c: plain(r.get(c)) for c in ("模块", "负责人", "版本", "排期", "任务", "PR")},
                           "缺填": [c for c in ("验收证据", "复核人") if blank(r.get(c))]})
    out = {"候选": candidates, "待核": sorted(gaps)}
    if chain:
        out["链路"] = {"编号": label(chain), "链路": plain(chain.get("链路"))}
    print(json.dumps(out, ensure_ascii=False))




def delivery(base, a, owners, people):
    if not re.fullmatch(r"NO\.\d+", a.id):
        die("请给完整需求编号，如 NO.037")
    if a.run and not a.check:
        die("--run 需要 --check 提供任务和场景对应关系")

    def find_one():
        return locate([(t, r) for t in NEED_TABLES for r in records(base, t, [["编号", "==", a.id]], raw=True)
                       if not r.get("节点") and r.get("编号") == a.id], a.id)

    t, old = find_one()
    stage = phase(old)
    print(f"{a.id} {plain(old.get('需求'))} · {t} {one(old.get('版本'))} · {one(old.get('状态'))}")
    if not a.check:
        print(f"截至上次记录 · {stage} · {pm.NEXT.get(stage, '先核实当前负责人和范围')}")
        for col in ("负责人", "任务", "PR", "验收场景", "验收证据", "复核人", "还差什么"):
            if old.get(col):
                print(f"{col} · {plain(old[col])}")
        if latest(old):
            print("进度 · " + latest(old))
        if (line := pm.last(old)) and pm.current(old, line) and not latest(old).startswith(line[:11] + "交付核对"):
            print("上次核对 · " + line.rsplit(" 〔", 1)[0])
        return
    if t != "版本" or plan_of(old) != NOW:
        die("只核对本版开工的需求，其他行用 progress <编号> 查看")
    data = pm.load(a.check, a.run, base)
    step, summary, evidence, patch = pm.plan(old, data, today())
    if a.act == "progress":
        pm.describe(step, summary, evidence)
    if not patch:
        print("已记录，无变化")
        return
    expected = pm.digest([base, t, old, data])
    if a.act == "progress":
        print(f"仅预览 · 将改 {'、'.join(patch)} · 核对码 {expected}")
        return
    if a.expect != expected:
        die("核对码不符，行、目标或材料有变化，请重新预览")
    new = cells(base, t, {k: (v, False) for k, v in patch.items()}, old, fields(base, t), {}, owners)
    guard(t, old, new, [], lambda: me(people))
    rid = old["record_id"]
    if find_one() != (t, old):
        die("行在核对后变化或挪动，停止写入，请重新预览")
    lark("+record-batch-update", "--base-token", base, "--table-id", t, "--json", json.dumps({"update_records": {rid: new}}, ensure_ascii=False))

    def check():
        target, actual = find_one()
        if target != t or actual["record_id"] != rid:
            die("写后行发生变化，请检查目标，不自动覆盖")
        wanted = {**old, **new}
        cols = "版本 排期 负责人 模块 来源 前置 需求 验收场景 任务 PR 状态 进度 验收证据 复核人 还差什么".split()
        return [k for k in cols if plain(actual.get(k)) != plain(wanted.get(k))]

    if bad := again(check):
        die(f"写后读回不符（{'、'.join(bad)}），请核实差异，先查进度，不自动覆盖")
    pm.describe(step, summary, evidence)
    print(f"{named(old)} 已回读核实 · {step}")


def trace(base, key):
    """查一条线索的来历和去向。只展开起点的链路，再按来源补一层，避免多链路调研把全表都带出来。"""
    if not re.fullmatch(r"(?:S|NO\.|DY-)\d+", key):
        die("要给链路、需求或调研编号，如 S05、NO.097、DY-012")
    chains = read(base, "链路", only=["编号", "链路", "阶段", "做成的样子"])
    studies = read(base, "调研")  # 旧表不一定有「来源」「决策」，不能按列名取
    needs = []
    for t in NEED_TABLES:
        cols = ["编号", "需求", "状态", "链路", "来源", "验收证据"] + (["节点", "版本", "排期"] if t == "版本" else [])
        if key.startswith("NO."):
            cols.append("验收场景")
        needs.extend((t, r) for r in read(base, t, only=cols) if not r.get("节点"))
    if key.startswith("S"):
        table, focus = locate([("链路", r) for r in chains], key)
    elif key.startswith("DY-"):
        table, focus = locate([("调研", r) for r in studies], key)
    else:
        table, focus = locate(needs, key)
    chain_ids = {r["record_id"]: label(r) for r in chains}

    def linked(r):
        return [x["id"] for x in r.get("链路") or []]

    scope = {focus["record_id"]} if table == "链路" else set(linked(focus))
    known = scope.intersection(chain_ids)

    def in_scope(r):
        return r is focus or not known.isdisjoint(linked(r))

    sources = {dy for _, r in needs if in_scope(r) for dy in proposal_ids(r)}
    sources.update(label(r) for r in studies if in_scope(r))
    out = {"起点": key, "链路": [], "调研": [], "需求": []}
    included = scope.copy()
    for r in sorted(studies, key=order):
        if label(r) in sources:
            included.update(linked(r))
            out["调研"].append({"编号": label(r), "链路": show("调研", "链路", r.get("链路"), chain_ids),
                                **{c: plain(r.get(c)) for c in ("题目", "来源", "类型", "状态", "决策")},
                                "结论": cut(plain(r.get("结论")), 120)})
    for t, r in sorted(needs, key=lambda x: order(x[1])):
        ids = proposal_ids(r)
        if in_scope(r) or sources.intersection(ids):
            included.update(linked(r))
            out["需求"].append({"编号": label(r), "表": t, "链路": show(t, "链路", r.get("链路"), chain_ids),
                                "来源调研": ids, **{c: plain(r.get(c)) for c in ("需求", "状态", "版本", "排期")},
                                **({"验收场景": plain(r.get("验收场景"))} if r is focus else {}),
                                "验收证据": cut(plain(r.get("验收证据")), 120)})
    for r in sorted(chains, key=order):
        if r["record_id"] in included:
            out["链路"].append({"编号": label(r), "链路": plain(r.get("链路")), "阶段": state("链路", r),
                                "做成的样子": cut(plain(r.get("做成的样子")), 180)})
    missing = (sources - {label(r) for r in studies}) | (included - chain_ids.keys())
    out["待核"] = [f"找不到 {n}" for n in sorted(missing)]
    for col, rows in (("链路", chains), ("调研", studies), ("需求", (r for _, r in needs))):
        totals = Counter(label(r) for r in rows)
        out["待核"].extend(f"{n} 重号" for n in sorted({r["编号"] for r in out[col] if totals[r["编号"]] > 1}))
    print(json.dumps(out, ensure_ascii=False))


def module_basis(base, module, ver):
    """只按目标版本和模块取业务字段。没有 PR 也能查，没定本版时不能把历版混起来。"""
    mods = set(split_mods(module))
    if not mods:
        die("--module 请给模块名")
    rows = read(base, "版本")
    if not ver:
        now = thisver(rows)
        if len(now) != 1:
            die("版本表里没有唯一的本版，请用 --ver 指定目标版本")
        ver = now[0]
    def business(r, cols):
        return {"编号": label(r), "更新时间": utc(r["更新时间"]).isoformat() if r.get("更新时间") else "",
                **{k: plain(r.get(k)) for k in cols}}

    chains = {r["record_id"]: r for r in read(base, "链路")}
    needs = {}
    for r in sorted(rows, key=order):
        if r.get("节点") or one(r.get("版本")) != ver or state("版本", r) == "不做":
            continue
        if not mods.intersection(split_mods(plain(r.get("模块")))):
            continue
        n = label(r)
        if n in needs:
            die(f"{ver} 的需求 {n} 重号，请核对版本表")
        linked = []
        for ref in r.get("链路") or []:
            chain = chains.get(ref.get("id"))
            if not chain:
                die(f"需求 {n} 的关联链路读不到，请核对链路表")
            linked.append(business(chain, ("链路", "模块", "做成的样子")))
        needs[n] = {**business(r, ("需求", "模块", "验收场景", "还差什么")), "状态": state("版本", r), "版本": ver, "链路": linked}
    print(json.dumps({"版本": ver, "需求": list(needs.values())}, ensure_ascii=False))


def basis(base, prs):
    """basis：这几个 PR 在需求表里连着的需求和它们挂的链路，出 JSON 数组（qa-inc 写卡前读，当测试依据）。只读。
    版本 · 需求池两张表都找（往期的也算：修旧需求的 PR 照样连着它）；「PR」列一行一条链接。给链接的认那个仓的那个号，只给 #号 的认任何仓的那个号。"""
    want = []
    for p in prs:
        m = PR_REF.search(p)
        n = None if m else re.fullmatch(r"#?(\d+)", p.strip())
        if not (m or n):
            die(f"认不出这个 PR：{p}（写 PR 链接，或 #号）")
        want.append((m.group(1).lower(), m.group(2)) if m else (None, n.group(1)))
    chains = {r["record_id"]: r for r in read(base, "链路")}
    out, seen = [], set()
    for t in NEED_TABLES:  # 版本在前：同一个编号两张表各一行（挪了一半、撞号）只出版本表那条
        for r in sorted(read(base, t), key=order):
            have = {(repo.lower(), num) for repo, num in PR_REF.findall(plain(r.get("PR")))}
            hit = [f"{repo}/pull/{num}" if repo else f"#{num}" for repo, num in want if any(num == got_num and repo in (None, got) for got, got_num in have)]
            if not hit or label(r) in seen:
                continue
            seen.add(label(r))
            chain = next((chains[y["id"]] for y in r.get("链路") or [] if isinstance(y, dict) and y.get("id") in chains), {})
            out.append({"编号": label(r), "需求": plain(r.get("需求")), "表": t, "状态": state(t, r), "模块": plain(r.get("模块")),
                        "验收场景": plain(r.get("验收场景")), "还差什么": plain(r.get("还差什么")),
                        "链路": label(chain) if chain else "", "链路名": plain(chain.get("链路")), "做成的样子": plain(chain.get("做成的样子")), "PR": hit})
    print(json.dumps(out, ensure_ascii=False))


def run(a, base, link, test, owners, people):
    if a.act == "init":
        return init(base, owners)
    if a.act == "review":
        return review(base, a, owners)
    if a.act == "trace":
        return trace(base, a.id)
    if a.act in ("progress", "deliver"):
        return delivery(base, a, owners, people)
    if a.act == "basis":
        if bool(a.prs) == bool(a.module) or a.ver and not a.module:
            die("basis 请给 PR 列表，或 --module 模块 [--ver 版本名]")
        if a.module:
            return module_basis(base, a.module, a.ver)
        return basis(base, a.prs)
    if a.act == "list":
        return listing(base, a, owners)
    if a.act == "mine":
        return mine(base, a, test, owners, people)
    if a.act == "version":
        return version(base, a, owners, test, people)
    if a.act == "add":
        return add(base, a, link, owners, people)
    if a.act == "set":
        return update(base, a, owners, people)
    if a.act == "ref":
        return reference(base, a, test)
    if a.act == "patrol":
        return patrol(base, a, test, owners, people)
    return move(base, a, people)


if __name__ == "__main__":
    main()
