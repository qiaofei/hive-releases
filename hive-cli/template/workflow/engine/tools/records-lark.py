#!/usr/bin/env python3
"""测试记录 · 飞书多维表格实现：子进程调 lark-cli base …，用登录 lark-cli 的那个人的身份（--as user）。接口见同目录 README.md。

  records-lark.py init                                    [test] base 空着：建多维表格（[test] folder 填了建在那个目录，空着建在你自己云空间的根目录）、
                                                          两张表、字段、按用途的页签（VIEWS），打印链接；已填：表名还是旧名（发现 · 动线，再早 findings · paths）的改成
                                                          Bug与优化 · 测试用例（表 id 不变，同一张表新旧名有两个都在就报错、什么都不动；Bug与优化表的列「版本」同样改名成「测试版本」），核两张表的字段、枚举和模块选项、页签，缺的补，不删不改已有的
                                                          （模块选项和 [owners] 一个都对不上的是两套词：不补选项，退出码非 0；旧的按模块页签不删，打一句）；
                                                          13.2.0 之前建的（首列是编号）：照现在的列新建一张、整表搬过去、config.toml [test] base 改成新链接，旧表不删
  records-lark.py init --coverage                        获准后在已有 Base 启用测试覆盖与用例双向关联
  records-lark.py plan --module <模块>                    只读盘点，参数见 --help
  records-lark.py add    <表> <json 文件 | ->              加几行，打印每行编号（两张表的编号都是表里的自动编号列：1 2 3…，在最后一列）
  records-lark.py list   <表> [--id 编号] [--module m] [--owner 名] [--status a,b] [--version 所属版本]
  records-lark.py set    <表> <编号>[,<编号>…] <列>=<值>…    逗号隔开几个编号：几行写一样的值，一次批量写（收版本带 bug 用）
  records-lark.py attach Bug与优化 <编号> <图片>…          传进那一行的「截图」附件列
  records-lark.py init --review [--base <链接>]            待审池：另一个多维表格里的 review 表 + 画册视图（封面 = 截图）；[test] base 配了的
                                                          再在它上面建《📊 AI 抓虫战报》仪表盘。没给 --base 就新建一个，末行打印「待审池 <链接>」

  records-lark.py sheet-add <表格链接> <json 文件 | ->      往一个飞书表格（sheets，不是多维表格）的一页末尾加行：链接要带 ?sheet=<子表 id>（在那一页上复制浏览器地址）。
                                                          照表头的字认列；key 那一列的字已经有的不再加；图片放进那一格（单元格图片）。每行打印「<行号> · <key 的字>」
  records-lark.py sheet-check <表格链接> <列名>…           核读得到、这几列认得出、登录的权限够不够（sheets:spreadsheet:read · write_only · drive:file:upload）
  records-lark.py doc-read <链接或路径>                    把一份手测经验读成一条一条的字（qa-inc 写卡前读），只读：表格读链接里 ?sheet= 那一页（编号是行号），
                                                          飞书文档 · 知识库页读全文（有字的每一行一条）；知识库里挂的是表格的，照表格读（链接要带 ?sheet=）；不是链接的照本机文件读

表 = Bug与优化 | 测试用例 | 测试覆盖 | review（多维表格里的表就叫这几个名，脚本按名字找；命令行写旧名 发现 · 动线 · findings · paths 照认；init 还没把表改名的，
add · list · set · attach 按新名找不到表时看一眼表名，照旧名找；review 在待审池那个表里，名字和列都没跟着改，动作都带 --base）。要先装 lark-cli 并 `lark-cli auth login`。
所属版本：同一份多维表格里建了需求表（有版本表）时，add 没给的填本版名（版本表里排期是本版的行的「版本」），读不到就留空、报一句；
add · set 给了的核是版本表「版本」列已有的选项（写错就多出一个假版本）；要写的名测试表「所属版本」还没有的先补选项（add 走的批量写飞书拒没有的值，set 走的 +record-upsert 飞书会自己建，12-09 真飞书核过：都先补）。
没建需求表不核不填（15.4.2 起需求表和测试记录同一个链接 [test] base，先 +table-list 看有没有版本表）。待审池没有所属版本列，add review 不读需求表。
15.3.0 的改表名（+table-update；15.4.31 发现 · 动线 → Bug与优化 · 测试用例同一条路）· 所属版本 · 新页签（+view-set-group）只在假 lark-cli 上跑过，命令形状照 lark-base skill 的文档写。
15.3.1 的列改名（Bug与优化表「版本」→「测试版本」：+field-update 只给 type text 和新名）和「待处理」按归属 · 模块两层分组（+view-set-group）
2026-12-09 在副本多维表格的临时表上真跑过：改名后三行的值都在，分组读回是两列；跑完删了临时表。
15.4.1 的 set 几个编号（+record-batch-update，所属版本先补选项）2026-12-10 在副本上真跑过：收版本 ⑧ 一次改了 67 行的所属版本。
15.4.2 的所属版本读同一份表（先 +table-list）2026-12-10 真跑过：副本上 add 一行填了本版名 0.1.0；只有两张测试表的新表 add 不填、不多报。
sheet-add 走 lark-cli sheets（+workbook-info · +csv-get · +cells-set-image · +table-put），要 sheets:spreadsheet:read · sheets:spreadsheet:write_only · drive:file:upload（放图先传进云空间）：
**仍只照 --help 和真表的只读结果写**（2026-12-09：+workbook-info、+csv-get 对真表读过；写的两个命令没授权，dry-run 也被权限挡住，没跑过）。
doc-read 走 sheets +workbook-info · +csv-get（表格）、docs +fetch --doc-format markdown（文档）、wiki +node-get（知识库页先认是表格还是文档），
表格要 sheets:spreadsheet:read，知识库页要 wiki:node:retrieve（lark-cli 自带的 +node-get 说明），文档照 docs +fetch 要的（缺什么 lark-cli 会说）；
表格那一路 2026-12-10 对一张真的手测记录表读过，文档和知识库那两路只照 --help 写。

**对真飞书跑过**（lark-cli 1.0.100，user 身份）。9.0.0 列（2026-11-24，自己空间根目录和一个临时共享文件夹各建过一张临时表）：init 新建
（+base-create 带和不带 --folder-token · +table-create · +view-create · +view-set-filter）· 再跑 init（+table-list · +field-list · +field-get · +view-list；
[owners] 加模块后 +field-update 补选项、补视图）· add 两张表（+record-batch-create · +record-list 读回自动编号 · 截图走
+record-upload-attachment）· list 带 --module / --owner / --status（+record-list --filter-json、翻页没跑到）· set（+record-upsert，
单选 · 多选 · 文本 · 写空清掉）· attach · 各种该报错的。真跑撞到并改了的：新建视图后马上按名字设筛选报过一次 not_found（改成有
id 用 id、失败隔 2 秒重试两次）；多选写进没有的选项会被拒（init 补选项）。
9.0.1 那套列（2026-11-24，临时共享文件夹里新建一张）：init 新建（带 --folder-token）· 再跑 init（什么都不补）· 两张表各 add 三行（含跨模块）·
list 三种筛选 · set 处理去向 / 处理状态 / 备注 / 复测 / 覆盖深度 / 结果、写空清掉 · attach · list 回读核对 · 该报错的（不认的列 · 枚举不对 ·
模块不在 [owners] · 原话超 200 字 · paths 撞号）全过，没改代码；建出的字段类型和选项照 COLS / ENUMS 核过。
13.2.0 的列（首列原话 / 可复测用例 · 编号自动放最后 · 去掉覆盖深度 · 单选照 HUE 上色）和 13.3.0 的重建（2026-11-30，自己空间根目录建临时表、
跑完删了）：旧版脚本建旧表、加行带两张截图、删一行造缺号 → 新版 init 重建：列序 · 颜色 · 编号照旧（1、3）· 截图 · 已排 / 任务 / 处理去向 ·
config.toml 改链接都对；再跑 init 只核不重建；新表 add / set / list 照常。真跑撞到的：+field-list 不按列序给、也不标首列，
所以旧表认的是测试用例表编号的类型（text）。
**仍只 dry-run / 照 --help 写的**：init --review 整段（+view-create gallery · +view-set-card · +dashboard-list · +dashboard-create ·
+dashboard-block-create，14.3.0 加的，画册和仪表盘没建成只提醒、不挡）· +field-create（补缺的列）· +url-resolve（base 链接不是 /base/<token> 形状时才用，如知识库链接）·
翻页（每页 2000 行，一张表超过 2000 行才碰到；has_more · next_offset 的位置照文档猜的）。
lark-cli 只认 cwd 下的相对路径（--output · --file），所以读记录在临时目录里跑、传图在图片所在目录里跑。
"""
import csv, io, json, os, re, shutil, subprocess, sys, tempfile, time
from urllib.parse import parse_qs, urlparse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import coverage_lark
from records_common import (ALIAS, CASE, CASE_EXTRA, COVER, COLS, COL_ALIAS, ENUMS, MAIN, STATUS_COL, VER, check_scope, cli, conf_path, die, doc_lines, keep, letter, local_doc, markdown, modules,
                            numbers, parse_sets, print_doc, read_rows, renamed, sheet_columns, sheet_items, sheet_place, sheet_rows, split_mods)
