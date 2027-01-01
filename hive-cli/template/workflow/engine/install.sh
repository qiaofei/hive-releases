#!/usr/bin/env bash
# install.sh [--downgrade] <项目目录>：把主导会话版装进项目，也用来升级；项目里装的比这份模板新就不装（明写 --downgrade 才倒装）。wf · README.md · manual.html · team.md · pm-delivery.md · test-checklist.md 照拷；cards/ templates/ tools/ 同名的覆盖、项目自加的留着；
# skills/hive · skills/wf（旧入口，转去 hive）· skills/qa-inc 拷进项目 .claude/skills/ 和 .agents/skills/（照拷）；团队 skill（模板仓 template/skills/<名>/，流程外、只能手动叫）整目录拷进这两处的 <名>/、各带一个记号文件，带记号的升级时整个换掉、模板里没有了的删掉，项目自己的同名 skill（没记号）不碰；.gitignore 没有 workflow/config.local.toml 那行的补上（还留着 13.1 前旧草稿 workflow/proposals/ 的，也补它那行、提醒导入后可删）；workflow/config.toml · samples/README.md 缺少才拷，首装根据原件补项目知识库。只做这些固定的事：不提交、不改 CLAUDE.md / AGENTS.md，要看项目才定得了的（config.toml · env.md · domain.md · design.md · [owners] · [test] · 入口段 · 提交）都留给装完打 /hive 配环境；升级的再印 MIGRATIONS.md 里中间几版的节，[test] 配了表的核一次表，隔离安装可用 WF_SKIP_TABLE_INIT=1 跳过。
set -euo pipefail
here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd -P)"
if [ "${1:-}" = "--managed" ]; then
  shift
  option=""
  if [ "${1:-}" = "--preview" ]; then option=--preview; shift; fi
  [ "$#" -eq 1 ] || { echo "用法 install.sh --managed [--preview] <项目目录>" >&2; exit 2; }
  cd "$1"
  exec python3 -IB "$here/../../../pilot/hive-cli/onboarding.py" --managed $option
