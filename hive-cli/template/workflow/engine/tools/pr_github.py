"""Approver 的 GitHub 边界。只认本仓 origin，唯一的写操作是给指定提交发一次 Review。"""
import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from wf_delivery import repo_selector

FIELDS = """
  id number url title state isDraft author { login } viewerDidAuthor
  baseRefName baseRefOid headRefName headRefOid updatedAt
  mergeable mergeStateStatus reviewDecision isInMergeQueue autoMergeRequest { enabledAt }
  viewerLatestReview { id state commit { oid } }
  latestOpinionatedReviews(first:100) {
    totalCount nodes { id state author { login } commit { oid } }
  }
  reviewThreads(first:100) { totalCount nodes { id isResolved } }
  commits(last:1) { nodes { commit { oid statusCheckRollup { state } } } }
"""
QUERY = """
query($owner:String!, $name:String!%s) {
  viewer { id login }
  repository(owner:$owner, name:$name) { id nameWithOwner viewerPermission %s }
}
"""
IDENTITY = QUERY % ("", "")
ONE = QUERY % (", $number:Int!", "pullRequest(number:$number) {" + FIELDS + "}")
MANY = QUERY % (", $cursor:String", """pullRequests(states:OPEN,baseRefName:"main",first:20,after:$cursor,
    orderBy:{field:CREATED_AT,direction:ASC}) { pageInfo { hasNextPage endCursor } nodes {""" + FIELDS + "}}")
AUTHORS = QUERY % (", $number:Int!, $cursor:String", """pullRequest(number:$number) {
  headRefOid commits(first:50,after:$cursor) { totalCount pageInfo { hasNextPage endCursor }
    nodes { commit { authors(first:10) { totalCount nodes { user { id } } } committer { user { id } } } }
  }
}""")
# 项目助理默认只列点名给本人的：请他审（含他所在的 team，CODEOWNERS 自动请的也算）、他审过的、指派给他的。team 由 GitHub 搜索自己算。
NAMED = {"asked": "review-requested:@me", "reviewed": "reviewed-by:@me", "assigned": "assignee:@me"}
MINE = "query(%s) { viewer { login } %s }" % (
    ", ".join(f"${k}:String!" for k in NAMED),
    " ".join(f"{k}: search(query:${k}, type:ISSUE, first:100) {{ issueCount nodes {{ ... on PullRequest {{ number }} }} }}"
             for k in NAMED))
STATES = {"approve": "APPROVED", "request_changes": "CHANGES_REQUESTED", "comment": "COMMENTED"}


class Rejected(Exception):
    """GitHub 明确拒绝，区别于丢回执。"""


def digest(obj):
    return hashlib.sha256(json.dumps(obj, sort_keys=True).encode()).hexdigest()[:24]


def call(*args, data=None):
    result = subprocess.run(args, text=True, capture_output=True, timeout=60, check=False,
                            input=json.dumps(data) if data is not None else None)
    if result.returncode:
        if "POST" in args and re.search(r"\(HTTP (?:400|401|403|404|422)\)", result.stderr):
            raise Rejected(result.stderr.strip()[:300])
        raise SystemExit(f"{args[0]} 查询或提交失败，核对登录、权限和网络。{result.stderr.strip()[:300]}")
    return result.stdout.strip()


def api(host, path, *args, data=None):
    return json.loads(call("gh", "api", "--hostname", host, path, *args, data=data))


def source():
    origin = repo_selector(call("git", "remote", "get-url", "origin"))
    if not re.fullmatch(r"[a-zA-Z0-9.-]+(?::\d+)?/[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+", origin):
        raise SystemExit("origin 不是可核实的 GitHub 仓库")
    return origin.lower().split("/")


def number(value):
    if not value:
        return None
    host, owner, name = source()
    url = f"https://{host}/{owner}/{name}/pull/"
    raw = value.lower().rstrip("/").removeprefix(url).removeprefix("#")
    if not re.fullmatch("[1-9][0-9]*", raw):
        raise SystemExit("只接受当前 origin 的 PR 号或链接")
    return int(raw)


def fetch(number=None, *, identity_only=False):
    host, owner, name = source()
    params = dict(owner=owner, name=name)
    if number and not identity_only:
        params["number"] = number
    query = IDENTITY if identity_only else ONE if number else MANY
    binding, result = None, {}
    while True:
        response = api(host, "graphql", "--input", "-", data=dict(query=query, variables=params))
        if response.get("errors") or not response.get("data"):
            raise SystemExit("GitHub 读取不完整，不能视为没有待审批的 PR")
        data = response["data"]
        repo, actor = data["repository"], data["viewer"]
        if not repo or repo["nameWithOwner"].lower() != f"{owner}/{name}" or not actor["id"] or not repo["id"]:
            raise SystemExit("GitHub 仓库或登录身份无法核实")
        identity = dict(host=host, repo=repo["nameWithOwner"], repository=repo["id"], actor=actor,
                        permission=repo["viewerPermission"])
        if binding and identity != binding:
            raise SystemExit("分页中账号、仓库或权限已变，重新扫描")
        binding = identity
        if identity_only:
            return binding, {}
        page = None if number else repo["pullRequests"]
        for pr in ([repo["pullRequest"]] if number else page["nodes"]):
            if not pr or pr["baseRefName"] != "main" or pr["state"] != "OPEN" or (number and pr["number"] != number):
                raise SystemExit("只处理当前仓库向 main 提交、仍开放的 PR")
            result[pr["number"]] = snapshot(identity, pr)
        if number or not page["pageInfo"]["hasNextPage"]:
            return binding, result
        cursor = page["pageInfo"]["endCursor"]
        if not cursor or cursor == params.get("cursor"):
            raise SystemExit("GitHub 分页不完整，请重新扫描")
        params["cursor"] = cursor


