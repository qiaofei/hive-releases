"""需求表「版本」表按版本号起的页签 · 总看板本版那排卡 · 沟通表「开着」「关了」页签和总看板的沟通、待办、调研卡 · 待办表三个页签（「未完成」按负责人分组）。
needs-lark.py 调：move --ver 排进还没有页签的版本时 add_tab，收版本时 switch，init 时 talk 和 todo。
几个入口都回要打印的几行话（list[str]），自己不打印、不退出、不抛：页签和卡片做不成不挡挪行、收版本和 init，回一行「⚠ …」说手工怎么做。

页签（Felix 12-09 定，名字 =「排期词 + 空格 + 版本号」，和迁移脚本建的一样）：「本版 <号> 看板」kanban ·「本版 <号> 清单」grid 按负责人分组 ·
别的每个版本一个 grid 页签「后续 <号>」/「往期 <号>」· 「全部」不筛。筛选一律「节点 == false 且 版本 = <号>」（版本条件，不用排期条件）。
「本版 <号> 看板」「本版 <号> 清单」不是两个都在的表（还是 看板 · 清单 · 后续 · 往期 那套）页签和卡都不碰；只缺一个的（多半是人改了名）说缺哪个。
总看板：建议只留「本版 <号> 待修 bug」「本版 <号> 待复测」两张测试卡，旧版五张也照换。沟通、待办、调研不按版本筛。

lark-cli 1.0.100 的坑（12-09 对真飞书核过）：
- 页签筛选读写都是 {"logic": "and", "conditions": [["节点", "==", false], ["版本", "intersects", ["0.2.0"]]]}；值写选项名，选项不存在报 800030005。
  新建的页签读回 {"conditions": [], "logic": "and"}。
- +view-rename / +view-create 撞名报 800010503；+view-create 回 data.views[0].id；新页签只能落在最后（lark-cli 排不了序）。
- 卡片筛选是 {"conjunction": "and", "conditions": [{"field_name", "operator", "value": [选项名]}]}，飞书按选项 id 存；
  +dashboard-block-update --data-config 只换给的顶层键（给 filter 就整个 filter 换掉）；--name 连卡上的说明（viewModel 的 description）一起改。
- v3 +field-update 照名字往后追加选项不丢行里的值（12-09 真飞书核过）；整列覆盖，漏带的选项删掉、行里的值清空，改选项名也丢；
  这里补选项走 v1 PUT、原有选项带 id 送回，也真跑过。
"""
import json, os, shutil, subprocess, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from records_common import die
from lark_common import find, lark

TABLE = COL = "版本"  # 版本表、它的「版本」列
NODE = ["节点", "==", False]
GROUP = [{"field": "负责人", "desc": False}]
DASH, TEST_COL = "总看板", "所属版本"
TALK = "沟通"
TALK_OPEN = {"logic": "and", "conditions": [["状态", "disjoint", ["关了"]]]}  # 已回等提出人核对后续再关，空状态也留在第一页
TALK_CLOSED = {"logic": "and", "conditions": [["状态", "intersects", ["关了"]]]}
TALK_OLD = {"logic": "and", "conditions": [["状态", "disjoint", ["已回", "关了"]]]}
TALK_GROUP = [{"field": "给谁", "desc": False}]
TODO = "待办"
TODO_TABS = {"未完成": ["状态", "disjoint", ["待确认", "已完成", "已取消"]],  # 人直接加的空状态也留在未完成
             "待确认": ["状态", "intersects", ["待确认"]],
             "已结束": ["状态", "intersects", ["已完成", "已取消"]]}
TODO_SORT = [{"field": "截止日期", "desc": False}]
now_tab = lambda v, kind: f"本版 {v} {kind}"  # 本版的看板 · 清单
CARD = "本版 {} "  # 总看板本版那排卡的开头


def js(o):
    return json.dumps(o, ensure_ascii=False)


def why(e):
    s = " ".join(str(e).split())  # 飞书的 hint 带换行，压成一行
    return (s[2:] if s.startswith("✗ ") else s)[:160] or type(e).__name__