from lark_common import LEVEL, add_fields, add_options, field_get, find, items, lark, names, paint, records, throttled, token, tone, two_words
from needs_schema import TURN_COL, turn_field

BATCH = 200  # +record-batch-create 一次最多几行
HUE = {  # 单选的颜色（建表带上、init 照改已有的）：好的绿、坏的红，分级越高越深；没写的列和选项飞书自己配
    "严重度": LEVEL, "复测优先级": LEVEL, "风险等级": LEVEL,
    "结果": {k: (v, "Lighter") for k, v in {"通过": "Green", "部分通过": "Yellow", "有问题": "Red", "阻塞": "Carmine", "未执行": "Gray"}.items()},
    "处理状态": {k: (v, "Lighter") for k, v in {"新": "Blue", "已排": "Purple", "待验收": "Orange", "已修": "Green", "重开": "Red", "不修": "Gray"}.items()},
    "状态": {k: (v, "Lighter") for k, v in {"🟡待审": "Yellow", "✅通过入表": "Green", "❌误报丢弃": "Gray", "🚀已入主表": "Blue"}.items()},
}
BOARD = "📊 AI 抓虫战报"
OPEN = {"logic": "or", "conditions": [["处理状态", "empty"], ["处理状态", "intersects", ["新", "已排", "重开"]]]}
VIEWS = {  # 页签：名 → (筛选, 分组的列)；init 缺哪个建哪个，已有的（同名）不动
    "Bug与优化": {"待处理": (OPEN, ["归属", "模块"]), "待复测": ({"logic": "and", "conditions": [["处理状态", "intersects", ["待验收"]]]}, ["模块"]),
             "按版本": (None, [VER, "处理状态"]), "全部": (None, [])},
    "测试用例": {"按模块": (None, ["模块"]),
                 "没过的": ({"logic": "and", "conditions": [["结果", "intersects", ["有问题", "部分通过", "阻塞", "未执行"]]]}, ["模块"]),
                 "按版本": (None, [VER, "结果"])},
}


COVERAGE_VIEWS = {
    COVER: {"高风险零用例": ({"logic": "and", "conditions": [["风险等级", "intersects", ["高"]], ["关联用例", "empty"]]}, ["模块"]),
            "规则待确认": ({"logic": "or", "conditions": [["规则状态", "empty"], ["规则状态", "intersects", ["待确认"]]]}, ["模块"]),
            "按设计状态": (None, ["模块", "设计状态"])},
    CASE: {"待复审": ({"logic": "or", "conditions": [["维护状态", "empty"], ["维护状态", "intersects", ["待复审", "待补条件"]]]}, ["模块"]),
           "历史高发问题": ({"logic": "and", "conditions": [["历史高发", "intersects", ["是"]]]}, ["模块"]),
           "按执行策略": (None, ["模块", "执行策略"])},
}


