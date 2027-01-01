"""开工一屏和项目助理共用的本版、身份、归属判断。"""
import re
import subprocess

from needs_schema import STATUS_COL
from records_common import die

TOOK = re.compile(r"(?:发现|Bug与优化|bug)\s*[#＃]\s*(\d+)", re.I)  # 需求「来源」接走的 bug，按数字认前导零


def one(v):
    """单选读出来是名字数组（空是 [] 或 null）：取那个名字。"""
    return v[0] if isinstance(v, list) and v else v if isinstance(v, str) else ""


def folks(v):
    """人名列（单选 · 多选）→ 小写的名字集合：表里是 Alex、配置是 alex 的也对得上。"""
    return {x.casefold() for x in (v if isinstance(v, list) else [v] if v else [])}


def author(s):
    """提出人：带 by 的取后面的名，末尾括号里的来源去掉（claude by matt（qa）· claude by matt（tester）→ matt），不带 by 的整格当人名；
    不分大小写。认不出的（「计划协调 AI」）谁也对不上。"""
    name = re.split(r"\s+by\s+", s or "", maxsplit=1, flags=re.I)[-1].strip()
    return re.sub(r"\s*[（(][^（）()]*[）)]$", "", name).strip().casefold()


def state(table, r):
    return one(r.get(STATUS_COL[table])) or {"沟通": "开着", "反馈": "新", "待办": "待办"}.get(table, "")  # 人在表里直接加的沟通 · 反馈没填状态


def inbox(r, k):
    """给 k 的沟通：给他或给所有人（给谁空着）的开着的，加他提的已回的。"""
    if one(r.get("类型")) == "待办":
        return False  # 旧待办另列迁移提示，不按「已回」自动关
    st, to = state("沟通", r), folks(r.get("给谁"))
    return st == "开着" and (not to or k in to) or st == "已回" and author(r.get("提出人")) == k


def person(owners, who):
    """--owner 的名 → [owners] 里的写法（不分大小写）；不认识的拒，免得静悄悄出空表。"""
    names = {o.casefold(): o for o in owners}
    if owners and who.casefold() not in names:
        die(f"不认识 {who}（[owners] 里有：{' · '.join(owners)}）")
    return names.get(who.casefold(), who)


def me(people, hint=""):
    """认「我」：git 的 user.name / user.email 对 [people]（不分大小写），返回 [owners] 里的那个名。hint：收 --owner 的动作补一句。"""
    ids = {subprocess.run(["git", "config", k], capture_output=True, text=True).stdout.strip().casefold() for k in ("user.name", "user.email")} - {""}
    hit = [who for who, alias in people.items() if ids & {x.casefold() for x in alias}]
    if not hit:
        die(f"认不出你是谁：在 [people] 加一行（<[owners] 里的名> = [\"<git 的 user.name 或 user.email>\"]）{hint}")
    if len(hit) > 1:
        die(f"git 的 user.name 和 user.email 认出了 {'、'.join(hit)} 几个人：改 [people] 让它只认一个{hint}")
    return hit[0]


def thisver(rows):
    """版本表里排期是本版的行用的版本名（去重、空的不算）：只该有一个。"""
    return list(dict.fromkeys(one(r.get("版本")) for r in rows if one(r.get("排期")) == "本版" and one(r.get("版本"))))