def api(method, path, params=None, body=None):
    """lark-cli api（v1 接口）：返回 data；失败照 lark() 的口径 die。"""
    if not shutil.which("lark-cli"):
        die("没有 lark-cli")
    a = ["lark-cli", "api", method, path] + (["--params", js(params)] if params else []) + (["--data", js(body)] if body is not None else [])
    r = subprocess.run(a + ["--as", "user"], capture_output=True, text=True)
    try:
        out = json.loads(r.stdout) if r.stdout.strip() else {}
    except ValueError:
        out = None
    data = out.get("data") if isinstance(out, dict) else None
    if r.returncode != 0 or not isinstance(out, dict) or out.get("ok") is False or (isinstance(data, dict) and data.get("code") not in (None, 0)):
        try:
            err = json.loads(r.stderr or r.stdout).get("error") or {}
            msg = f"{err.get('message', '')} {err.get('hint', '')}".strip()
        except (ValueError, AttributeError):
            msg = (r.stderr or r.stdout).strip()[:300]
        die(f"lark-cli api {method} 失败：{msg}")
    return data if isinstance(data, dict) else {}


# ---------- 页签 ----------

def views(base, table=TABLE):
    out, off = [], 0
    while True:
        d = lark("+view-list", "--base-token", base, "--table-id", table, "--limit", "200", "--offset", str(off))
        page = find(d, "views") or []
        out += [{"id": v["id"], "name": v["name"], "type": v.get("type")} for v in page]
        off += len(page)
        if not page or off >= int(find(d, "total") or 0):
            return out


def get(base, vid, k, table=TABLE):
    """k = filter · group · sort · visible-fields。"""
    return find(lark(f"+view-get-{k}", "--base-token", base, "--table-id", table, "--view-id", vid), k.replace("-", "_"))


def put(base, vid, k, body, table=TABLE):
    lark(f"+view-set-{k}", "--base-token", base, "--table-id", table, "--view-id", vid, "--json", js(body))


def aim(flt, ver):
    """原筛选上换掉「版本」「排期」条件、保证有「节点 == false」，再加「版本 = ver」。"""
    keep = [c for c in (flt or {}).get("conditions") or [] if not (isinstance(c, list) and c and c[0] in (COL, "排期"))]
    if NODE not in keep:
        keep.insert(0, NODE)
    return {"logic": "and", "conditions": keep + [[COL, "intersects", [ver]]]}


def same(a, b):
    key = lambda f: ((f or {}).get("logic") or "and", sorted(js(c) for c in (f or {}).get("conditions") or []))
    return key(a) == key(b)


def point(base, vid, ver, flt=None):
    """页签筛选指到 ver（别的条件留着）；已指着不写。返回写没写。"""
    flt = get(base, vid, "filter") if flt is None else flt
    want = aim(flt, ver)
    if same(flt, want):
        return False
    put(base, vid, "filter", want)
    return True


def like(base, vid):
    return {"visible": get(base, vid, "visible-fields") or [], "sort": get(base, vid, "sort") or []} if vid else {}


def dress(base, vid, ver, cfg):
    """新页签：按负责人分组，显示列和排序抄清单页签，最后筛这一版（筛选还空着 = 没配完，重跑照这个认）。"""
    put(base, vid, "group", {"group_config": GROUP})
    if cfg.get("visible"):
        put(base, vid, "visible-fields", {"visible_fields": cfg["visible"]})
    if cfg.get("sort"):
        put(base, vid, "sort", {"sort_config": cfg["sort"]})
    put(base, vid, "filter", aim({}, ver))


def create(base, name, table=TABLE):
    got = lark("+view-create", "--base-token", base, "--table-id", table, "--json", js({"name": name, "type": "grid"}))
    vid = ((find(got, "views") or [{}])[0] or {}).get("id")
    return vid or next(v["id"] for v in views(base, table) if v["name"] == name)


def blank(base, v, table=TABLE):
    """同名表格页签已在、筛选还空着：上回建了没配完（dress 最后才写筛选）。"""
    return v.get("type", "grid") == "grid" and not (get(base, v["id"], "filter", table) or {}).get("conditions")


