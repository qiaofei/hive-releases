---
name: lark
description: 飞书 / Lark 的事：文档、知识库、云盘、多维表格、电子表格、消息、日历、任务。走本机的 lark-cli，用法现读现用。
disable-model-invocation: true
---

# lark

飞书 / Lark 的事都走本机的 `lark-cli`。命令怎么用不写在这里：CLI 自己带着一套说明，跟它的版本一起更新。每次现读，别凭记忆拼命令。

## 一、读说明

1. 读这件事对应的那一份：

   | 要做的事 | 说明 |
   |---|---|
   | 云文档：读、写、改 | `lark-doc` |
   | 知识库：空间、节点 | `lark-wiki` |
   | 云盘：找文件、文件夹、权限、评论、导入导出 | `lark-drive` |
   | 多维表格 | `lark-base` |
   | 电子表格 | `lark-sheets` |
   | 消息、群 | `lark-im` |
   | 按姓名、邮箱找人 | `lark-contact` |
   | 日历、会议室 | `lark-calendar` |
   | 任务 | `lark-task` |
   | 会议记录、妙记 | `lark-meeting` |

   ```bash
   lark-cli skills read lark-doc
   ```

   表里没有的，`lark-cli skills list` 列出全部。一件事跨几份的（比如文档挂在知识库里），几份都读。

2. 说明里指到的参考文件，写着先读的，执行前读。路径这样换：

   ```bash
   lark-cli skills read lark-doc/references/lark-doc-fetch.md   # 说明里写的 references/lark-doc-fetch.md
   lark-cli skills read lark-drive/SKILL.md                     # 说明里写的 ../lark-drive/SKILL.md
   ```

   只读用得上的那几份，别一次全读。

3. 碰到登录、身份（代表用户还是应用）、权限不够、高风险确认，读共享规则：

   ```bash
   lark-cli skills read lark-shared
   ```

## 二、动手

- 照读到的说明做。拿不准的参数跑 `lark-cli <命令> --help`，不猜。
- 只读的事直接做。别人会看到的、收不回来的事（发消息、评论、分享、改权限、删除、覆盖已有内容），先说清要对谁做什么，用户同意再做。用户这次已经明说要做的那一件不用再问。
- 退出码 10 是高风险确认，不是报错：停下问用户，别自己加确认参数重试。
- 密钥、token 不打到终端，不写进文件。
- 输出里的 `_notice`（提示 CLI 或 skill 有更新）先不管，把事做完，最后提一句。别自己跑 `lark-cli update`。

## 三、卡住时

- 没有 `lark-cli`，或者没登录：停下告诉用户。安装和登录要用户本人在浏览器里授权：`npm i -g @larksuite/cli`，`lark-cli config init`，`lark-cli auth login`。
- `lark-cli skills` 报没有这个命令：CLI 太旧，请用户跑 `lark-cli update`。
- 缺权限（`missing_scopes`）：照 `lark-shared` 写的走，把授权链接给用户。别换一个身份绕过去。
- 说明里要用脚本或素材（`scripts/`、`assets/`，电子表格、幻灯片那几份里有）：CLI 里没带这些。先看本机装没装官方那份，`~/.agents/skills/<说明名>/` 或 `~/.claude/skills/<说明名>/`，有就用那里的。没有就告诉用户缺哪个，别自己编一个顶上。
