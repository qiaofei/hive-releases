"""Read workflow reports and reset a shared report for a new handoff."""

import contextlib
import fnmatch
import os
import re
from tools.task_docs import queue, regular_path, replace_bytes

STATUS = re.compile(r"\Astatus:[ \t]*(working|done|need_human|stuck)[ \t]*(?=\r?\n|\Z)")


def read_text(path):
    try:
        return path.read_text(errors="replace")
    except FileNotFoundError:
        return ""


def goal_reference(prd, rows=None):
    """任一演练标志都阻止普通交付。点名开工仍须验证完整原稿。"""
    if rows is None:
        rows = queue(prd.parent.parent / "queue.md")
    return prd.parent.name in rows.trials or goal_text(read_text(prd))


def goal_text(text):
    return ("## 本机版本草案（未授权）" in text
            or bool(re.match(r"#\s*本地目标演练", text.lstrip("\ufeff \n\t"))))


def section(text, title):
    """同名节都要看，避免前一节的「无」把后面的决定盖住。"""
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S)
    # 待决问题宁可多核一次，签字只读标题完全相符的底线节。
    header = r"^ {0,3}##[ \t]+" + re.escape(title) + r"[ \t]*$"
    if title == "要你定什么":
        header = r"^ {0,3}#{1,6}[ \t]+(?:\*\*)?要你定什么(?:\*\*)?[ \t？?：:]*"
    parts = re.findall(header + r"(.*?)(?=^ {0,3}##[ \t]|\Z)", text, re.M | re.S)
    return "\n".join(s for part in parts if (s := part.strip()) and not re.fullmatch(r"<[^>]*>|(?:[-*] +)?无[。.！]?", s))


def report_status(body):
    match = STATUS.match(body)
    if not match:
        return "invalid"
    if match[1] != "done":
        return match[1]
    if section(body, "要你定什么"):
        return "need_human"
    if not body.partition("\n")[2].strip() or ("## 做成了什么" in body and not section(body, "做成了什么")):
        return "invalid"
    return "done"


def asked_notice(body, name):
    """首行写了 done、「要你定什么」却不是「无」：停下等人，说清两种回法。"""
    if (match := STATUS.match(body)) and match[1] == "done":
        return (f"报告首行写了 done，但「要你定什么」不是「无」，所以停下等你。真要你定的，wf start {name} <你的决定>；"
                f"只是提醒、不用你定的，wf start {name} 不用定，挪进正文（会话会把它挪进正文、这一节写「无」再交）")
    return ""


def report_changed(work, expected):
    if read_text(regular_path(work / "report.md")) != expected:
        return "交付期间报告变了，先核对最新决定和验证结果，再按任务短名续上"


def retry_report(status, dirty, hello):
    if dirty:
        return f"report 写了 done，但副本里有没提交的改动：\n{dirty}\n提交（或删掉不该有的）。"
    if status == "invalid":
        return hello + "请补正报告，首行单独写 status: <状态>（working、done、need_human 或 stuck）。做完要写实际结果和证据，保留已验证的实现。"
    return hello + "（上一轮会话退了，任务还没交。）"


def covers(path, file):
    return path == file or (path.endswith("/") and file.startswith(path))


# 一行一个签字：行首反引号路径（唯一被授权的），可带一段或几段「· 说明」（路径后也可用冒号起头），
# 末尾「· 已签」或「已签」，「已签」后可跟一个写谁签、何时的括注。括注外再有字、括注带反引号都不认。
SIGN = re.compile(r"(?:[-*+] +)?`([^`]+)`(?:\s*[·：:]\s*(.+?)\s*·|\s*·)?\s*(\*\*)?已签(?(3)\*\*)[。.]?"
                  r"(?:\s*[（(]([^（）()]*)[）)])?[。.]?")
NEGATE = re.compile(r"[已未待撤拒不]签|已撤[销回]|撤[销回](?:签字|授权)|作废")  # 说明段：照 15.14.6，「取消按钮」「拒写」这类照认
NOTE_NEGATE = re.compile(r"撤|[未不待]签|拒|作废|失效|取消|`")  # 括注只写谁签、何时，从严
EXAMPLE = "- `data/x.txt` · 改什么 · 已签（Felix，12-03）"


def sign_line(line):
    """一行签字认下的路径；认不下返回空。说明里引用的文件只当说明；括号外有一段以反引号路径起头的（像在列另一个路径），整行不认。"""
    m = SIGN.fullmatch(line.strip())
    if not m or NEGATE.search(m[2] or "") or NOTE_NEGATE.search(m[4] or ""):
        return ""
    bare = re.sub(r"[（(][^（）()]*[）)]", "", m[2] or "")
    return "" if re.search(r"(?:^|[，,、；;·])\s*`", bare) else m[1]


