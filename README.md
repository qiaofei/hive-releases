# Hive CLI · Orca 工作台

在 Orca 侧栏检查项目环境、查阅知识库、跟进任务和飞书原单。请准备 **Orca 1.4.321 或更新版本、Git 和 Python 3.11 或更新版本**。使用飞书功能还需登录 `lark-cli`。

## 首次安装

1. 打开 **Settings → Plugins → ⋯ → Catalog sources**。如插件功能已关闭，先点 **Turn on plugins**。
2. 在 **Git URL** 填入 `https://github.com/qiaofei/hive-releases.git`，**Git ref** 填 `main`，点 **Add source**，再点 **Done**。
3. 搜索 **Hive CLI**，核对发布者 `qiaofei` 和插件 ID `qiaofei.hive-cli`。如搜索不到，点 **Refresh catalogs**。点 **Install**，核对权限后启用。
4. 在 Orca 打开本机 Git 工作区，从侧栏进入 **Hive CLI → 添加项目**，核对路径和分支后预览安装。

macOS 也可以在终端运行下方命令打开安装页，按提示确认目录和权限。

```sh
open 'orca://plugins/qiaofei.hive-cli?catalog=https%3A%2F%2Fgithub.com%2Fqiaofei%2Fhive-releases.git'
```

**授权前请确认你信任此来源。** 插件以 `trusted-worker` 运行，拥有当前系统用户的本机访问权限。它向 Orca 申请读写工作区、启动或恢复智能体会话和保存插件数据的权限。详见[插件清单](hive-cli/orca-plugin.json)。

## 更新与更换安装来源

从目录安装后，在 **Plugins → ⋯** 开启 **Update plugins automatically**，或在 **Updates** 手动更新。遇到 **Review update** 时先核对新增权限。更新后打开一次工作台，在「项目设置 → 常规 → 环境与更新」核对安装来源和引擎版本。

已从 Git、本机目录或其他发布者安装过 Hive CLI 的用户，请先处理草稿和值守任务，在旧版「管理项目 → 更换安装来源时迁移设置」选择「保留个人设置」。旧版没有此功能时，先记下项目和偏好。登录、授权、派工和草稿不会迁移。

停用旧版。若旧版也使用 `qiaofei.hive-cli`，确认备份后再移除旧版，移除会清除该插件的本机数据。从目录安装新版，点「导入本机设置」并核对项目。

## 第三方来源与许可

面板部分图标来自 [GitHub Octicons](https://github.com/primer/octicons) 19.44.0，见 [MIT 许可证](hive-cli/pilot/hive-cli/panel/Octicons-LICENSE.txt)。以下两项内置 Skill 加入了手动调用设置。

- [frontend-design](https://github.com/anthropics/skills/tree/c82f95bc9d46711013adb11f692bcd915f559ce0/skills/frontend-design) · [Apache-2.0 许可证](hive-cli/template/skills/frontend-design/LICENSE.txt)
- [research-for-me](https://github.com/Amcrumbs/research-for-me/tree/bc588b186bdc4a580593d993be64410f6b51b93d/skills/research-for-me) · [MIT 许可证](hive-cli/template/skills/research-for-me/LICENSE)