def plain_ver(flt):
    """筛选正好是「节点 == false 且 版本 = <某号>」（工具配的样子）：回那个号，别的回 None。"""
    c = (flt or {}).get("conditions") or []
    v = [x for x in c if isinstance(x, list) and x[:2] == [COL, "intersects"] and len(x) > 2 and len(x[2] or []) == 1]
    return v[0][2][0] if (flt or {}).get("logic", "and") == "and" and len(c) == 2 and NODE in c and v else None


def other(base, v, ver):
    """「后续 / 往期 <号>」页签已在：没配完（表格页签、筛选空着）回 "dress"；工具配的样子（plain_ver）改指 ver，回写没写；
    别的（人自己配的、看板页签）回 None，不动。"""
    flt = get(base, v["id"], "filter") or {}
    if v.get("type", "grid") == "grid" and not flt.get("conditions"):
        return "dress"
    return point(base, v["id"], ver, flt) if plain_ver(flt) else None


def add_tab(base, ver, cur):
    """move --ver 用：表里「本版 <cur> 看板」「本版 <cur> 清单」都在（按版本号起页签的表）、还没有「后续 <ver>」时，建 grid 页签「后续 <ver>」。
    ver 要已是「版本」列的选项（筛选写没有的选项飞书拒）。ver == cur、已有、表不按版本号起页签 → []。"""
    if not ver or not cur or ver == cur:
        return []
    name = f"后续 {ver}"
    try:
        by = {v["name"]: v for v in views(base)}
        lost = [now_tab(cur, k) for k in ("看板", "清单") if now_tab(cur, k) not in by]
        if len(lost) == 1:  # 两个本版页签缺一个：多半是人改了名，说一声，不然以后都不加
            return [f"没找到「{lost[0]}」页签，没加「{name}」：把它改回这个名后再排一次（同一条 move 重跑）"]
        if lost or now_tab(ver, "清单") in by:
            return []
        old = by.get(name)
        if old and not blank(base, old):
            return [] if plain_ver(get(base, old["id"], "filter")) else [f"已有页签「{name}」（不是工具配的），没动"]
        dress(base, old["id"] if old else create(base, name), ver, like(base, by[now_tab(cur, "清单")]["id"]))
        return [f"+ 版本表加了页签「{name}」（在最后，要挪位置手拖）"]
    except (SystemExit, Exception) as e:
        return [f"⚠ 版本表页签「{name}」没建成（{why(e)}）：再排一次会接着建；或手工加个表格页签「{name}」，筛 节点 = 否 且 版本 = {ver}、按负责人分组"]


NO_TABS = "没找到「本版 {} 看板」「本版 {} 清单」页签，页签和总看板的卡都没动（这两个页签都在的表才换）"


def behind(base, old, new):
    """收版本 old → new 停在了 ⑦：「本版 <old> 看板 / 清单」都还在、「本版 <new> …」一个都没有。读不成当没停（不挡）。"""
    try:
        have = {v["name"] for v in views(base)}
    except (SystemExit, Exception):
        return False
    return all(now_tab(old, k) in have for k in ("看板", "清单")) and not any(now_tab(new, k) in have for k in ("看板", "清单"))