fi
down=""; [ "${1:-}" != "--downgrade" ] || { down=1; shift; }
[ $# -eq 1 ] || { echo "用法: install.sh [--downgrade] <项目目录>" >&2; exit 2; }
root="$(cd "$1" && pwd -P)"
git -C "$root" rev-parse --git-dir >/dev/null 2>&1 || { echo "✗ $root 不是 git 仓" >&2; exit 2; }
[ "$(cd "$(git -C "$root" rev-parse --show-toplevel)" && pwd -P)" = "$root" ] || { echo "✗ 要装在仓根（wf 认仓根下的 workflow/config.toml）：$root 不是" >&2; exit 2; }
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || { echo "✗ wf 要 python3 ≥ 3.11" >&2; exit 2; }
if [ -e "$root/workflow/hive-runtime.toml" ] || [ -L "$root/workflow/hive-runtime.toml" ] ||
   { [ -f "$root/workflow/engine/wf" ] && grep -q '^# Hive managed entry v1\.' "$root/workflow/engine/wf"; }; then
  echo "项目已接入共享引擎，不能用仓内安装覆盖入口。请运行 workflow/engine/wf runtime status。" >&2
  exit 2
fi
dst="$root/workflow/engine"
[ "$(cd "$dst" 2>/dev/null && pwd -P)" != "$here" ] || { echo "✗ $dst 就是这份模板（软链？），不用装" >&2; exit 2; }
if [ -e "$dst/gen.py" ] || [ -d "$dst/tools/wfteam" ] || [ -d "$root/workflow/lead" ]; then
  echo "✗ 项目里还有 8.x（workflow/engine/gen.py）或 9.x（workflow/lead/）的引擎：先照模板仓 MIGRATIONS.md 10.0.0 · 10.1.0 删干净再装，别在旧的上面覆盖" >&2; exit 2
fi
ver="$(cat "$here/../../../VERSION" 2>/dev/null || echo '?')"
was="$(awk '{print $1; exit}' "$dst/VERSION" 2>/dev/null || true)"   # 升级前装的是哪一版：装完印中间几版的升级说明
older="$(python3 -c 'import re, sys
v = lambda s: tuple(map(int, s.split("."))) if re.fullmatch(r"\d+\.\d+\.\d+", s) else None
old, new = map(v, sys.argv[1:])
print("1" if old and new and old > new else "")' "$was" "$ver")"   # 两个版本号都认得出、项目里的更新才算倒装
if [ -n "$older" ] && [ -z "$down" ]; then   # 一样东西都还没拷：倒装会把引擎、卡片、工具和两份技能盖成旧版，末尾才印一句「版本没升」，人看不到
  echo "✗ 项目里装的是 ${was}，这份模板是 ${ver}，比它旧：装下去会把引擎、卡片、工具和两份技能都盖成旧版。多半是模板仓没更新、或者切在一条旧分支上，先核对；确实要倒装（回滚）就写成 install.sh --downgrade <项目目录>" >&2; exit 2
fi
mkdir -p "$dst/cards" "$dst/templates" "$dst/tools"
cp "$here/wf" "$here/wf_files.py" "$here/wf_ai.py" "$here/wf_check.py" "$here/wf_delivery.py" "$here/wf_baseline.py" "$here/config.toml" "$dst/" && chmod +x "$dst/wf"
cp "$here"/cards/*.md "$dst/cards/" && cp "$here"/templates/*.md "$dst/templates/" && cp "$here/README.md" "$here/manual.html" "$here/team.md" "$here/pm-delivery.md" "$here/test-checklist.md" "$dst/"
rm -f "$dst/cards/brief-writer.md" "$dst/templates/proposal.md" "$dst/templates/brief.md" "$dst/templates/spec/"{api,backend,data,frontend}.md
rm -f "$dst/tools/"{test_exam,test_prep,test_audit,test_inventory}.py "$dst/tools/test-audit.md"   # 没过门槛的试点工具已撤出，升级时清掉旧版残留
old_pr_card="$dst/cards/pr-review.md"
# 14.3.0 至 15.1.1 分发过同一份原卡。按原文的 cksum 和字节数认，保留项目自写的同名卡。
if [ -f "$old_pr_card" ] && [ "$(tr -d '\r' < "$old_pr_card" | cksum)" = "2051425187 1739" ]; then
  rm -f "$old_pr_card"
fi
# 15.14.0 至 15.14.2 的助理主管卡。只移除模板原版，保留项目同名卡和软链接。
old_support_card="$dst/cards/support-lead.md"
if [ -f "$old_support_card" ] && [ ! -L "$old_support_card" ]; then
  case "$(tr -d '\r' < "$old_support_card" | cksum)" in
    "3162970758 1200"|"4086384017 1258"|"391012008 1255") rm -f "$old_support_card" ;;
  esac
fi
# 值守与巡视已归项目助理。仅清掉历史模板原卡，项目改过的副本保留。
for name in nightwatch patrol; do
  old="$dst/cards/$name.md"
  if [ -f "$old" ] && [ ! -L "$old" ]; then
    case "$name $(tr -d '\r' < "$old" | cksum)" in
      "nightwatch 2678314410 12567"|"nightwatch 1748295589 12524"|"nightwatch 2178811972 12398"|\
      "nightwatch 2341884106 11963"|"nightwatch 515593772 13263"|"nightwatch 4167832300 12624"|\
      "nightwatch 1028088030 14226"|"nightwatch 2200261494 12763"|"nightwatch 4247759841 12757"|\
      "nightwatch 4280246946 12742"|"nightwatch 2397605705 13186"|"nightwatch 1908186428 13237"|\
      "nightwatch 1553381941 13230"|"nightwatch 135528597 13107"|"nightwatch 499006085 13441"|\
      "nightwatch 3890560645 13439"|"nightwatch 914747048 13308"|"nightwatch 2220554853 13133"|\
      "nightwatch 4074792491 13124"|"nightwatch 2094746474 12148"|"nightwatch 2503055811 12046"|\
      "nightwatch 1893141202 11782"|"nightwatch 261675899 11571"|"nightwatch 3130903149 11565"|\
      "nightwatch 719360967 11573"|"nightwatch 739263533 11500"|"nightwatch 594339582 11433"|\
      "nightwatch 351617312 11257"|"nightwatch 3784175740 11217"|"nightwatch 3824168523 9901"|\
      "nightwatch 3537488307 7452"|"nightwatch 727392420 7344"|\
      "patrol 3034496802 2044"|"patrol 26952618 2026"|"patrol 2264635462 2026"|\
      "patrol 3329721100 2020") rm -f "$old" ;;
    esac
  fi
done
rmdir "$dst/templates/spec" 2>/dev/null || true
cp "$here"/tools/*.py "$here"/tools/*.mjs "$here/tools/qa-review.html" "$here"/tools/*.md "$here/tools/qa-hand" "$dst/tools/" && chmod +x "$dst"/tools/records-*.py "$dst/tools/needs-lark.py" "$dst/tools/qa-inc.py" "$dst/tools/qa-hand" "$dst/tools/role-log.py"
# 岗位卡只读引擎内的材料。与可单独拷走的快捷入口共用一份源文件，不依赖项目同名 skill。
review="$here/../../skills/product-review"
mkdir -p "$dst/product-review/references" "$dst/product-review/scripts"
cp "$review"/references/*.md "$dst/product-review/references/"
cp "$review"/scripts/*.py "$dst/product-review/scripts/"
for d in .claude .agents; do mkdir -p "$root/$d/skills/hive" "$root/$d/skills/wf" "$root/$d/skills/qa-inc/references" && cp "$here/skills/hive/SKILL.md" "$root/$d/skills/hive/" && cp "$here/skills/wf/SKILL.md" "$root/$d/skills/wf/"
  cp "$here/skills/qa-inc/SKILL.md" "$root/$d/skills/qa-inc/" && cp "$here"/skills/qa-inc/references/*.md "$root/$d/skills/qa-inc/references/"; done
mark=".installed-by-workflow"; team=""; own=""   # 团队 skill：记号文件认「这份是 install.sh 装的」，没记号的同名目录是项目自己的
for s in "$here"/../../skills/*/; do
  [ -f "${s}SKILL.md" ] || continue
  n="$(basename "$s")"; team="${team} ${n}"
  for d in .claude .agents; do
    t="$root/$d/skills/$n"
    if [ -e "$t" ] && [ ! -e "$t/$mark" ]; then own="${own} ${d}/skills/${n}"; continue; fi
    rm -rf "$t"; cp -R "${s%/}" "$t"; find "$t" \( -name __pycache__ -o -name .DS_Store \) -prune -exec rm -rf {} +
    echo "ai-workflow 的 install.sh 装的团队 skill：升级时整个目录换掉。要改去模板仓 template/skills/${n}/ 改。" > "$t/$mark"
  done
done
gone=""
for t in "$root"/.claude/skills/*/ "$root"/.agents/skills/*/; do
  t="${t%/}"; [ -e "$t/$mark" ] || continue
  case " ${team} " in *" $(basename "$t") "*) ;; *) rm -rf "$t"; gone="${gone} ${t#"$root"/}" ;; esac