def fields(table, mods, cols=None):
    """建表用的字段：枚举单选（照 HUE 上色）· 模块多选（选项照 [owners]）· 截图附件 · 编号自动编号 · 别的文本。第一项是首列（索引列）。"""
    out = []
    for c in cols or COLS[table]:
        if c == "编号":
            out.append({"type": "auto_number", "name": c, "style": {"rules": [{"type": "incremental_number", "length": 1}]}})
        elif c == "模块":
            out.append({"type": "select", "name": c, "multiple": True, "options": [{"name": m} for m in mods]})
        elif c == VER:  # 选项不预建：写进需求表的版本名时 tag() 先补
            out.append({"type": "select", "name": c, "multiple": False})
        elif c in ENUMS[table]:
            hue = HUE.get(c, {})
            out.append({"type": "select", "name": c, "multiple": False, "options": [{"name": v, **tone(hue.get(v))} for v in ENUMS[table][c]]})
        elif c == "截图":
            out.append({"type": "attachment", "name": c})
        else:
            out.append({"type": "text", "name": c})
    return out


def retry(*args):
    """新建的视图按名字可能一时找不到（真跑撞过一次 not_found）：失败隔 2 秒重试两次。"""
    for i in range(3):
        try:
            return lark(*args)
        except SystemExit as e:
            if i == 2 or throttled(e):
                raise
            time.sleep(2)


def add_views(base, table, have=(), *, coverage=False):
    """缺哪个页签建哪个（VIEWS），设筛选和分组；已有的同名页签不动。"""
    views = COVERAGE_VIEWS if coverage else VIEWS
    for name, (flt, group) in views[table].items():
        if name in have:
            continue
        # 覆盖页签全部配置成功才改成正式名称，中断后可接续，已有正式页签不改。
        pending = f"Hive 初始化中 · {name}" if coverage else name
        vid = pending
        if pending not in have:
            got = lark("+view-create", "--base-token", base, "--table-id", table,
                       "--json", json.dumps({"name": pending, "type": "grid"}, ensure_ascii=False))
            key = find(got, "id")
            if isinstance(key, str) and key.startswith("vew"):
                vid = key
        at = ["--base-token", base, "--table-id", table, "--view-id", vid, "--json"]
        if flt:
            retry("+view-set-filter", *at, json.dumps(flt, ensure_ascii=False))
        if group:
            retry("+view-set-group", *at, json.dumps({"group_config": [{"field": c, "desc": False} for c in group]}, ensure_ascii=False))
        if coverage:
            lark("+view-rename", *at[:-1], "--name", name)
        print(f"+ {table} 页签：{name}")


def turn_col(base, table, have=()):
    """Bug与优化 的公式列「轮到谁」：处理状态一改自己变，谁也不写，所以不进 COLS。have：表里现有的列。"""
    if table != "Bug与优化":
        return
    if TURN_COL not in have:
        add_fields(base, table, [turn_field(table)])
        print(f"+ {table} 加了公式列「{TURN_COL}」（处理状态一改自己变，不用填，可在飞书拖到「处理状态」旁边）")
    elif have[TURN_COL].get("type") != "formula":
        print(f"要人改 · {table}「{TURN_COL}」不是公式列：把它改个名，再跑 init 会另加一列")


def create(folder, mods):
    """新建多维表格：两张表、字段、页签。先打链接（后面挂了也找得到这张表），返回 (base_token, 返回里的链接或 None)。"""
    name = f"{Path.cwd().name} 测试记录"
    where = ["--folder-token", token(folder, "folder")] if folder else []
    got = lark("+base-create", "--name", name, *where,
               "--table-name", "Bug与优化", "--fields", json.dumps(fields("Bug与优化", mods), ensure_ascii=False))
    base = find(got, "base_token") or find(got, "app_token") or die(f"建了多维表格但返回里没有 base_token：{json.dumps(got, ensure_ascii=False)[:300]}")
    print(f"建好了「{name}」，在{'[test] folder 那个目录' if folder else '你自己云空间的根目录（[test] folder 空着）'}：")
    print(find(got, "url") or f"base_token {base}（在飞书里打开「{name}」复制链接）", flush=True)
    lark("+table-create", "--base-token", base, "--name", "测试用例", "--fields", json.dumps(fields("测试用例", mods), ensure_ascii=False))
    for t in MAIN:
        turn_col(base, t)
        add_views(base, t)
    return base, find(got, "url")