def tabs(base, old, new):
    """回 (要打的几行, 卡要不要接着换)：页签没认准（没找到、缺一个、新旧同名的都在）卡也不动，免得页签和卡对不上。"""
    done = []
    past, later = f"往期 {old}", f"后续 {new}"
    try:
        by = {v["name"]: v for v in views(base)}
        for kind in ("看板", "清单"):
            if now_tab(old, kind) in by and now_tab(new, kind) in by:
                return [f"⚠ 版本表「{now_tab(old, kind)}」「{now_tab(new, kind)}」两个页签都在，认不准换哪个，页签和总看板的卡都没动："
                        f"删掉你自己建的那个（筛选不是「节点 = 否 且 版本 = {old}」的那个）再收一次"], False
        k, q = (by.get(now_tab(old, x)) or by.get(now_tab(new, x)) for x in ("看板", "清单"))
        if not k and not q:
            return [NO_TABS.format(old, old)], False
        if not k or not q:
            lost = now_tab(old, "清单" if k else "看板")
            return [f"没找到「{lost}」页签（「{(k or q)['name']}」在），页签和总看板的卡都没动：把它补回 / 改回这个名后重跑 version --close {new}"], False
        for v, kind in ((k, "看板"), (q, "清单")):  # 先改筛选再改名：断在中间，重跑照名字和筛选认得出
            if point(base, v["id"], new):
                done.append(f"「{v['name']}」筛选改指 {new}")
            if v["name"] != now_tab(new, kind):
                lark("+view-rename", "--base-token", base, "--table-id", TABLE, "--view-id", v["id"], "--name", now_tab(new, kind))
                done.append(f"「{v['name']}」改名「{now_tab(new, kind)}」")
        note = []
        o, n = by.get(past), by.get(later)
        hit = other(base, o, old) if o else None
        if o and hit is not None:  # 「往期 <old>」已在（上回改完名、或上回新建了没配完）
            if hit == "dress":
                dress(base, o["id"], old, like(base, q["id"]))
            if hit:
                done.append(f"「{past}」筛选改指 {old}")
        elif o:
            note.append(f"已有页签「{past}」（不是工具配的），没动")
        elif n and (hit := other(base, n, old)) is not None:  # 原来排后续的「后续 <new>」对调成「往期 <old>」：先改筛选再改名
            if hit == "dress":
                dress(base, n["id"], old, like(base, q["id"]))
            if hit:
                done.append(f"「{later}」筛选改指 {old}")
            lark("+view-rename", "--base-token", base, "--table-id", TABLE, "--view-id", n["id"], "--name", past)
            done.append(f"「{later}」改名「{past}」")
        else:
            note += [f"已有页签「{later}」（不是工具配的），没动"] if n else []
            dress(base, create(base, past), old, like(base, q["id"]))
            done.append(f"新建「{past}」（在最后，要挪位置手拖）")
        return ([f"版本表页签换到 {new}：{' · '.join(done)}"] if done else []) + note, True
    except (SystemExit, Exception) as e:  # 手工怎么改说终态：做了一半的，照它核还差哪样
        return ([f"版本表页签换到 {new}：{' · '.join(done)}"] if done else []) + [
            f"⚠ 版本表页签没换完（{why(e)}）：再收一次会接着换；或手工改成这样：本版两个页签叫「{now_tab(new, '看板')}」「{now_tab(new, '清单')}」、"
            f"筛选的版本是 {new}，另有一个表格页签「{past}」筛 {old}"], True


# ---------- 沟通：两个页签 · 一张卡 ----------

def talk_tabs(base):
    """旧版的「全部」「开着 · 按给谁」原地改，保留顺序、列和链接。先配分组和筛选再改名，断了重跑能认出中间态。"""
    tabs = views(base, TALK)
    names = [v["name"] for v in tabs]
    changed, out = False, []
    layout = [("开着", TALK_OPEN, TALK_GROUP, ("全部", "Grid", "表格")), ("关了", TALK_CLOSED, [], ("开着 · 按给谁",))]
    for i, (name, want, group, legacy) in enumerate(layout):
        v = next((v for v in tabs if v["name"] == name), None)
        if not v and i < len(tabs) and tabs[i]["name"] in legacy:
            v = tabs[i]
        if v and v["type"] == "grid":
            vid = v["id"]
            flt = get(base, vid, "filter", TALK) or {}
            if v["name"] == name and same(flt, want):
                continue
            current = get(base, vid, "group", TALK) or []
            old_filter = v["name"] == "开着 · 按给谁" and same(flt, TALK_OLD)
            custom_filter = flt.get("conditions") and not (same(flt, want) or old_filter)
            if custom_filter or current not in ([], TALK_GROUP):
                v = None  # 项目自己配的，不改
        else:
            v = None
        if not v:
            if name in names:
                out.append(f"⚠ 沟通表「{name}」已有自定义配置，没改，请在飞书核对筛选")
                continue
            vid = create(base, name, TALK)
            names.append(name)
            current, flt = [], {}
        if current != group:
            put(base, vid, "group", {"group_config": group}, TALK)
        if not same(flt, want):
            put(base, vid, "filter", want, TALK)
        if v and v["name"] != name:
            lark("+view-rename", "--base-token", base, "--table-id", TALK, "--view-id", vid, "--name", name)
            names[i] = name
        changed = True
    if changed and not out:
        out.append("+ 沟通表已分为「开着」「关了」两个页签")
    if names[:2] != ["开着", "关了"]:
        out.append("沟通表保留了自定义页签，请在飞书把「开着」「关了」依次拖到前两位")
    return out


