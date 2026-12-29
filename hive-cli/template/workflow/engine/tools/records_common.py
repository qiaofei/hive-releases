"""测试记录脚本共用的几样：几张表的列 · 枚举 · 读 config.toml · 读行文件并核 · 核 set 的参数 · 过滤 · 出 markdown · 往表格的一页末尾加行（sheet-add）怎么落位 · 命令行。
别的平台的脚本照样 import，只写那几个动作怎么调那家。两张表叫「Bug与优化」「测试用例」（15.4.31 之前叫 发现 · 动线，15.3.0 之前叫
findings · paths，命令行照认）；Bug与优化表的「测试版本」15.3.1 之前叫「版本」，add · set 写旧名照认。待审池（qa-inc 的 review）另放一个表，名字和列都没跟着改。"""
import argparse, json, os, sys, tomllib
from datetime import datetime
from pathlib import Path

CASE, COVER = "测试用例", "测试覆盖"
# 普通 init 沿用原列。项目授权 init --coverage 后才加测法与关联，不在安装时碰同名用户列。
CASE_LINKS = {"主覆盖点": "关联用例", "相关覆盖点": "相关用例"}
CASE_EXTRA = [*CASE_LINKS, "用例类型", "角色与环境", "前置与样本", "操作步骤", "预期与对照", "判定依据",
              "用例来源", "适用版本", "执行策略", "触发条件", "维护状态", "历史高发", "原用例", "维护依据"]
RESULTS = {"结果", "实际操作路径", "已验证结果", "未覆盖或证据边界", "测试版本", "测试时间", "证据索引"}
COLS = {  # 第一列是飞书的索引列（锁着、挪不走）：放人要读的那句；编号由表自动给，放最后
    "Bug与优化": ["原话", "模块", "原文位置", "备注", "严重度", "截图", "归属", "提出人", "所属版本", "测试版本",
             "处理状态", "任务", "处理去向", "复测", "源头", "该在哪一步拦住", "需求", "编号"],  # 需求：需求表的编号（NO.038），几个逗号隔开
    "测试用例": ["可复测用例", "模块", "结果", "实际操作路径", "已验证结果", "未覆盖或证据边界", "下次怎么测",
             "复测优先级", "所属版本", "测试版本", "测试时间", "证据索引", "编号"],
    COVER: ["覆盖点", "模块", "需求", "规则状态", "规则依据", "适用版本", "风险等级", "失败影响",
            "设计状态", "缺口", "审查时间", *CASE_LINKS.values(), "编号"],
    # 待审池（qa-inc 抓到的先进这，人审过才进发现表）：另放一个表，不在 [test] base 里，动作都带 --base。
    # 它的「版本」就是测的那一版（过闸写进发现表时落到「测试版本」，见 COL_ALIAS）；没有所属版本
    "review": ["原话", "模块", "原文位置", "备注", "严重度", "截图", "归属", "关联PR", "版本", "状态", "指纹", "本机截图", "主表编号", "编号"],
}
MAIN = ("Bug与优化", "测试用例")  # [test] base 里的两张
ALIAS = {"findings": "Bug与优化", "发现": "Bug与优化", "paths": "测试用例", "动线": "测试用例"}  # 旧表名 → 新名：15.3.0 之前英文 · 15.4.31 之前 发现 · 动线
COL_ALIAS = {"Bug与优化": {"版本": "测试版本"}, "测试用例": {}, COVER: {}, "review": {}}  # 15.3.1 之前的列名：旧名 → 新名
VER = "所属版本"  # 单选，值是需求表版本表「版本」列的选项（records-lark.py 核、没给填本版名）；测试版本是测的那一版装好的版本号
ENUMS = {
    "Bug与优化": {"严重度": ("高", "中", "低"), "处理状态": ("新", "已排", "待验收", "已修", "重开", "不修"),
                 "处理去向": ("AI直接修", "AI先确认方案", "并入新手教程", "回归留档", "退回补测", "转需求"),
                 "源头": ("需求没说清", "任务书错", "实现错", "环境"), "该在哪一步拦住": ("定需求", "reviewer", "qa", "拦不住")},
    "测试用例": {"结果": ("通过", "部分通过", "有问题", "阻塞", "未执行"), "复测优先级": ("高", "中", "低"),
             "执行策略": ("核心必测", "常规回归", "风险触发", "专项测试", "已停用"),
             "维护状态": ("待复审", "待补条件", "可用"), "历史高发": ("是", "否")},
    COVER: {"规则状态": ("待确认", "已明确", "已下线"), "风险等级": ("高", "中", "低"),
            "设计状态": ("待复盘", "缺用例", "部分覆盖", "充分")},
    "review": {"严重度": ("高", "中", "低"), "状态": ("🟡待审", "✅通过入表", "❌误报丢弃", "🚀已入主表")},
}
MAXLEN = {"Bug与优化": 300, "测试用例": 120, COVER: 500, "review": 300}  # 单格上限（字）
MAXLEN_COL = {"Bug与优化": {"原话": 200, "原文位置": 120, "备注": 1000}, "测试用例": {c: 500 for c in CASE_EXTRA}, COVER: {},
              "review": {"原话": 200, "原文位置": 120, "备注": 1000}}  # 这几列单算；备注：记 bug 的人写 600 以内，留给后面接着写的