done
rev="$(git -C "$here" rev-parse --short HEAD 2>/dev/null || echo '?')"
[ -z "$(git -C "$here" status --porcelain -- . ../../skills 2>/dev/null)" ] || rev="${rev}+改动"
echo "${ver} ${rev}" > "$dst/VERSION"   # 装的是哪一版：模板仓 VERSION + 提交号（模板目录有没提交的改动标 +改动）
echo "+ workflow/engine/wf · wf_files.py · wf_ai.py · wf_check.py · wf_delivery.py · wf_baseline.py · config.toml（样例） · cards/ · product-review/ · templates/ · tools/ · README.md · manual.html · team.md · pm-delivery.md · test-checklist.md · VERSION（${ver} ${rev}）"
echo "+ .claude/skills/hive · .agents/skills/hive（/hive 入口）· skills/wf 两份（旧入口 /wf，转去 /hive）· .claude/skills/qa-inc · .agents/skills/qa-inc（/qa-inc 入口）"
[ -z "$team" ] || echo "+ .claude/skills · .agents/skills 各放团队 skill：$(echo ${team} | sed 's/ / · /g')（流程外，只能手动叫：/名字，Codex 里 \$名字）"
for p in $own; do echo "= ${p} 是项目自己的同名 skill，没动（团队那份没装到这）"; done
for p in $gone; do echo "- ${p}（团队 skill，模板里已经没有了）"; done
if [ ! -d "$root/workflow/proposals" ]; then :   # 13.1 起任务文档在 <主检出>.tasks/；只有留着旧草稿的项目才要这行忽略
elif grep -qxF "workflow/proposals/" "$root/.gitignore" 2>/dev/null; then
  echo "= workflow/proposals/ 是 13.1 之前的旧草稿，引擎不读了：每份检出跑一次 workflow/engine/wf import-docs，不报冲突就能删（.gitignore 那行各检出都删了再去）"
