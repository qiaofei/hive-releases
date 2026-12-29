"""收版本时，在团队文件夹或我的空间的「收版备份」下留一份带记录的整表副本。"""
import hashlib
import json

from lark_common import lark, token
from records_common import die

FOLDER = "收版备份"


def drive(*args):
    result = lark(*args, service="drive")
    data = result.get("data") if isinstance(result, dict) else None
    if not isinstance(data, dict):
        die(f"飞书没有返回 drive {args[0]} 的结果")
    return data


def files(folder):
    """列一层。我的空间根目录不带参数，子目录要翻页。"""
    args = ["--folder-token", folder, "--page-size", "200"] if folder else []
    page = ""
    seen = set()
    while True:
        more = ["--page-token", page] if page else []
        data = drive("files", "list", *args, *more)
        if not isinstance(data.get("files"), list):
            die("飞书没有返回备份目录的文件清单")
        yield from data["files"]
        if not data.get("has_more"):
            return
        page = data.get("next_page_token")
        if not page or page in seen:
            die("飞书没有返回备份目录的下一页")
        seen.add(page)


def existing(base, entries, name):
    """只认多维表格本身，跳过快捷方式。"""
    for f in entries:
        if f.get("type") == "bitable" and f.get("name") == name and f.get("token") != base:
            return f.get("token"), f.get("url")


def backup(base, folder_link, old, new, *, create=True):
    """返回（副本 token，链接）。已经开始换版时只找原副本，免得把中途状态当成收版前的状态。"""
    parent = token(folder_link, "folder") if folder_link else ""
    key = hashlib.sha256(json.dumps([base, old, new], ensure_ascii=False).encode()).hexdigest()[:12]
    name = f"{FOLDER} · {old[:24]} → {new[:24]} · {key}"

    def checked(copy_token, url):
        if not copy_token or copy_token == base or not url:
            die(f"飞书没有返回独立副本的标识和链接。请在{'团队文件夹' if parent else '我的空间'}查看「{name}」")
        return copy_token, url

    entries = list(files(parent))
    if copy := existing(base, entries, name):  # 升级前已备份在上一层，仍沿用那份
        return checked(*copy)
    folders = [f.get("token") for f in entries if f.get("type") == "folder" and f.get("name") == FOLDER]
    if len(folders) > 1:
        die(f"有多个「{FOLDER}」文件夹，请先把多余的改名")
    if folders:
        folder = folders[0]
    elif create:
        args = ["--folder-token", parent] if parent else []
        folder = drive("+create-folder", "--name", FOLDER, *args).get("folder_token")
    else:
        return None
    if not folder or folder == parent:
        die(f"飞书没有返回「{FOLDER}」子文件夹的标识")
    if folders and (copy := existing(base, files(folder), name)):
        return checked(*copy)
    if not create:
        return None
    data = drive("+copy", "--token", base, "--type", "bitable", "--name", name, "--folder-token", folder)
    if data.get("copied") is not True or data.get("source_file_token") != base:
        die(f"飞书没有确认已复制原表。请核对「{name}」")
    return checked(data.get("file_token"), data.get("url"))