def init(link, folder, mods, cfg=None):
    if not mods:
        die("先配 config.toml [owners]：模块多选的选项照它建")
    if not link:
        create(folder, mods)
        print("把链接填进 workflow/config.toml [test] base（后面哪步挂了，填进去再跑一次 init 补齐）")
        return
    base = token(link, "base")
    tables = names(lark("+table-list", "--base-token", base))
    seen = {t: [n for n in (*[o for o, n_ in ALIAS.items() if n_ == t], t) if n in tables] for t in MAIN}  # 新名 → 表里在的新旧名（只管测试记录那两张：待审池 review 放在同一份表里也不碰）
    both = [" 和 ".join(v) for v in seen.values() if len(v) > 1]
    if both:
        die(f"表里 {'、'.join(both)} 都在（同一张表的新旧名）：留哪张人定，把多的改名或删掉再跑 init；什么都没动")
    at = {t: v[0] for t, v in seen.items() if v}  # 新名 → 表里现在叫什么
    have = {t: {x["name"]: x for x in items(lark("+field-list", "--base-token", base, "--table-id", at[t]))} for t in at}
    cols = [(t, old, new) for t in have for old, new in COL_ALIAS[t].items() if old in have[t]]  # 15.3.1 之前的列名
    both = [f"{t}「{old}」和「{new}」" for t, old, new in cols if new in have[t]]
    if both:
        die(f"{'、'.join(both)}两列都在：留哪列人定，把另一列改名或删掉再跑 init；什么都没动")
    notext = [f"{t}「{old}」（{have[t][old].get('type')}）" for t, old, _ in cols if have[t][old].get("type") != "text"]
    if notext:
        die(f"{'、'.join(notext)}不是文本列：在飞书界面改好列名再跑 init；什么都没动")
    if have.get("测试用例", {}).get("编号", {}).get("type") == "text":  # 13.2.0 之前建的：首列是编号、测试用例表编号手填（+field-list 不给列序，只好认类型）
        return rebuild(base, link, folder, mods, at, cfg)
    for t, was in at.items():
        if was != t:  # 改名不换表 id：链接、页签、行都留着
            lark("+table-update", "--base-token", base, "--table-id", was, "--name", t)
            print(f"表 {was} 改名成 {t}（表 id 不变，链接照用）")
    for t, old, new in cols:  # 文本列只改名：列 id 不变，值留着（真飞书核过）
        f = have[t].pop(old)
        lark("+field-update", "--base-token", base, "--table-id", t, "--field-id", f.get("id") or old,
             "--json", json.dumps({"type": "text", "name": new, **({"description": f["description"]} if f.get("description") else {})}, ensure_ascii=False), "--yes")
        have[t][new] = f
        print(f"{t} 的列「{old}」改名成「{new}」（值不动）")
    odd = []
    for t in MAIN:
        if t not in at:
            lark("+table-create", "--base-token", base, "--name", t, "--fields", json.dumps(fields(t, mods), ensure_ascii=False))
            turn_col(base, t)
            add_views(base, t)
            print(f"+ 表 {t}")
            continue
        miss = [f for f in fields(t, mods) if f["name"] not in have[t]]
        if miss:
            lark("+field-create", "--base-token", base, "--table-id", t, "--json", json.dumps(miss, ensure_ascii=False))
            print(f"+ {t} 补了列：{'、'.join(f['name'] for f in miss)}")
        turn_col(base, t, have[t])
        col = field_get(base, t, "模块")
        if two_words(t, "模块", col, mods):  # 补了就一列两套词
            odd.append(t)
        else:
            add_options(base, t, mods, col=col)
        for c, vals in ENUMS[t].items():  # 枚举加了值（如处理去向「转需求」、拦截点「定需求」）：已建的表补上选项，人在界面的下拉里才选得到
            if c not in COLS[t]:  # 扩展列只在显式 init --coverage 时核
                continue
            f = have[t].get(c) or {}
            if f.get("type") == "select" and set(vals) - {o.get("name") for o in f.get("options") or []}:
                add_options(base, t, list(vals), column=c, colors=HUE.get(c))
            if f.get("type") == "select" and c in HUE:  # 颜色照 HUE 改（15.4.30 起分级越高越深），只改颜色
                paint(base, t, c, HUE[c], seen=f)
        views = names(lark("+view-list", "--base-token", base, "--table-id", t))
        add_views(base, t, views)
        old = [v for v in views if v in mods and v not in VIEWS[t]]  # 15.3.0 之前每个模块一个页签
        if old:
            print(f"{t} 还有旧的按模块页签 {'、'.join(old)}：现在用「{'」「'.join(VIEWS[t])}」，旧的可以在表里删")
    if odd:
        die(f"没核过：{'、'.join(odd)} 的模块和 [owners] 是两套词，没补选项（照上面那行改好再跑 init）；别的照核了")
    print(f"核过了：{link}")


def soft(what, *args):
    """建不成只提醒的那几步（画册 · 仪表盘）：失败返回 None。"""
    try:
        return lark(*args)
    except SystemExit as e:
        print(f"（{what}没建成，手工在飞书里补：{e.code}）")


def init_review(link, folder, mods, shared):
    """待审池：review 表 + 画册视图；shared（[test] base）给了的在它上面建战报仪表盘。末行打印「待审池 <链接>」给 qa-inc.py 读。"""
    if not mods:
        die("先配 config.toml [owners]：模块多选的选项照它建")
    js = lambda v: json.dumps(v, ensure_ascii=False)
    if link:
        base = token(link, "base")
        if "review" not in names(lark("+table-list", "--base-token", base)):
            lark("+table-create", "--base-token", base, "--name", "review", "--fields", js(fields("review", mods)))
        else:
            have = names(lark("+field-list", "--base-token", base, "--table-id", "review"))
            if miss := [f for f in fields("review", mods) if f["name"] not in have]:
                lark("+field-create", "--base-token", base, "--table-id", "review", "--json", js(miss))
            add_options(base, "review", mods)
    else:
        got = lark("+base-create", "--name", f"{Path.cwd().name} 待审池", *(["--folder-token", token(folder, "folder")] if folder else []),
                   "--table-name", "review", "--fields", js(fields("review", mods)))
        base = find(got, "base_token") or find(got, "app_token") or die(f"建了待审池但返回里没有 base_token：{js(got)[:300]}")
        link = find(got, "url") or f"https://feishu.cn/base/{base}"
    if "画册" not in names(soft("画册视图", "+view-list", "--base-token", base, "--table-id", "review") or {}):
        if soft("画册视图", "+view-create", "--base-token", base, "--table-id", "review", "--json", js({"name": "画册", "type": "gallery"})) is not None:
            soft("画册封面", "+view-set-card", "--base-token", base, "--table-id", "review", "--view-id", "画册", "--json", js({"cover_field": "截图"}))
    if shared:
        sb = token(shared, "base")
        if BOARD not in names(soft("战报仪表盘", "+dashboard-list", "--base-token", sb) or {"x": [{"name": BOARD}]}):
            did = find(soft("战报仪表盘", "+dashboard-create", "--base-token", sb, "--name", BOARD) or {}, "dashboard_id")
            did and soft("战报图", "+dashboard-block-create", "--base-token", sb, "--dashboard-id", did, "--name", "各归属人的真 Bug 数（qa-inc 抓的）",
                         "--type", "column", "--data-config", js({"table_name": "Bug与优化", "count_all": True, "group_by": [{"field_name": "归属", "mode": "integrated"}],
                                                                  "filter": {"conjunction": "and", "conditions": [{"field_name": "提出人", "operator": "contains", "value": "qa-inc"}]}}))
    print(f"待审池 {link}")