else
  [ ! -s "$root/.gitignore" ] || [ -z "$(tail -c1 "$root/.gitignore")" ] || echo >> "$root/.gitignore"   # 末尾没换行的先补：不然新行接在原来最后一条规则后面，把它弄坏
  printf '%s\n' "# 工作流：旧版本地 proposals 草稿" "workflow/proposals/" >> "$root/.gitignore"
  echo "+ .gitignore 加一行 workflow/proposals/（13.1 之前的旧草稿还在，别误提交；跑 workflow/engine/wf import-docs、不报冲突就能删；.gitignore 跟引擎一起提交）"
fi
if grep -qxF "workflow/config.local.toml" "$root/.gitignore" 2>/dev/null; then echo "= .gitignore 已有 workflow/config.local.toml，不动"
else
  [ ! -s "$root/.gitignore" ] || [ -z "$(tail -c1 "$root/.gitignore")" ] || echo >> "$root/.gitignore"
  printf '%s\n' "# 工作流：个人本地配置（只盖 [models] 和 parallel），每人自己一份，不进 git" "workflow/config.local.toml" >> "$root/.gitignore"
  echo "+ .gitignore 加一行 workflow/config.local.toml（个人本地配置，不进 git）"
fi
if [ -e "$root/workflow/config.toml" ]; then echo "= workflow/config.toml 已有，不动"
else cp "$here/config.toml" "$root/workflow/config.toml" && echo "+ workflow/config.toml（样例，要填）"; fi
# 空项目创建基础资料，已有项目沿用原件。升级只换工具。
if [ "${WF_SKIP_KNOWLEDGE_INIT:-}" != 1 ]; then
  if [ -z "$was" ]; then
    python3 -IB "$here/tools/knowledge.py" init --root "$root" --install
  else
    for name in env domain design; do
      [ ! -e "$root/workflow/$name.md" ] || echo "= workflow/$name.md 已有，不动"
    done
    echo "项目知识库用 workflow/engine/wf knowledge context 查全员共享目录。已有资料保持原样。"
  fi