def _sign_lines(prd):
    text = re.sub(r"^[ \t]*(`{3,}|~{3,}).*?(?:^[ \t]*\1[ \t]*$|\Z)", "", read_text(prd), flags=re.M | re.S)
    text = re.sub(r"^(?:    | {0,3}\t).*", "", text, flags=re.M)  # 缩进代码块
    return [(line, sign_line(line)) for line in section(text, "底线").splitlines()]


def signed(prd):
    """只认行首路径与行尾独立签字。说明中引用的文件、示例和有冲突的授权不算。"""
    allowed, unclear = [], set()
    for line, path in _sign_lines(prd):
        if path:
            allowed.append(path)
        else:
            unclear.update(re.findall(r"`([^`]+)`", line))
    return [path for path in allowed if not any(covers(path, f) or covers(f, path) for f in unclear)]


def unsigned_notice(bad, prd):
    """底线停下时分清没签和写了已签却认不下的行，后者贴原行和一个正确写法。"""
    odd = [line.strip() for line, path in _sign_lines(prd) if not path and "已签" in line
           and any(covers(f, b) or covers(b, f) for f in re.findall(r"`([^`]+)`", line) for b in bad)]
    text = f"改了底线路径而 PRD 没签：{', '.join(bad)}"
    if odd:
        text += (f"。PRD 底线里这几行写了已签但格式不认：{' ｜ '.join(odd)}。一行签一个路径，照这样写：{EXAMPLE}"
                 "（括注只写谁签、何时，不带反引号和撤、未签、作废这类字）")
    return text


def unsigned(changed, redlines, prd, initial):
    """底线配置可用 glob，签字只认原路径或明确签的目录。途中撤签生效，新增授权留到人续跑。"""
    allowed = set(signed(prd)).intersection(initial)
    patterns = [p for g in redlines for p in (g, g[3:] if g.startswith("**/") else g)]
    return [f for f in changed if any(fnmatch.fnmatch(f, p) or fnmatch.fnmatch(f, p.rstrip("/") + "/*") for p in patterns)
            and not any(covers(path, f) for path in allowed)]


def oneline(text, limit=600):
    text = " ".join(text.split())
    if len(text) > limit:
        text = text[:text.rfind("。", 0, limit) + 1 or limit] + "……见报告"
    return text.rstrip("。")


TRIAL_STOP = "演练已停止，不可续跑。"


def trial_text(text):
    """只处理展示副本。报告正文也可能引用旧版给出的续跑指令。"""
    return re.sub(r"\bwf\s+start\b", "〔演练不可续跑，旧指令已失效〕", text)


def task_message(st, *, trial=False):
    said = st.get("said") or ""
    if not (trial or "goal_local" in st or "goal_candidate" in st):
        return said
    # 旧版把普通任务的两种回法追加在问题和报告路径后。保留原问题，不改历史记录。
    body, hint, _ = said.partition("\n报告首行写了 done，但「要你定什么」")
    if hint or body.startswith("要你回一句："):
        body = TRIAL_STOP + body.replace("要你回一句：", "要你定：", 1)
    return trial_text(body)


def task_notice(name, work, *, handback=None, logs, cards, ask):
    """本人退回优先指向原报告。首行写了 done 却有待定的，另起一行说清怎么回。"""
    if handback is not None and (handback / "report.md").is_file():
        work = handback
    path = work / "report.md"
    paths = {"WF_LOGS": logs, "WF_DOCS": work, "WF_CARDS": cards}
    if handback is not None:
        return (TRIAL_STOP if ask else "") + trial_text(report_notice(path, False, paths))
    hint = asked_notice(read_text(path), name) if ask else ""
    return report_notice(path, ask, paths) + (f"\n{hint}。" if hint else "")


def report_notice(path, ask, paths):
    body = re.sub(r"<!--.*?-->", "", read_text(path), flags=re.S)
    want = section(body, "要你定什么")
    look = [line.rstrip("。.") for line in re.findall(r"^[\s>*-]*❗\s*(.+?)\s*$", body, re.M) if line not in want]
    notice = ""
    if want or ask:
        notice += f"{'要你回一句' if ask else '要你定'}：{oneline(want) if want else '见报告「要你定什么」'}。"
    if look:
        notice += f"要你看：{oneline('。'.join(look), 800)}。"
    if path.is_file():
        notice += f"报告：{path}"
    return re.sub(r"\$\{?(WF_LOGS|WF_DOCS|WF_CARDS)\}?", lambda match: str(paths[match[1]]), notice)


def reopen(report):
    body = read_text(regular_path(report))
    if (match := STATUS.match(body)) and match[1] != "working":
        replace_bytes(report, (body[:match.start(1)] + "working" + body[match.end(1):]).encode())


def stirred(dirs, since):
    todo = [str(d) for d in dirs]
    while todo:
        with contextlib.suppress(OSError), os.scandir(todo.pop()) as it:
            for e in it:
                with contextlib.suppress(OSError):
                    if e.is_dir(follow_symlinks=False):
                        e.name == ".git" or todo.append(e.path)
                    elif e.stat(follow_symlinks=False).st_mtime > since:
                        return True
    return False