def rebuild(old, link, folder, mods, tables, cfg):
    """13.2.0 之前建的表（首列是编号）：飞书换不了首列，照现在的列新建一张，整表搬过去。Bug与优化表编号照旧（缺的号先占一行再删，
    自动编号不回收）、截图跟着搬；测试用例表重新编号；去掉的列（覆盖深度）不搬。tables：新名 → 旧表里叫什么（旧表不改名）。
    cfg 给了就把 [test] base 改成新链接。旧表不删。"""
    print(f"旧表首列还是编号（13.2.0 之前建的）：照现在的列新建一张，整表搬过去；旧表 {link} 不动")
    new, url = create(folder, mods)
    url = url or re.sub(r"/base/[A-Za-z0-9]+.*", f"/base/{new}", link)
    said = []
    for t, was in tables.items():
        rows = records(old, was)
        extra = list(dict.fromkeys(m for r in rows for m in split_mods(r.get("模块", "")) if m not in mods))
        if extra:  # [owners] 里拿掉的模块：旧行还带着，补成选项（不建视图），不然写不进
            add_options(new, t, mods + extra)
        if t == "Bug与优化":
            by = {int(r["编号"]): r for r in rows if r.get("编号", "").isdigit()}
            rows = [by.get(n) for n in range(1, max(by, default=0) + 1)] + [r for r in rows if not r.get("编号", "").isdigit()]
        ids = []
        rows = [r and renamed(t, r) for r in rows]  # 旧表的列可能还叫旧名（Bug与优化表「版本」）
        for i in range(0, len(rows), BATCH):
            batch = [cells(t, {k: r[k] for k in COLS[t] if k != "编号" and r.get(k)}) if r else {COLS[t][0]: "（占号，马上删）"}
                     for r in rows[i:i + BATCH]]
            got = lark("+record-batch-create", "--base-token", new, "--table-id", t, "--json", json.dumps({"create_records": batch}, ensure_ascii=False))
            ids += find(got, "record_id_list") or []
        if len(ids) != len(rows):
            die(f"{t} 搬了 {len(rows)} 行、返回 {len(ids)} 个 record_id：新表 {url} 删掉再跑 init")
        gaps = [rid for r, rid in zip(rows, ids) if r is None]
        if gaps:
            lark("+record-delete", "--base-token", new, "--table-id", t, "--json", json.dumps({"record_id_list": gaps}), "--yes")
        shots = sum(copy_shots(old, was, r["record_id"], new, rid) for r, rid in zip(rows, ids) if r and r.get("截图"))
        now = {x["record_id"]: x.get("编号", "") for x in records(new, t, only=["编号"])}
        moved = [f"{r['编号']}→{now.get(rid, '?')}" for r, rid in zip(rows, ids) if r and t == "Bug与优化" and now.get(rid) != r.get("编号")]
        said.append(f"{t} {len(ids) - len(gaps)} 行" + (f"、截图 {shots} 张" if shots else "")
                    + (f"（编号变了：{' '.join(moved)}，PRD 和测试用例表证据索引里引的照这个改）" if moved else "（编号照旧）" if t == "Bug与优化" else "（重新编号）"))
    print("搬完：" + " · ".join(said))
    if cfg and set_base(cfg, url):
        print(f"{cfg} 的 [test] base 改成新链接了，跟升级一起提交；搬完之后旧表里新加的行不会过来")
    else:
        print(f"把新链接填进 workflow/config.toml [test] base：{url}")


def copy_shots(old, table, old_rid, new, new_rid):
    """旧表（Bug与优化表在旧表里叫 table）一行的截图下到临时目录、传进新表那一行；返回几张。lark-cli 只认 cwd 下的相对路径。"""
    with tempfile.TemporaryDirectory(prefix="shots-") as tmp:
        lark("+record-download-attachment", "--base-token", old, "--table-id", table, "--record-id", old_rid, "--output", ".", cwd=tmp)
        files = sorted(Path(tmp).iterdir())
        upload(new, new_rid, files)
        return len(files)


def set_base(cfg, url):
    """把 config.toml [test] 节里的 base = "…" 那行改成 url；改了返回 True。"""
    lines, sec = cfg.read_text(encoding="utf-8").splitlines(keepends=True), ""
    for i, l in enumerate(lines):
        m = re.match(r"\s*\[([^\]]+)\]", l)
        sec = m.group(1).strip() if m else sec
        if sec == "test" and re.match(r"\s*base\s*=", l):
            lines[i], n = re.subn(r'=\s*"[^"]*"', f'= "{url}"', l, count=1)
            if n:
                cfg.write_text("".join(lines), encoding="utf-8")
            return bool(n)
    return False


def cells(table, row):
    """一行 → 写进表的格子：单选 / 多选写成数组，空的写 null（清掉）。截图不在这里写（走 attach）。"""
    out = {}
    for k, v in row.items():
        if k == "截图":
            continue
        if k == "模块":
            out[k] = split_mods(v) or None
        elif k in ENUMS[table] or k == VER:
            out[k] = [v] if v else None
        else:
            out[k] = v or None
    return out


def versions(base):
    """需求表版本表（和测试记录同一份）：(排期是本版的行用的版本名去重, 「版本」列的选项)。读不成照 lark() 退出（SystemExit）。"""
    opts = [o.get("name") for o in field_get(base, "版本", "版本").get("options") or []]
    now = [r.get("版本") for r in records(base, "版本", only=["版本", "排期"]) if r.get("排期") == "本版" and r.get("版本")]
    return list(dict.fromkeys(now)), opts