def talk(base):
    """init 配沟通页签和总看板。页签和各张卡互不挡。"""
    try:
        out = talk_tabs(base)
    except (SystemExit, Exception) as e:
        out = [f"⚠ 沟通表页签没配完（{why(e)}）：再跑 init 会接着配；或手工把「开着」筛为状态不是关了、按给谁分组，「关了」只筛状态是关了"]
    return out + overview(base)


# ---------- 待办 ----------

def todo(base):
    """init 用。首个空白默认页签先改名，三个页签都最后写筛选。重跑时同名、筛选还空着的接着配。
    「未完成」像沟通「开着」那样按负责人分组（15.4.26）：同名、筛选对、还没分组的（15.4.22 配的）补上分组，分了别的组不动。"""
    try:
        tabs = views(base, TODO)
        names = [v["name"] for v in tabs]
        changed, out = [], []
        for name, condition in TODO_TABS.items():
            want = {"logic": "and", "conditions": [condition]}
            sort, group = (TODO_SORT, GROUP) if name == "未完成" else ([], [])
            v = next((v for v in tabs if v["name"] == name), None)
            if not v and name == "未完成" and tabs and names[0] in ("Grid", "表格", "全部"):
                v = tabs[0]
            current = grouped = []
            if v and v["type"] == "grid":
                vid = v["id"]
                flt = get(base, vid, "filter", TODO) or {}
                if v["name"] == name and same(flt, want):
                    if group and not get(base, vid, "group", TODO):
                        put(base, vid, "group", {"group_config": group}, TODO)
                        out.append(f"+ 待办表「{name}」改为按负责人分组")
                    continue
                current = get(base, vid, "sort", TODO) or []
                grouped = get(base, vid, "group", TODO) or []
                if flt.get("conditions") or current not in ([], sort) or grouped not in ([], group):
                    v = None
            else:
                v = None
            if not v:
                if name in names:
                    out.append(f"⚠ 待办表「{name}」已有自定义配置，没改，请在飞书核对筛选")
                    continue
                vid = create(base, name, TODO)
                names.append(name)
                current = grouped = []
            elif v["name"] != name:
                lark("+view-rename", "--base-token", base, "--table-id", TODO, "--view-id", vid, "--name", name)
                names[0] = name
            if current != sort:
                put(base, vid, "sort", {"sort_config": sort}, TODO)
            if grouped != group:
                put(base, vid, "group", {"group_config": group}, TODO)
            put(base, vid, "filter", want, TODO)
            changed.append(name)
        if changed:
            out.append(f"+ 待办表配好了页签「{'」「'.join(changed)}」")
        if names[:3] != list(TODO_TABS):
            out.append("待办表保留了原有页签，请在飞书把「未完成」「待确认」「已结束」依次拖到前三位")
        return out
    except (SystemExit, Exception) as e:
        return [f"⚠ 待办表页签没配完（{why(e)}）：再跑 init 会接着配。手工配时，「待确认」筛同名状态，「已结束」筛已完成、已取消，其余留在「未完成」按负责人分组、截止日期升序排"]


# ---------- 总看板 ----------

def blocks(base, did):
    out, tok = [], None
    while True:
        d = lark("+dashboard-block-list", "--base-token", base, "--dashboard-id", did, "--page-size", "100", *(["--page-token", tok] if tok else []))
        out += find(d, "items") or []
        tok = find(d, "page_token")
        if not find(d, "has_more") or not tok:
            return out


