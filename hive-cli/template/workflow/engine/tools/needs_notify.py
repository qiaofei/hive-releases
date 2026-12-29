"""需求表的飞书提醒（15.4.27）：用多维表格自带的自动化，表里一有事飞书就发消息给那个人，不用等他开表或跑 mine。
needs-lark.py mine 认出「我」、打完一屏后调 notify(base, 我)：缺哪条建哪条、建好启用，回要打的话（list[str]），自己不打印、不退出、不抛。
每次只多一次 +workflow-list，什么都不缺回 []。

四条规则，按标题认，停用的也算有：人在表里停了就是不要，不再建、不启用。
- 「沟通提醒·给谁·<名>」：沟通表新加或改过、给谁里有 <名> 的，发给 <名>。
- 「待办提醒·负责人·<名>」：待办表负责人是 <名> 的，发给 <名>。
  这两条收件人是本机 lark-cli 登录的人，所以每人只给自己建。
- 「沟通提醒·已回」：沟通状态改成已回，发给这行的创建人（提问那人自己的 lark-cli 写的行）。
- 「待办提醒·待确认」：待办状态改成待确认，发给创建人。这两条全团队共用，谁先跑谁建。
<名> 是那一列的选项原名（照表里大小写），不分大小写对 [owners] 名。表不在（老项目没有待办表）、列不在、「我」不是那一列的选项：
跳过那条，不说。做不成（没登录、没 base:workflow 权限、没表的编辑权限）只回一行「没接上飞书提醒：…」，不挡 mine。
这次建了规则的，顺手把左边栏根上的提醒规则（含早先建在根上的）收进根上的「飞书提醒」文件夹，没有就建（15.4.29）：
团队人多，规则一人两条，堆在根上太长。人挪到别的文件夹的不动；收不成只多一行，规则照用。

JSON 形状 12-13 在真飞书副本上核过（lark-cli 1.0.100）：
- 一条规则里用 SwitchBranch 按人分，飞书报 switch branch: config error；多选列在分支条件里也不认 containsAny（触发条件里认）。所以一人一条。
- trigger 要带 trigger_control_list ["openAPIBatchUpdate"]：needs-lark 用 +record-batch-create / -update 写，不带这个不触发。
- 消息里引用格子写 $.t.<字段 id>（+field-list 拿）；trigger 的 table_name、field_name 写名字。
- +workflow-create 建好是停用的，要 +workflow-enable；输出里会有没转义的换行，照 strict=False 解析。auth status 不收 --as。
- 规则在左边栏是一个块，块 id 就是 workflow_id：+base-block-list 看 parent_id（根上是 null），+base-block-move --parent-id 挪进文件夹（12-14 正式表上挪过，挪完照旧启用）。
"""
import hashlib, json, os, re, subprocess, sys, time
from collections import namedtuple

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lark_common import cli_error, find, items, names, throttled
from needs_views import why

Rule = namedtuple("Rule", "title table col op value say head body")  # value 空着 = 个人的（认「我」那一列）；消息里 {列} 引用那一格
RULES = (
    Rule("沟通提醒·给谁·{}", "沟通", "给谁", "containsAny", None, "给你的沟通", "{编号} {类型}：{标题}", "提出人：{提出人}\n{内容}"),
    Rule("待办提醒·负责人·{}", "待办", "负责人", "is", None, "给你的待办", "{编号} 待办：{标题}",
         "提出人：{提出人}　截止：{截止日期}\n期望交付：{期望交付}\n{内容}"),
    Rule("沟通提醒·已回", "沟通", "状态", "is", "已回", "你提的沟通有回复", "{编号} 有回复：{标题}", "回复：{回复}"),
    Rule("待办提醒·待确认", "待办", "状态", "is", "待确认", "你派的待办等确认", "{编号} 等你确认：{标题}", "负责人：{负责人}\n交付结果：{交付结果}"),
)
CREATOR = {"value_type": "ref", "value": "$.t.recordCreatedUser"}
BUTTON = {"text": "打开这条", "btn_action": "openLink", "link": [{"value_type": "ref", "value": "$.t.recordLink"}]}
REF = re.compile(r"\{(.+?)\}")
FOLDER = "飞书提醒"  # 左边栏收规则的文件夹


def cli(*args, user=True, timeout=None):
    """跑 lark-cli（base 的命令带 --as user，auth status 不带）；失败 SystemExit 带 CLI 的错。"""
    if os.getenv("WF_NIGHT"):
        raise SystemExit("值班开发副本不直接访问飞书")
    r = subprocess.run(["lark-cli", *args, *(["--as", "user"] if user else [])], capture_output=True, text=True, timeout=timeout)
    try:
        out = json.loads(r.stdout, strict=False) if r.stdout.strip() else {}
    except ValueError:
        out = None
    if r.returncode or not isinstance(out, dict) or out.get("ok") is False:
        raise SystemExit(f"lark-cli {' '.join(args[:2])} 失败：{cli_error(r)}")
    return out


def login(*, timeout=None):
    """本机 lark-cli 登录的人：(open_id, 名)。"""
    u = (find(cli("auth", "status", user=False, timeout=timeout), "identities") or {}).get("user") or {}
    if not u.get("openId"):
        raise SystemExit("lark-cli 没登录用户身份（lark-cli auth login）")
    return u["openId"], u.get("userName") or ""