def tag(rows, base, table, *, existing_only=False):
    """所属版本：给了的核是需求表版本表「版本」列已有的选项，没给的填本版名，要写的名测试表「所属版本」还没有的先补选项
    （add 的 +record-batch-create 写没有的选项飞书拒、set 的 +record-upsert 会自己建，12-09 真飞书核过；收版本后的新本版名就是这样）。这份表里没建需求表（没有版本表）不核不填不补；
    读不到需求表：给了的拒（一行都没写），没给的留空、报一句。"""
    given = list(dict.fromkeys(r[VER] for r in rows if r.get(VER)))
    if existing_only:
        # 维护用例不含建表授权。省略的保持空白，显式给的只能是当前表已有选项。
        if not given:
            return
        choices = {o["name"] for o in field_get(base, table, VER).get("options") or []}
        if set(given) - choices:
            die("维护用例只可填所属版本的已有选项，不改字段，可先省略所属版本")
    try:
        if "版本" not in names(lark("+table-list", "--base-token", base)):
            return
    except SystemExit as e:
        if throttled(e):
            raise
        # 列不出表：照读版本表，读不到照下面说
    try:
        now, opts = versions(base)
    except SystemExit as e:
        if throttled(e):
            raise
        if given:
            die(f"核不了所属版本（读需求表：{str(e.code).removeprefix('✗ ')}）：去掉所属版本让它留空再写；什么都没写")
        print(f"所属版本留空：没读到需求表的本版名（{str(e.code).removeprefix('✗ ')}）")
        return
    bad = [v for v in given if v not in opts]
    if bad:
        die(f"所属版本 {'、'.join(bad)} 不是需求表版本表「版本」列的选项（有：{'、'.join(opts) or '没有'}）：写错会在测试表多出一个假版本；什么都没写")
    if existing_only:
        return
    blank = [r for r in rows if not r.get(VER)]
    if blank and len(now) == 1:
        for r in blank:
            r[VER] = now[0]
    elif blank:
        print(f"所属版本留空：需求表里排期是本版的版本名{'有 ' + '、'.join(now) + ' 几个' if now else '一个都没有'}，定不了")
    vals = list(dict.fromkeys(r[VER] for r in rows if r.get(VER)))
    if vals:
        add_options(base, table, vals, column=VER)


def record_ids(base, table, ids):
    """几个编号 → record_id（读一遍表）；有一个没有或重了就拒，一行都不写。"""
    got = {}
    for r in records(base, table, only=["编号"]):
        got.setdefault(r.get("编号"), []).append(r["record_id"])
    for id_ in ids:
        if not got.get(id_):
            die(f"{table} 里没有 {id_}")
        if len(got[id_]) > 1:
            die(f"{table} 里编号 {id_} 有 {len(got[id_])} 行（有人在表里改重了），先在表里改成不重的再来")
    return [got[id_][0] for id_ in ids]


def upload(base, rid, files, tid="Bug与优化"):
    for f in files:
        p = Path(f).resolve()
        lark("+record-upload-attachment", "--base-token", base, "--table-id", tid, "--record-id", rid,
             "--field-id", "截图", "--file", f"./{p.name}", cwd=p.parent)


def was_named(base, t):
    """init 还没跑、表还叫旧名（发现 · findings 这类）：回旧名；新名在、或旧名不止一个在（init 会叫人定）、或列不出表，回 None。"""
    try:
        tables = names(lark("+table-list", "--base-token", base))
    except SystemExit:
        return None
    old = [o for o, n in ALIAS.items() if n == t and o in tables]
    return old[0] if t not in tables and len(old) == 1 else None


SHEET_SCOPES = ("sheets:spreadsheet:read", "sheets:spreadsheet:write_only", "drive:file:upload")  # 读这一页 · 写字 · 放图（+cells-set-image 先把图传进云空间）


def values(obj):
    """一份返回里所有的字符串值（不看键名）：认 partial_success 这类状态用。"""
    if isinstance(obj, dict):
        return [v for x in obj.values() for v in values(x)]
    if isinstance(obj, list):
        return [v for x in obj for v in values(x)]
    return [obj] if isinstance(obj, str) else []


def sheet_target(link):
    """表格链接 → (spreadsheet token, 子表 id)。要 …/sheets/<token>?sheet=<子表 id> 的形状：脚本只往那一页写，不猜是哪一页。"""
    m, sid = re.search(r"/sheets/([A-Za-z0-9]+)", link), (parse_qs(urlparse(link).query).get("sheet") or [""])[0]
    if not (m and sid):
        die(f"表格链接要是 …/sheets/<token>?sheet=<子表 id> 的形状（打开那一页、复制浏览器地址）：{link}")
    return m.group(1), sid


def sheet_grid(tok, sid, whole=True):
    """这一页 → (子表名, 一共几行格子, [(行号, [格…])…], 有没有没读到的)。整页照真实行号读（中间的空行也算在内）。
    whole：往里写的要整页（一次读不完就找不准最后一行，不写）；读来参考的（doc-read）读到哪算哪，第四样说后面还有没有。"""
    info = lark("+workbook-info", "--spreadsheet-token", tok, service="sheets")
    page = next((x for x in find(info, "sheets") or [] if isinstance(x, dict) and x.get("sheet_id") == sid), None)
    if not page:
        die(f"表格里没有 id 是 {sid} 的那一页（链接里 ?sheet= 后面那一段）")
    got = lark("+csv-get", "--spreadsheet-token", tok, "--sheet-id", sid, "--include-row-prefix=false", service="sheets")
    data = got.get("data") if isinstance(got.get("data"), dict) else got
    if data.get("has_more") and whole:
        die("这一页一次读不完（太大）：脚本找不准最后一行，不往里写")
    rows = list(csv.reader(io.StringIO(data.get("annotated_csv") or data.get("csv") or ""), skipinitialspace=True))  # 不带行号前缀时每行开头空一格
    nums = data.get("row_indices") or list(range(1, len(rows) + 1))
    if len(nums) != len(rows):
        die(f"读回来的行数（{len(rows)}）跟行号（{len(nums)}）对不上：格子里的字也许带着脚本认不出的写法，不往里写")
    return page.get("sheet_name") or page.get("title") or "", int(page.get("row_count") or 0), list(zip(nums, rows)), bool(data.get("has_more"))