STATUS_COL = {"Bug与优化": "处理状态", "测试用例": "结果", COVER: "规则状态", "review": "状态"}  # list --status 筛的列
COMMA = ("模块", "需求", *CASE_LINKS, "原用例")  # 逗号隔开几个的列：列表值逗号拼，全角逗号、空格理掉


def die(msg):
    raise SystemExit(f"✗ {msg}")


def conf_path():
    """从当前目录往上找 workflow/config.toml；找不到返回 None。"""
    return next((d / "workflow/config.toml" for d in [Path.cwd(), *Path.cwd().parents] if (d / "workflow/config.toml").is_file()), None)


def conf():
    """返回 ([test] 节, [owners] 节, [people] 节)；找不到 config.toml 返回三个空字典。[owners] · [people] 的值都整理成名单。"""
    p = conf_path()
    if not p:
        return {}, {}, {}
    try:
        data = tomllib.loads(p.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as e:
        die(f"读不了 {p}：{e}")
    lists = lambda sec: {who: [v] if isinstance(v, str) else list(v) for who, v in (data.get(sec) or {}).items()}
    return data.get("test") or {}, lists("owners"), lists("people")


def modules(owners):
    return [m for mods in owners.values() for m in mods]


def split_mods(v):
    return [m.strip() for m in str(v).replace("，", ",").split(",") if m.strip()]


def text(k, v):
    if isinstance(v, list):
        return ",".join(map(str, v)) if k in COMMA else "\n".join(map(str, v))
    return "" if v is None else str(v)


def check_mods(v, owners, where="", col="模块"):
    """模块只有一套词表 [owners]（needs-lark.py 的模块列也用这条）。"""
    bad = [m for m in split_mods(v) if m not in modules(owners)]
    if bad:
        die(f"{where}{col} {'、'.join(bad)} 不在 config.toml [owners] 里（有：{'、'.join(modules(owners))}）")


def renamed(table, row, where=""):
    """一行里的旧列名（Bug与优化表「版本」）换成新名，原地改；新旧两个都写了不一样的值就拒。"""
    for old, new in COL_ALIAS[table].items():
        if old in row:
            v = row.pop(old)
            if row.get(new, v) != v:
                die(f"{where}「{old}」和「{new}」都写了：{old} 是 {new} 的旧名，只写 {new}")
            row[new] = v
    return row


def columns(table, extended=True):
    return [*COLS[CASE][:-1], *CASE_EXTRA, "编号"] if table == CASE and extended else COLS[table]


def check_result(r):
    if not (r.get("结果") and r.get("测试版本", "").strip()):
        die("实测结果与测试版本一起写，不能把旧结果换成本版")
    if r["结果"] == "未执行":
        die("未执行原因留在本轮清单，不覆盖旧用例")
    if r["结果"] != "阻塞" and (not r.get("实际操作路径", "").strip() or not r.get("已验证结果", "").strip()):
        die("本次实测要同时写实际操作路径和已验证结果")
    if r["结果"] in ("阻塞", "部分通过") and not r.get("未覆盖或证据边界", "").strip():
        die("阻塞或部分通过要交代未覆盖或证据边界")
    try:
        when = datetime.fromisoformat(r.get("测试时间", ""))
    except ValueError:
        when = None
    if not when or when.utcoffset() is None:
        die("本次测试时间要用带时区的 ISO 日期时间")


def check_scope(a, rows):
    """内置工具的防误写选项，不代替委托授权。老调用未指定时保留原接口。"""
    if not a.scope:
        return
    if a.scope == "实测":
        if a.table != CASE or a.act != "set" or any(set(r) - RESULTS for r in rows):
            die("实测范围只能用 set 更新已有测试用例的实测列")
        for r in rows:
            check_result(r)
            # 整组替换最近摘要，未填的可选证据不能从另一次尝试继承。原件留在轮次报告。
            for key in sorted(RESULTS):
                r.setdefault(key, "")
    elif a.table not in (CASE, COVER) or any(RESULTS.intersection(r) for r in rows):
        die("维护范围只改测试覆盖和用例设计，不写实测列")
    elif a.table == CASE and a.act == "add" and any(
            not r.get("模块") or not r.get("可复测用例", "").strip() for r in rows):
        die("维护用例要写模块和可复测用例")


def check_priority(old, patch):
    if "复测优先级" in patch and old.get("复测优先级"):
        order = ENUMS[CASE]["复测优先级"]
        before, after = old["复测优先级"], patch["复测优先级"]
        if before not in order or after not in order or order.index(after) > order.index(before):
            die("自主维护不能降低或清空已有优先级，请先确认")


def check(table, row, owners, where=""):
    """核一行（add 的整行或 set 的几格）：列名 · 枚举 · 模块在 [owners] · 单格长度。不过就退出。"""
    if table == COVER:
        if set(row).intersection(CASE_LINKS.values()):
            die(f"{where}反向关联只读，请在测试用例上写主覆盖点、相关覆盖点")
        for k in ("覆盖点", "模块"):
            if k in row and not row[k].strip():
                die(f"{where}{k} 不能为空")
    if table == CASE:
        if "主覆盖点" in row and len(split_mods(row["主覆盖点"])) != 1:
            die(f"{where}主覆盖点只填一个编号")
        if row.get("执行策略") == "已停用" and not row.get("维护依据", "").strip():
            die(f"{where}停用用例要写维护依据，保留旧编号与实测")
    for k, v in row.items():
        if k not in columns(table):
            die(f"{where}不认的列：{k}（{table} 的列：{' · '.join(columns(table))}）")
        allowed = ENUMS[table].get(k)
        if allowed and v and v not in allowed:
            die(f"{where}{k} 只认 {' · '.join(allowed)}：{v}")
        if k == "模块" and owners:
            check_mods(v, owners, where)
        most = MAXLEN_COL[table].get(k, MAXLEN[table])
        if k not in ("截图", "本机截图") and len(v) > most:  # 截图是路径，几张就超，不算
            die(f"{where}「{k}」超长：{len(v)} 字，最多 {most} 字")


def read_rows(table, src, owners):
    """行文件：JSON 数组，每条一个对象（单个对象也认）。两张表的编号都由表给（传进来的不算）；
    Bug与优化：处理状态一律写「新」、严重度必填、归属空的照 [owners] 补（写 - 的留空：拿不准归谁、等人分的，别照模块硬补一个）；review 同样，状态一律写「🟡待审」。"""
    with (open(src, encoding="utf-8") if src != "-" else sys.stdin) as f:
        data = json.load(f, strict=False)  # 字符串里的真换行照收
    out = []
    for i, r in enumerate(data if isinstance(data, list) else [data], 1):
        if not isinstance(r, dict):
            die(f"第 {i} 条要是一个对象：{r!r}")
        row = renamed(table, {k: text(k, v) for k, v in r.items()}, f"第 {i} 条：")
        for k in COMMA:
            if k in row:
                row[k] = ",".join(split_mods(row[k]))
        row.pop("编号", None)
        if table == COVER and not (row.get("覆盖点") and row.get("模块")):
            die(f"第 {i} 条要写覆盖点和模块")
        if table in ("Bug与优化", "review"):
            row[STATUS_COL[table]] = ENUMS[table][STATUS_COL[table]][0]
            if not row.get("严重度"):
                die(f"第 {i} 条没写严重度（只认 高 · 中 · 低）")
            if row.get("归属", "").strip() == "-":  # 明说先不分人：留空
                row["归属"] = ""
            elif not row.get("归属"):
                row["归属"] = ",".join(dict.fromkeys(
                    who for m in split_mods(row.get("模块", "")) for who, mods in owners.items() if m in mods))
        check(table, row, owners, f"第 {i} 条：")
        out.append(row)
    return out


def parse_sets(table, pairs, owners):
    cols = {}
    for p in pairs:
        k, eq, v = p.partition("=")
        if not eq:
            die(f"要写成 <列>=<值>：{p}")
        if k == "编号":
            die("编号不能改")
        if k in COMMA:
            v = ",".join(split_mods(v))
        cols[k] = v
    renamed(table, cols)
    check(table, cols, owners)
    return cols


def numbers(id_):
    """set 的编号：一个，或逗号隔开几个（收版本一次把一批 bug 的所属版本改成新版）；去重，照给的先后。"""
    ids = list(dict.fromkeys(x.strip() for x in id_.replace("，", ",").split(",") if x.strip()))
    return ids or die("要给编号：set <表> <编号>[,<编号>…] <列>=<值>…")


def keep(table, row, a):
    """--module：这行的模块里有它 · --owner：归属是他的加上空着的（好问归不归他）· --status：处理状态（测试用例表是结果）在里面 ·
    --version：所属版本是它。Bug与优化表处理状态空着的当「新」：人在表里直接加的行不经 add，处理状态是空的。"""
    if a.id is not None and str(row.get("编号", "")) != a.id:
        return False
    if a.module and a.module not in split_mods(row.get("模块", "")):
        return False
    if a.version and row.get("适用版本" if table == COVER else VER, "") != a.version:
        return False
    if a.owner and row.get("归属", "") and a.owner not in split_mods(row["归属"]):
        return False
    return not a.status or (row.get(STATUS_COL[table]) or ("新" if table == "Bug与优化" else "")) in a.status


def md(cols, rows):
    """表头 + 几行格子 → markdown 表（needs-lark.py 也用）。"""
    cell = lambda v: str(v).replace("|", "\\|").replace("\n", "<br>")
    return "\n".join(["| " + " | ".join(cols) + " |", "|---" * len(cols) + "|", *("| " + " | ".join(map(cell, r)) + " |" for r in rows)])


def markdown(table, rows):
    extra = table == CASE and any(k in r for r in rows for k in CASE_EXTRA)
    cols = ["编号", *columns(table, extra)[:-1]]  # 给 AI 读：编号放前面，好接着 set
    return md(cols, [[r.get(c, "") for c in cols] for r in rows])


def letter(i):
    """第几列（从 0 起）→ 列字母：0 → A，26 → AA。"""
    out, i = "", i + 1
    while i:
        i, r = divmod(i - 1, 26)
        out = chr(65 + r) + out
    return out


def sheet_columns(header, keys):
    """表格那一页的表头（一行格子）→ {配置里写的列名: 第几列（从 0 起）}。照表头的字认，不照列字母：先认一字不差的，
    再认「它后面紧跟着括号、斜杠这类说明」的（表头常写成「标题（必填）」「说明／进度」：写「标题」「说明」就认得出）。
    光是「以它开头」的不认（「问题」会错认成「问题截图」）。认不出、同一档里几列都像、或者两个键认到了同一列的，都退出：不猜。"""
    got, heads = {}, [str(h).strip() for h in header]
    for k in keys:
        want = str(k).strip()
        hit = next((h for h in ([i for i, h in enumerate(heads) if h == want],
                                [i for i, h in enumerate(heads) if want and h.startswith(want) and len(h) > len(want) and h[len(want)] in "（(／/:：· -—"]) if h), [])
        if len(hit) != 1:
            die(f"表头里{'找不到' if not hit else '有几列都像'}「{k}」（表头：{' · '.join(h for h in heads if h)}）：[blackbox.sheet] columns 的键照表头的字写（表头带括号、斜杠这类说明的，写说明前面那一截）")
        if same := [o for o, i in got.items() if i == hit[0]]:
            die(f"「{same[0]}」和「{k}」认到了同一列（{heads[hit[0]]}）：[blackbox.sheet] columns 里一列只能写一次")
        got[k] = hit[0]
    return got


def sheet_rows(src):
    """sheet-add 的行文件：JSON 数组，每条 {"cells": {列名: 字}, "images": {列名: 图片路径}, "key": 认重用的那一列的列名}。"""
    with (open(src, encoding="utf-8") if src != "-" else sys.stdin) as f:
        data = json.load(f)
    data = data if isinstance(data, list) else [data]
    for i, w in enumerate(data, 1):
        if not (isinstance(w, dict) and isinstance(w.get("cells", {}), dict) and isinstance(w.get("images", {}), dict) and (w.get("cells") or w.get("images"))):
            die(f"第 {i} 条要是 {{\"cells\": {{列名: 字}}, \"images\": {{列名: 图片路径}}, \"key\": 列名}}：{w!r}")
        missing = [p for p in w.get("images", {}).values() if not Path(p).is_file()]
        if missing:
            die(f"第 {i} 条的图片不在：{'、'.join(map(str, missing))}")
    return data


def sheet_place(grid, wanted, limit=0):
    """往表格的一页末尾加行，每行落在哪：grid = 这一页现有的格子 [(行号, [格…])…]（头一行是表头），wanted = sheet_rows 读出来的行。
    返回 [(行号, 是不是已经有了, {第几列: 字}, {第几列: 图片路径})…]。新行接在最后一行有字的下面，一条一行；
    认重：key 那一列的字（空白归一后）跟已有某一行一样的算已经加过（重跑、或者人先手抄过一份），不再加，给回那一行的行号。
    limit：这一页一共几行格子（满了就退出，让人去加行：加行是动别人的表的结构，脚本不替人做）。"""
    if not grid:
        die("这一页是空的，连表头都没有")
    header = grid[0][1]
    cols = sheet_columns(header, list(dict.fromkeys(k for w in wanted for k in (*w.get("cells", {}), *w.get("images", {})))))
    norm = lambda v: " ".join(str(v or "").split())
    grid, last, out = list(grid), max((n for n, cells in grid if any(norm(c) for c in cells)), default=grid[0][0]), []
    for w in wanted:
        key = w.get("key") if w.get("key") in w.get("cells", {}) else None
        text = norm(w["cells"][key]) if key else ""
        hit = next((n for n, cells in grid[1:] if text and cols[key] < len(cells) and norm(cells[cols[key]]) == text), 0)
        if hit:
            out.append((hit, True, {}, {}))
            continue
        last += 1
        if limit and last > limit:
            die(f"这一页的格子用完了（一共 {limit} 行，最后一行有字的是第 {last - 1} 行）：请人在这一页末尾加几行再同步")
        cells = {cols[k]: str(v) for k, v in w.get("cells", {}).items()}
        out.append((last, False, cells, {cols[k]: str(p) for k, p in w.get("images", {}).items()}))
        grid.append((last, [cells.get(i, "") for i in range(max(cells, default=-1) + 1)]))  # 同一批里后面的行跟它认重
    return out


def sheet_items(grid):
    """doc-read 读表格的一页：[(行号, [格…])…] → [(行号, 「列名: 字 · 列名: 字」)…]。头一行有字的当表头，往下有字的每一行一条；
    空着的格不写，表头空着的那一列写成「X 列」（列字母），格里的换行、连着的空白并成一个空格。"""
    norm = lambda v: " ".join(str(v or "").split())
    rows = [(n, cells) for n, cells in grid if any(norm(c) for c in cells)]
    if not rows:
        return []
    top = next((k for k, (_, cells) in enumerate(rows) if sum(1 for c in cells if norm(c)) > 1), 0)  # 表头上面常有一行合并的大标题：认第一行有两格以上字的
    head = [norm(h) for h in rows[top][1]]
    name = lambda i: head[i] if i < len(head) and head[i] else f"{letter(i)} 列"
    return [(n, " · ".join(f"{name(i)}: {norm(c)}" for i, c in enumerate(cells) if norm(c))) for n, cells in rows[top + 1:]]


def doc_lines(text):
    """doc-read 读文档：正文 → [(第几条, 字)…]。有字的每一行一条（标题、列表项、一段话各是一条），连着的空白并成一个空格。"""
    return list(enumerate((" ".join(l.split()) for l in str(text or "").splitlines() if l.strip()), 1))


def local_doc(link):
    """doc-read 读本机的文件（两版记录工具都用：仓里的手测记录）：{"rows": [[…]…]} 的 JSON 当表格的一页（编号是行号），别的文件当文档。"""
    p = Path(os.path.expanduser(link))
    if not p.is_file():
        die(f"手测经验的文件不在：{p}")
    text = p.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except ValueError:
        data = None
    if isinstance(data, dict) and isinstance(data.get("rows"), list):
        return print_doc("表格", p.stem, sheet_items([(i, [str(c or "") for c in r] if isinstance(r, list) else []) for i, r in enumerate(data["rows"], 1)]))
    print_doc("文档", p.stem, doc_lines(text))


def print_doc(kind, title, items, more=""):
    """doc-read 的输出：头一行「# 表格 · <页名>」或「# 文档 · <标题>」，往下一条一行「〔编号〕字」（表格的编号是行号）；more：没读全时补一句。"""
    print(f"# {kind} · {' '.join(str(title or '').split()) or '（没有标题）'}")
    for n, text in items:
        print(f"〔{n}〕{text}")
    more and print(f"（{more}）")


def cli(argv, doc):
    """五个动作的参数；表名认 Bug与优化 · 测试用例 · review（旧名 发现 · 动线 · findings · paths 照认，往下一律用新名）；--base 覆盖 config.toml 的 [test] base（review 只认 --base）。
    返回 (参数, [test], [owners], base)。"""
    ap = argparse.ArgumentParser(description=doc.splitlines()[0])
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--base", help="多维表格的链接（文件版是 JSON 文件路径），不给就读 config.toml [test] base")
    sub = ap.add_subparsers(dest="act", required=True)
    kind = sub.add_parser("init", parents=[common]).add_mutually_exclusive_group()
    kind.add_argument("--review", action="store_true", help="建 / 核待审池（另一个表）")
    kind.add_argument("--coverage", action="store_true", help="在已有测试记录中启用测试覆盖与用例关联")
    p = sub.add_parser("plan", parents=[common], help="只读，按模块核对覆盖点、旧用例和实测记录")
    p.add_argument("--module", required=True)
    p.add_argument("--mode", choices=["模块", "回归", "全量"], default="模块")
    p.add_argument("--include", help="点名、条件就绪、改动或现场异常触发的用例编号，多个用逗号隔开")
    p.add_argument("--installed", action="store_true", help="已核实目标安装包可测，纳入只缺实装的用例")
    p.add_argument("--build", help="对照的实际测试版本，精确匹配")
    p.add_argument("--check", metavar="本轮摘要", help="配合 --build，只读核对本轮 JSON 摘要、实测和问题双向索引，- 读标准输入")
    p.add_argument("--json", action="store_true")
    tbl = dict(choices=[*COLS, *ALIAS])
    write = argparse.ArgumentParser(add_help=False, parents=[common])
    write.add_argument("--scope", choices=["维护", "实测"], help="限制写入列，防止维护用例时误写实测，或写结果时动到设计")
    p = sub.add_parser("add", parents=[write]); p.add_argument("table", **tbl); p.add_argument("file")
    p = sub.add_parser("list", parents=[common]); p.add_argument("table", **tbl)
    p.add_argument("--id", help="只列这个编号，按原样精确匹配")
    p.add_argument("--module"); p.add_argument("--owner"); p.add_argument("--status"); p.add_argument("--version", help="所属版本")
    p.add_argument("--json", action="store_true", help="出 JSON 数组（给脚本读）")
    p = sub.add_parser("set", parents=[write]); p.add_argument("table", **tbl); p.add_argument("id"); p.add_argument("pairs", nargs="+")
    p = sub.add_parser("attach", parents=[common]); p.add_argument("table", **tbl); p.add_argument("id"); p.add_argument("files", nargs="+")
    p = sub.add_parser("sheet-add", parents=[common]); p.add_argument("link"); p.add_argument("file")  # 往表格的一页末尾加行（qa-inc 过闸时同步用），不碰 [test] base 那张表
    p = sub.add_parser("sheet-check", parents=[common]); p.add_argument("link"); p.add_argument("columns", nargs="+")
    sub.add_parser("doc-read", parents=[common]).add_argument("link")  # 手测经验这类文档读成一条一条的字（qa-inc 写卡前读），只读，不碰 [test] base 那张表
    a = ap.parse_args(argv)
    if hasattr(a, "table"):
        a.table = ALIAS.get(a.table, a.table)
    if a.act == "list":
        if a.id is not None and not a.id.strip():
            die("--id 要给编号")
        if a.owner and a.table in (CASE, COVER):
            die(f"{a.table}表没有归属列，用 --module")
        a.status = [x.strip() for x in (a.status or "").split(",") if x.strip()]
        bad = [s for s in a.status if s not in ENUMS[a.table][STATUS_COL[a.table]]]
        if bad:
            die(f"--status 只认 {' · '.join(ENUMS[a.table][STATUS_COL[a.table]])}：{'、'.join(bad)}")
    if a.act == "attach":
        if a.table in (CASE, COVER):
            die("只有 Bug与优化表有截图列（待审池 review 也有）")
        missing = [f for f in a.files if not Path(f).is_file()]
        if missing:
            die(f"图片不在：{'、'.join(missing)}")
    test, owners, _ = conf()
    pool = getattr(a, "table", "") == "review" or getattr(a, "review", False)
    if pool and a.act != "init" and not a.base:
        die("待审池另放一个表：带 --base <链接>（qa-inc.py 照 [blackbox] review_base 带）")
    base = a.base or ("" if pool else test.get("base", ""))
    if a.act == "init" and a.coverage and not base:
        die("init --coverage 只用于已有的测试记录，先配置 base 或指定 --base")
    if a.act == "plan":
        if a.check is not None and (not a.check.strip() or not (a.build or "").strip()):
            die("--check 需要本轮摘要和 --build 测试版本")
        if split_mods(a.module) != [a.module]:
            die("--module 指定一个模块")
        if owners:
            check_mods(a.module, owners)
    if a.act not in ("init", "sheet-add", "sheet-check", "doc-read") and not base:
        die("没有表：config.toml [test] base 空着（先 init），或用 --base <链接>")
    return a, test, owners, base