def named(binding):
    """点名给当前账号、仍开着、向 main 的 PR 号。读不全就报错，不把空当成没有。"""
    host, owner, name = source()
    scope = f"repo:{owner}/{name} is:pr is:open base:main "
    response = api(host, "graphql", "--input", "-",
                   data=dict(query=MINE, variables={k: scope + q for k, q in NAMED.items()}))
    data = response.get("data") or {}
    if response.get("errors") or (data.get("viewer") or {}).get("login") != binding["actor"]["login"]:
        raise SystemExit("点名给你的 PR 没读全或账号已变")
    numbers = set()
    for key in NAMED:
        found = data.get(key) or {}
        nodes = [n for n in found.get("nodes") or () if n]
        if found.get("issueCount") != len(nodes):
            raise SystemExit("点名给你的 PR 没读全")
        numbers.update(n["number"] for n in nodes)
    return numbers


def snapshot(identity, pr):
    base, head = pr["baseRefOid"], pr["headRefOid"]
    commit = pr["commits"]["nodes"][-1]["commit"]
    if not all(re.fullmatch("[0-9a-f]{40}", ref or "") for ref in (base, head)) or commit["oid"] != head:
        raise SystemExit(f"#{pr['number']} 提交或检查版本无法核实")
    latest = pr["latestOpinionatedReviews"]
    threads = pr["reviewThreads"]
    login = identity["actor"]["login"]
    mine = next((r for r in latest["nodes"] if (r["author"] or {}).get("login") == login), None)
    other_block = any(r["state"] == "CHANGES_REQUESTED" and r != mine for r in latest["nodes"])
    missing = any(c["totalCount"] != len(c["nodes"]) for c in (latest, threads))
    checks = (commit["statusCheckRollup"] or {}).get("state")
    return dict(**identity, number=pr["number"], url=pr["url"], title=pr["title"],
                author=(pr["author"] or {}).get("login"), own=pr["viewerDidAuthor"], draft=pr["isDraft"],
                target="main", base=base, head=head, branch=pr["headRefName"], checks=checks,
                mergeable=pr["mergeable"], mergeState=pr["mergeStateStatus"], decision=pr["reviewDecision"],
                auto=pr["autoMergeRequest"] is not None or pr["isInMergeQueue"],
                unresolved=sum(not t["isResolved"] for t in threads["nodes"]), incomplete=missing,
                pending=(pr["viewerLatestReview"] or {}).get("state") == "PENDING", mine=mine,
                other_block=other_block, rev=digest([identity, pr]))


def check_authors(item):
    """他人开 PR 也可能带了本人提交。只在写入前分页核对，避免批量扫描读整仓提交。"""
    owner, name = item["repo"].lower().split("/")
    params = dict(owner=owner, name=name, number=item["number"])
    count = 0
    while True:
        result = api(item["host"], "graphql", "--input", "-", data=dict(query=AUTHORS, variables=params))
        if result.get("errors"):
            raise SystemExit("提交人查询不完整")
        data = result["data"]
        repo = data["repository"]
        pr = repo["pullRequest"]
        if (data["viewer"] != item["actor"] or repo["id"] != item["repository"]
                or pr["headRefOid"] != item["head"]):
            raise SystemExit("核对提交人时仓库、账号或版本已变")
        commits = pr["commits"]
        count += len(commits["nodes"])
        for entry in commits["nodes"]:
            commit = entry["commit"]
            authors = commit["authors"]
            if not authors["nodes"] or authors["totalCount"] != len(authors["nodes"]):
                raise SystemExit("共同作者未读全，交人核实")
            for party in [*authors["nodes"], commit["committer"]]:
                if not party or not (party["user"] or {}).get("id"):
                    raise SystemExit("提交人或作者身份不明，交人核实")
                if party["user"]["id"] == item["actor"]["id"]:
                    raise SystemExit("含本人提交，交其他人独立审批")
        if not commits["pageInfo"]["hasNextPage"]:
            if not count or count != commits["totalCount"]:
                raise SystemExit("提交列表未读全，交人核实")
            return
        cursor = commits["pageInfo"]["endCursor"]
        if not cursor or cursor == params.get("cursor"):
            raise SystemExit("提交人查询不完整")
        params["cursor"] = cursor


def endpoint(item):
    return f"repos/{item['repo']}/pulls/{item['number']}/reviews"


def post(item, action, report, marker):
    body = dict(commit_id=item["head"], body=report["body"].strip() + "\n\n" + marker, event=action.upper())
    if report.get("comments"):
        body["comments"] = report["comments"]
    return api(item["host"], endpoint(item), "--method", "POST", "--input", "-", data=body)


def receipt(item, request):
    """即使写请求超时也只查回执。账号、提交、结论和随机标记都必须吻合。"""
    pages = api(item["host"], endpoint(item) + "?per_page=100", "--paginate", "--slurp")
    for page in pages:
        for review in page:
            if ((review["user"] or {}).get("node_id") == item["actor"]["id"]
                    and review["commit_id"] == item["head"] and review["state"] == STATES[request["action"]]
                    and (review["body"] or "").rstrip().endswith(request["marker"])):
                return dict(id=review["id"], url=review["html_url"], at=review["submitted_at"])
    raise SystemExit("审批回执尚未核实，保留在途记录。只用 reconcile 读回，不重复提交")