def sheet_check(link, keys):
    """sheet-check：写的权限有没有（lark-cli auth check，不动表；只核登录的权限，这个人对这张表格有没有编辑权核不了）· 读得到 · 这几列在表头里认得出。"""
    if not shutil.which("lark-cli"):
        die("没有 lark-cli：先装（npm i -g @larksuite/cli 之类）并 lark-cli auth login")
    r = subprocess.run(["lark-cli", "auth", "check", "--scope", " ".join(SHEET_SCOPES), "--json"], capture_output=True, text=True)
    try:
        lack = json.loads(r.stdout).get("missing") or []
    except (ValueError, AttributeError):
        lack = [] if r.returncode == 0 else list(SHEET_SCOPES)
    if lack:
        die(f"lark-cli 少了 {' '.join(lack)}：照 lark-cli auth check --scope \"{' '.join(SHEET_SCOPES)}\" 给的提示补授权"
            "（补的时候把现有的权限一起带上，lark-cli auth status 看得到；有的登录方式会把没带上的顶掉）")
    name, _, grid, _ = sheet_grid(*sheet_target(link))
    cols = sheet_columns(grid[0][1] if grid else [], keys)
    print(f"「{name}」读得到、写的权限有，认得出：" + " · ".join(f"{k} → {letter(i)} 列" for k, i in cols.items()))


def sheet_add(link, wanted):
    """sheet-add：一行一行地加——每一行先重读这一页（别人可能刚加过），落在最后一行有字的下面。先放图、后写字：
    图在读回来的字里看不见，放图没成就什么都没留下，写字没成下一次也还落在同一行、图和字重做一遍；字是最后一步，认重认到的一定是写完了的行。
    写字不覆盖有字的格（allow_overwrite=false）：那一行刚好有人写了字、被拒的，当没写成退出。"""
    tok, sid = sheet_target(link)
    for w in wanted:
        name, limit, grid, _ = sheet_grid(tok, sid)
        (n, had, cells, images), = sheet_place(grid, [w], limit)
        for i, pic in ({} if had else images).items():
            p = Path(pic).resolve()
            lark("+cells-set-image", "--spreadsheet-token", tok, "--sheet-id", sid, "--range", f"{letter(i)}{n}", "--image", f"./{p.name}", cwd=p.parent, service="sheets")
        if not had and cells:
            lo, hi = min(cells), max(cells)
            span = list(range(lo, hi + 1))
            got = lark("+table-put", "--spreadsheet-token", tok, "--sheets", json.dumps({"sheets": [{
                "name": name, "start_cell": f"{letter(lo)}{n}", "header": False, "allow_overwrite": False,
                "columns": [f"c{i}" for i in span], "data": [[cells.get(i) for i in span]], "dtypes": {f"c{i}": "object" for i in span}}]}, ensure_ascii=False), service="sheets")
            if "partial_success" in values(got):
                die(f"第 {n} 行刚好有人写了字，没写进去（不覆盖别人的格）：下一次同步重读、接着往下加")
        print(f"{n} · {' '.join(str(w.get('cells', {}).get(w.get('key'), '')).split())[:40]}" + (" · 已有" if had else ""))
    print(f"表 {link}")


def doc_read(link):
    """doc-read：手测经验这类飞书文档读成一条一条的字，只读。表格读链接里 ?sheet= 那一页（一页一个链接，不猜读哪页），
    飞书文档读全文；知识库页先认挂的是什么（表格照表格读，文档照文档读，别的不读）。"""
    if not re.match(r"https?://", link):  # 仓里的手测记录：照本机文件读，跟文件版一样
        return local_doc(link)
    m = re.search(r"/(sheets|docx|docs|wiki)/([A-Za-z0-9_-]+)", link)
    if not m:
        die(f"认不出这个链接：手测经验要是飞书表格的一页（…/sheets/<token>?sheet=<子表 id>）、飞书文档（…/docx/<token>）或知识库页（…/wiki/<token>）：{link}")
    kind, tok = m.groups()
    if kind == "wiki":
        node = lark("+node-get", "--node-token", link, service="wiki")
        what, tok = find(node, "obj_type") or "", find(node, "obj_token") or ""
        kind = {"sheet": "sheets", "docx": "docx"}.get(what, "")
        if not (kind and tok):
            die(f"知识库这一页挂的是{what or '认不出的东西'}：手测经验只读表格和文档（多维表格这类先导成表格）：{link}")
    if kind == "sheets":
        sid = (parse_qs(urlparse(link).query).get("sheet") or [""])[0]
        if not sid:
            die(f"表格链接要带 ?sheet=<子表 id>（打开那一页、复制浏览器地址）：手测经验一页一个链接，不猜读哪页：{link}")
        name, _, grid, more = sheet_grid(tok, sid, whole=False)
        return print_doc("表格", name, sheet_items(grid), "这一页一次没读完：后面的行没读到" if more else "")
    got = lark("+fetch", "--doc", link, "--doc-format", "markdown", service="docs")
    text = find(got, "content") or ""
    title = find(got, "title") or next((l.lstrip("# ").strip() for l in text.splitlines() if l.startswith("#")), "")
    print_doc("文档", title, doc_lines(text))


def main(argv=None):
    a, test, owners, link = cli(sys.argv[1:] if argv is None else argv, __doc__)
    if a.act == "doc-read":
        return doc_read(a.link)
    if a.act == "sheet-add":
        return sheet_add(a.link, sheet_rows(a.file))
    if a.act == "sheet-check":
        return sheet_check(a.link, a.columns)
    if a.act == "plan":
        return coverage_lark.overview(a, token(link, "base"))
    if a.act == "init" and a.coverage:
        return coverage_lark.init(token(link, "base"), modules(owners), fields, add_views)
    if a.act == "init" and a.review:
        return init_review(a.base or "", test.get("folder", ""), modules(owners), test.get("base", ""))
    if a.act == "init":
        return init(a.base or test.get("base", ""), test.get("folder", ""), modules(owners), None if a.base else conf_path())
    base = token(link, "base")
    rows = read_rows(a.table, a.file, owners) if a.act == "add" else None  # 先读：标准输入只读得了一次，照旧名再来一次还要用
    # 覆盖记录和扩展字段只对已核过的标准表执行一次，写入异常不得换旧表名重试。
    extended = a.table == COVER or a.table == CASE and (
        getattr(a, "scope", None) or
        a.act == "add" and any(set(CASE_EXTRA).intersection(r) for r in rows) or
        a.act == "set" and any(p.partition("=")[0] in (*CASE_EXTRA, "模块", "可复测用例") for p in a.pairs))
    if extended:
        tables = coverage_lark.table_ids(base)
        tid = coverage_lark.case_name(tables) if a.table == CASE else COVER
        return act(a, owners, link, base, tid, rows, tables=tables)
    try:
        return act(a, owners, link, base, a.table, rows and [dict(r) for r in rows])
    except SystemExit as e:  # 按新名找不到表：表还叫旧名（升级后 init 没跑成）就照旧名再来一次；走到写表那步前出错的才会到这
        was = str(e.code).startswith("✗ lark-cli") and not throttled(e) and was_named(base, a.table)
        if not was:
            raise
        print(f"表还叫「{was}」（init 没跑过）：照旧名找；跑一次 records-lark.py init 改名成「{a.table}」", file=sys.stderr)
        return act(a, owners, link, base, was, rows)