def overview_cards():
    """与版本无关的五张卡。提问属于未关闭沟通的一部分，待办两张按页签分开。"""
    def count(table, *conditions):
        items = [{"field_name": col, "operator": op, **({"value": [value]} if value is not None else {})}
                 for col, op, value in conditions]
        return {"table_name": table, "count_all": True, "filter": {"conjunction": "and", "conditions": items}}

    return {
        "未关闭沟通": count(TALK, ("内容", "isNotEmpty", None), ("状态", "isNot", "关了")),
        "开着的提问": count(TALK, ("类型", "is", "提问"), ("状态", "isNot", "已回"), ("状态", "isNot", "关了")),
        "未完成待办": count(TODO, ("标题", "isNotEmpty", None), *(("状态", "isNot", s) for s in TODO_TABS["未完成"][2])),
        "待办待确认": count(TODO, ("状态", "is", "待确认")),
        "待调研": count("调研", ("状态", "is", "待调研")),
    }


def overview(base):
    """只给已有总看板补缺卡。同名的保留项目自己的筛选、布局，收版本也不动。"""
    try:
        did = next((x.get("dashboard_id") for x in find(lark("+dashboard-list", "--base-token", base), "items") or [] if x.get("name") == DASH), None)
        if not did:
            return [f"没有叫「{DASH}」的仪表盘，沟通、待办和调研卡没加（要就在飞书建一个再跑 init）"]
        have = {b.get("name") for b in blocks(base, did)}
    except (SystemExit, Exception) as e:
        return [f"⚠ 总看板没读到（{why(e)}），没有加卡，稍后重跑 init"]
    added, out = [], []
    for name, config in overview_cards().items():
        if name in have:
            continue
        try:
            lark("+dashboard-block-create", "--base-token", base, "--dashboard-id", did, "--name", name,
                 "--type", "statistics", "--data-config", js(config))
            added.append(name)
        except (SystemExit, Exception) as e:
            out.append(f"⚠ 总看板的「{name}」卡没加上（{why(e)}），重跑 init 会补缺的卡")
    return ([f"+ 总看板加了{'、'.join(added)}"] if added else []) + out


def swap(flt, old, new):
    flt = json.loads(js(flt or {}))
    for c in flt.get("conditions") or []:
        if c.get("field_name") == TEST_COL and isinstance(c.get("value"), list):
            c["value"] = [new if x == old else x for x in c["value"]]
    return flt


def option(base, table, name):
    """「<table>」所属版本补选项 name：v1 读出带 id 的原有选项，原样带回再加一个（真跑过；v3 照名字追加也不丢值，改名才丢）。返回说的话。"""
    f = find(lark("+field-get", "--base-token", base, "--table-id", table, "--field-id", TEST_COL), "field") or {}
    if name in [o.get("name") for o in f.get("options") or []]:
        return []
    tid = next((t["id"] for t in find(lark("+table-list", "--base-token", base), "tables") or [] if t.get("name") == table), None) or die(f"没有表「{table}」")
    path = f"/open-apis/bitable/v1/apps/{base}/tables/{tid}/fields"
    rows, tok = [], None
    while True:
        d = api("GET", path, {"page_size": 100, **({"page_token": tok} if tok else {})})
        rows += d.get("items") or []
        tok = d.get("page_token")
        if not d.get("has_more") or not tok:
            break
    v1 = next((x for x in rows if x.get("field_name") == TEST_COL), None) or die(f"「{table}」没有「{TEST_COL}」列")
    opts = (v1.get("property") or {}).get("options") or []
    if v1.get("type") not in (3, 4) or not all(o.get("id") for o in opts):
        die(f"「{table}」「{TEST_COL}」不是单选或选项读不到 id，不敢补")
    api("PUT", f"{path}/{v1['field_id']}", body={"field_name": TEST_COL, "type": v1["type"],
                                                "property": {**(v1.get("property") or {}), "options": opts + [{"name": name}]}})
    now = next((x for x in api("GET", path, {"page_size": 100}).get("items") or [] if x.get("field_id") == v1["field_id"]), {})
    got = [(o.get("id"), o.get("name")) for o in (now.get("property") or {}).get("options") or []]
    if not all((o["id"], o["name"]) in got for o in opts) or name not in [n for _, n in got]:
        die(f"补完读回不对：{got}")
    return [f"+ {table}「{TEST_COL}」补了选项「{name}」"]