def option(f, name):
    """这一列的选项里有 name（不分大小写）就回选项原名。"""
    return next((o["name"] for o in f.get("options") or [] if str(o.get("name", "")).casefold() == name.casefold()), None)


def parts(s, ids):
    """「{编号} 待办：{标题}」→ 消息里的一串：字照写，{列} 换成引用那一格。"""
    return [{"value_type": "ref", "value": f"$.t.{ids[x]}"} if i % 2 else {"value_type": "text", "value": x}
            for i, x in enumerate(REF.split(s)) if i % 2 or x]


def build(r, title, name, receiver, ids):
    cond = {"field_name": r.col, "operator": r.op, "value": [{"value_type": "option", "value": {"name": name}}]}
    trig = ({"condition_list": [{"conjunction": "and", "conditions": [cond]}]} if r.value is None else
            {"field_watch_info": [cond], "condition_list": None})  # 个人的：新加或改成满足条件；共用的：状态改成这个值
    stamp = f"{hashlib.sha1(title.encode()).hexdigest()[:10]}-{time.time_ns() // 1_000_000}"
    return {"client_token": f"needs-notify-{stamp}", "title": title, "steps": [
        {"id": "t", "type": "ChangeRecordTrigger" if r.value is None else "SetRecordTrigger", "title": f"{r.table}「{r.col}」{'有' if r.value is None else '改成'} {name}",
         "next": "m", "data": {"table_name": r.table, "trigger_control_list": ["openAPIBatchUpdate"], **trig}},
        {"id": "m", "type": "LarkMessageAction", "title": "发消息", "next": None,
         "data": {"receiver": [receiver], "send_to_everyone": False, "title": parts(r.head, ids), "content": parts(r.body, ids), "btn_list": [BUTTON]}}]}


def wire(base, who, done):
    have = {str(x.get("title") or "").casefold() for x in find(cli("base", "+workflow-list", "--base-token", base), "items") or []}
    miss = [r for r in RULES if r.title.format(who).casefold() not in have]  # 个人那条的标题照选项原名，和 [owners] 名只差大小写
    if not miss:
        return
    tables, cols, me = set(names(cli("base", "+table-list", "--base-token", base))), {}, None
    for r in miss:
        if r.table not in tables:
            continue
        if r.table not in cols:
            cols[r.table] = {f["name"]: f for f in items(cli("base", "+field-list", "--base-token", base, "--table-id", r.table))}
        f = cols[r.table]
        name = option(f[r.col], r.value or who) if r.col in f else None
        if not name or any(c not in f for c in REF.findall(r.head + r.body)):
            continue
        if r.value is None and not me:
            me = login()
        title = r.title.format(name)
        receiver = {"value_type": "user", "value": {"id": me[0], "name": me[1] or who}} if r.value is None else CREATOR
        body = build(r, title, name, receiver, {c: f[c]["id"] for c in REF.findall(r.head + r.body)})
        wid = find(cli("base", "+workflow-create", "--base-token", base, "--json", json.dumps(body, ensure_ascii=False)), "workflow_id")
        if not wid:
            raise SystemExit(f"飞书没回「{title}」的 workflow_id：去多维表格「自动化」里看建上没有")
        try:
            cli("base", "+workflow-enable", "--base-token", base, "--workflow-id", wid)
        except SystemExit as e:
            raise SystemExit(f"「{title}」建了没启用，在多维表格「自动化」里把它打开（{why(e)}）")  # 不打开它就一直算停用的，不再碰
        done.append(r.say)


def ours(name):
    """左边栏的块名是不是这几条规则之一（个人的照标题头认）。"""
    return any(name == r.title if r.value else name.startswith(r.title.format("")) for r in RULES)


def tidy(base):
    """根上的提醒规则收进根上的「飞书提醒」文件夹，没有就建；人挪到别处的不动。"""
    bl = find(cli("base", "+base-block-list", "--base-token", base), "blocks") or []
    loose = [b for b in bl if b.get("type") == "workflow" and not b.get("parent_id") and ours(str(b.get("name") or ""))]
    if not loose:
        return
    home = next((b["id"] for b in bl if b.get("type") == "folder" and not b.get("parent_id") and b.get("name") == FOLDER), None)
    if not home:
        made = cli("base", "+base-block-create", "--base-token", base, "--type", "folder", "--name", FOLDER)
        home = (find(made, "block") or {}).get("id")
        if not home:
            raise SystemExit("飞书没回文件夹的 id")
    for b in loose:
        cli("base", "+base-block-move", "--base-token", base, "--block-id", b["id"], "--parent-id", home)


def notify(base, who):
    done, out = [], []
    try:
        wire(base, who, done)
    except (SystemExit, Exception) as e:
        out = [f"没接上飞书提醒：{why(e)}"]
        if done and throttled(e):
            return [f"已接上飞书提醒：{' · '.join(done)}（遇到限流，尚未整理目录）", *out]
    if done:
        try:
            tidy(base)
        except (SystemExit, Exception) as e:
            out.append(f"提醒规则没收进左边栏「{FOLDER}」文件夹，规则照用（{why(e)}）")
    return ([f"已接上飞书提醒：{' · '.join(done)}（在多维表格左边栏「{FOLDER}」里，不要就停用那条，不会再建回来）"] if done else []) + out