def act(a, owners, link, base, tid, rows=None, *, tables=None):
    """add · list · set · attach；tid：表在飞书里现在叫什么（一般就是 a.table）；rows：add 读好的行。"""
    if a.act == "add":
        check_scope(a, rows)
        shots = [[f.strip() for f in r.get("截图", "").split("\n") if f.strip()] for r in rows]  # 截图是 JSON 数组或换行分隔，路径里可能有逗号
        missing = [f for s in shots for f in s if not Path(f).is_file()]
        if missing:
            die(f"截图文件不在：{'、'.join(missing)}")
        if tables is not None:
            coverage_lark.prepare(base, tables, a.table, rows)
        if VER in COLS[a.table]:  # 待审池没有所属版本：不读需求表、不补选项
            tag(rows, base, tid, existing_only=tables is not None)  # 本地核完再读表
        ids = []
        for i in range(0, len(rows), BATCH):
            got = lark("+record-batch-create", "--base-token", base, "--table-id", tid,
                       "--json", json.dumps({"create_records": [cells(a.table, r) for r in rows[i:i + BATCH]]}, ensure_ascii=False))
            if tables is not None and find(got, "ignored_fields"):
                die("有字段未写入，先回读原表核实，不要重跑 add")
            ids += find(got, "record_id_list") or []
        if tables is not None:
            got = coverage_lark.read_back(base, tid, ids, [cells(a.table, r) for r in rows])
        else:
            try:  # 原接口留着。行已建但编号没读回不让旧调用方自动重试。
                if len(ids) != len(rows):
                    raise SystemExit(f"返回的 record_id 对不上（{len(ids)} / {len(rows)} 行）")
                got = {r["record_id"]: r.get("编号", "") for r in records(base, tid, only=["编号"])}
            except SystemExit as e:
                print(f"✗ 已写入 {len(rows)} 行、编号没读回（{e.code}）：别重跑 add，用 list 查；截图没传，查到编号后用 attach 补", file=sys.stderr)
                print(f"表 {link}")
                return
        for r, rid in zip(rows, ids):
            r["编号"] = got.get(rid) or f"{rid}（编号还没出来）"
        try:  # 同上：截图传失败也退出码 0，行已经在了
            for rid, s in zip(ids, shots):
                upload(base, rid, s, tid)
        except SystemExit as e:
            print(f"✗ 已写入 {len(rows)} 行、截图没传完（{e.code}）：别重跑 add，照下面的编号用 attach 补", file=sys.stderr)
        for r in rows:
            print(f"{r['编号']} · {r.get('模块', '')} · {r.get('原话') or r.get('可复测用例') or r.get('覆盖点', '')}")
        print(f"表 {link}")
    elif a.act == "list":
        # 筛「新」时处理状态不交服务端筛：空着的行（人在表里直接加的）当「新」，服务端的条件只有一层 and / or，带不上「或空着」，交给 keep
        conds = ([["模块", "intersects", [a.module]]] if a.module else []) + \
                ([[STATUS_COL[a.table], "intersects", a.status]] if a.status and not (a.table == "Bug与优化" and "新" in a.status) else [])
        rows = [r for r in coverage_lark.listed(base, a.table, tid, conds) if keep(a.table, r, a)]
        rows.sort(key=lambda r: int(r["编号"]) if r.get("编号", "").isdigit() else 0)
        print(json.dumps(rows, ensure_ascii=False) if a.json else markdown(a.table, rows))
    elif a.act == "set":
        cols = parse_sets(a.table, a.pairs, owners)
        check_scope(a, [cols])
        if "截图" in cols:
            die("截图用 attach 传")
        ids = numbers(a.id)
        # 对每个编号单独补复审状态，后面的批写和回读都沿用同一顺序。
        patches = [cols.copy() for _ in ids]
        targets = None
        if tables is not None:
            targets = coverage_lark.prepare(base, tables, a.table, patches, ids, maintain=a.scope == "维护")
        if cols.get(VER):
            tag([cols], base, tid, existing_only=tables is not None)
        rids = targets or record_ids(base, tid, ids)
        if len(ids) == 1 and tables is None:
            lark("+record-upsert", "--base-token", base, "--table-id", tid, "--record-id", rids[0],
                 "--json", json.dumps(cells(a.table, cols), ensure_ascii=False))
            print(f"{ids[0]} 改了 {'、'.join(cols)}")
            return
        values = [cells(a.table, patch) for patch in patches]
        for i in range(0, len(rids), BATCH):
            batch = dict(zip(rids[i:i + BATCH], values[i:i + BATCH], strict=True))
            got = lark("+record-batch-update", "--base-token", base, "--table-id", tid,
                       "--json", json.dumps({"update_records": batch}, ensure_ascii=False))
            if tables is not None and (set(find(got, "record_id_list") or ()) != set(batch) or find(got, "ignored_fields")):
                die("写入回执不全，先回读原表核实，不要重跑 set")
        if tables is not None:
            coverage_lark.read_back(base, tid, rids, values, numbers=ids)
        print(f"{len(ids)} 行改了 {'、'.join(cols)}（{'、'.join(ids)}）")
    else:
        upload(base, record_ids(base, tid, [a.id])[0], a.files, tid)
        print(f"{a.id} 截图加了 {len(a.files)} 张")


if __name__ == "__main__":
    main()