fi
if [ -e "$root/workflow/samples/README.md" ]; then echo "= workflow/samples/README.md 已有，不动"
else mkdir -p "$root/workflow/samples" && cp "$here/templates/samples-README.md" "$root/workflow/samples/README.md" && echo "+ workflow/samples/README.md（模板，要填）"; fi
if [ -z "$was" ]; then cat <<'EOF'
项目知识库用 workflow/engine/wf knowledge check 核对，打 /hive 完善项目知识库 交给助理。
接下来在项目里打 /hive 配环境（Codex 里 $hive 配环境）：AI 读项目，把 workflow/config.toml（含 [owners] 模块分工、[test] 飞书测试记录）· 项目共享目录 · 环境与交互说明 ·
CLAUDE.md / AGENTS.md 的入口段和项目概览一次列给你，你删改、点头后它写好、wf check 到全过、提交。要你自己动手的只有它问到的：登录 lark-cli、真实测试账号、业务要点和设计参考页拍板。
EOF
fi
mig="$here/../../../MIGRATIONS.md"
[ -z "$was" ] || [ ! -f "$mig" ] || python3 - "$mig" "$was" "$ver" <<'PY' || echo "（升级说明没印出来：自己看模板仓 MIGRATIONS.md 里 ${was} 之后的节）"
import re, sys
mig, was, now = sys.argv[1:]
v = lambda s: tuple(map(int, s.split("."))) if re.fullmatch(r"\d+\.\d+\.\d+", s) else None
old, new = v(was), v(now)
if not old or not new:
    sys.exit(print(f"\n（认不出版本号：原来 {was!r} · 现在 {now!r}。自己看模板仓 MIGRATIONS.md 里原来那版之后的节）"))
if old >= new:
    sys.exit(print(f"\n（{'倒装：装回了旧版' if old > new else '版本没升'}：原来 {was} · 现在 {now}，没有要照做的升级说明）"))
parts = re.split(r"(?m)^(?=## \d+\.\d+\.\d+\s*$)", open(mig, encoding="utf-8").read())[1:]
picked = [p.rstrip() for p in parts if old < v(p.split()[1]) <= new][::-1]
print(f"\n===== 从 {was} 升到 {now}：中间几版的升级说明（MIGRATIONS.md，旧的在前；后面的节会改前面的说法，照后面的）=====")
if old < (10, 0, 0):
    print("（10.0.0 之前的节在模板仓 tag v9.1.1 的 MIGRATIONS.md 里）")
print("\n\n".join(picked) if picked else "（这几版没有记升级说明）")
PY
# 升级和同版重装沿用已配置的测试记录工具。隔离安装可显式跳过，倒装不核表。
if [ -n "$was" ] && [ -z "$older" ]; then
  if ! tool="$(python3 -I - "$root/workflow/config.toml" 2>/dev/null <<'PYTHON'
import sys, tomllib
with open(sys.argv[1], "rb") as f:
    test = tomllib.load(f).get("test") or {}
if test.get("base") and test.get("tool"):
    print(test["tool"])
PYTHON
)"; then
    echo "未读到测试表配置，请核对 workflow/config.toml"
  elif [ -n "$tool" ]; then
    if [ "${WF_SKIP_TABLE_INIT:-}" = 1 ]; then
      printf '未连接测试表。需要核表时在项目根运行：%q init\n' "$tool"
    else
      echo "===== 核测试表：$tool init ====="
      (cd "$root" && "$tool" init) || printf '测试表没核成。核对目标和权限后在项目根运行：%q init\n' "$tool"
    fi
  fi
fi
[ -z "$was" ] || [ -n "$older" ] || echo "升级完引擎后，照升级说明和新版样例 workflow/engine/config.toml 核对 workflow/config.toml（可打 /hive 配环境）。旧写法即使还能用也迁到新写法，保留项目取值。配置有改动就跟引擎、hive · wf · qa-inc 各两份技能、团队 skill 一起提交，推上远端再开跑（第 1、2 档没推就开跑，任务会在出口被底线拦下）。"
[ -z "$older" ] || echo "倒装完了。没核测试表：旧版记录工具对着新版建的表跑 init 不保险。项目的 workflow/config.toml 里新版才有的写法，旧引擎可能不认：跑一次 workflow/engine/wf check 看看。"