def cards(base, old, new):
    """「本版 <old> …」的卡换到 new；上回没换完落下的（标题「本版 <某号> …」、所属版本正好筛 <某号>）一起换，别的「本版 …」卡不动。"""
    out, done, pre, now, lag = [], [], [], CARD.format(new), []
    tail = lambda: f"（其中 {len(lag)} 张是上回落在 {' · '.join(sorted(set(lag)))} 的）" if lag else ""
    try:
        did = next((x.get("dashboard_id") for x in find(lark("+dashboard-list", "--base-token", base), "items") or [] if x.get("name") == DASH), None)
        if not did:
            return []
        bl = blocks(base, did)
        names = {b.get("name") for b in bl}
        todo = []
        for b in bl:
            n = b.get("name") or ""
            p = n.split(" ", 2)
            src = old if n.startswith(CARD.format(old)) else p[1] if len(p) == 3 and p[0] == "本版" and p[1] and p[2] and p[1] != new else None
            if not (src or n.startswith(now)):
                continue
            full = find(lark("+dashboard-block-get", "--base-token", base, "--dashboard-id", did, "--block-id", b["block_id"]), "block") or {}
            dc = full.get("data_config") or {}
            if src and src != old and [c.get("value") for c in (dc.get("filter") or {}).get("conditions") or [] if c.get("field_name") == TEST_COL] != [[src]]:
                continue  # 标题像、所属版本没正好筛那个号：人自己建的，不动
            flt = swap(dc.get("filter"), src or old, new)
            nm = now + n[len(CARD.format(src)):] if src else n
            if flt != (dc.get("filter") or {}) or nm != n:
                todo.append((b["block_id"], n, dc.get("table_name"), flt if flt != (dc.get("filter") or {}) else None, nm if nm != n else None, src))
        bad = set()
        for t in sorted({t for _, _, t, f, _, _ in todo if f}):
            try:
                pre += option(base, t, new)
            except (SystemExit, Exception) as e:
                bad.add(t)
                out.append(f"⚠ {t}「{TEST_COL}」没补上选项「{new}」（{why(e)}）：在飞书界面给它加个选项「{new}」，再收一次换总看板的卡")
        for bid, n, t, flt, nm, src in todo:
            if flt and t in bad:
                continue
            if nm and nm in names:
                out.append(f"⚠ 总看板已有一张「{nm}」，「{n}」没换：删掉多的那张再收一次")
                continue
            if flt:  # 先换筛选再改名：断在中间，重跑照名字和筛选认得出
                lark("+dashboard-block-update", "--base-token", base, "--dashboard-id", did, "--block-id", bid, "--data-config", js({"filter": flt}))
            if nm:
                lark("+dashboard-block-update", "--base-token", base, "--dashboard-id", did, "--block-id", bid, "--name", nm)
            done.append(nm or n)
            lag += [src] if src and src != old else []
        return pre + ([f"总看板 {len(done)} 张卡换到 {new}（标题和所属版本的筛选）：{' · '.join(done)}{tail()}"] if done else []) + out
    except (SystemExit, Exception) as e:
        return pre + ([f"总看板 {len(done)} 张卡换到 {new}：{' · '.join(done)}{tail()}"] if done else []) + out + [
            f"⚠ 总看板的卡没换完（{why(e)}）：再收一次会接着换；或手工改成这样：本版那排卡都叫「{now}…」、所属版本筛 {new}"]


def switch(base, old, new):
    """收版本用：「本版 <old> 看板 / 清单」原地改指 new 并改名，原来的「后续 <new>」页签对调成「往期 <old>」（没有就新建），
    总看板「本版 <old> …」的卡换成 new。不删页签；每一步照现场「名字 + 筛选指谁」认，断了重跑接着走；已是终态 → []。
    页签没认准（表不按版本号起页签、两个本版页签缺一个、新旧同名的都在）：卡也不动，只回那一句。"""
    if not old or not new or old == new:
        return []
    t, go = tabs(base, old, new)
    return t + cards(base, old, new) if go else t
