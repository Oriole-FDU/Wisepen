# 飞书自建应用配置：读取与编辑

应用需要同时具备 API scope 和目标资源的协作权限。Wisepen 使用烟台数字软件有限责任公司租户内的自建应用，复旦应用的授权属于复旦租户。

## 1. 应用与凭据

登录 [飞书开放平台](https://open.feishu.cn/app)，在开发者后台切换到目标企业。创建企业自建应用，例如 `Wisepen 知识库助手`，也可选用同一租户下符合用途的现有应用。在「添加应用能力」启用「机器人」，并在「凭证与基础信息」取得 App ID 和 App Secret。

## 2. API 权限

在「权限管理」的应用身份权限（`tenant_access_token`）中按实际使用的 API 添加权限。

| 用途 | 配置指引 |
|---|---|
| 读取知识库目录 | `wiki:wiki:readonly` |
| 读取新版文档 | `docx:document:readonly`，或接口允许的编辑权限 |
| 编辑新版文档 | `docx:document`（创建及编辑新版文档） |
| 查询应用能否编辑特定文档 | `docs:permission.member:auth`（判断当前用户是否有云文档权限），用于 `check --edit` |
| 创建、移动等知识库节点操作 | 按实际接口开通 `wiki:wiki`（查看、编辑和管理知识库）。仅编辑文档正文时，知识库目录使用 `wiki:wiki:readonly` 即可 |
| 读取、编辑内嵌白板 | 分别查看获取节点、创建节点、更新节点、删除节点接口的权限要求；文档编辑权限不自动代表所有白板接口均已授权 |
| 旧版文档、文件、表格、多维表格 | 按实际接口配置相应读取或编辑权限；不要为本次不使用的功能批量开通权限 |

精确 scope 与审核要求以开放平台当前接口页和控制台为准。参考[知识库 API 概述](https://open.feishu.cn/document/server-docs/docs/wiki-v2/wiki-overview)、[更新文档块](https://open.feishu.cn/document/server-docs/docs/docs/docx-v1/document-block/patch)和[查询文档权限](https://open.feishu.cn/document/server-docs/docs/permission/permission-member/auth)。

## 3. 发布生效

打开「版本管理与发布」，创建版本并申请发布。应用可用范围应包含负责添加机器人的人员；若通过「添加文档应用」授权，也须包含目标页面所有者。按控制台提示完成所需的企业管理员审核。参考[发布与审核自建应用](https://open.feishu.cn/document/best-practices/intro-to-custom-app-review?lang=zh-CN)。

## 4. 资源授权

给整个《Wisepen研发文档库》授权时，使用公司内群，把**已发布的企业自建应用机器人**加入该群（群设置 → 群机器人 → 添加机器人）。由知识库管理员打开「知识库设置 → 成员设置 → 角色与权限 → 可编辑的成员」，将该群添加进去。群内成员也会获得对应权限，可使用仅含授权人员的专用群。参考[飞书知识库成员设置](https://www.feishu.cn/hc/zh-CN/articles/530997871518)。

单页授权可用该页面的「⋯ → 更多 → 添加文档应用」。若个别页面关闭了知识库成员权限，可在这些页面单独核对或授权。

## 5. 本机配置与检查

从目标知识库设置页复制浏览器 URL（`/wiki/settings/…`），它可用于检查整个空间并列出顶层节点。如果复制的是某个知识库页面（`/wiki/…`），目录命令默认从该页面开始。到本机终端运行以下命令，按提示粘贴链接、App ID 和 App Secret。密钥输入不回显。

```bash
python3 ~/.codex/skills/feishu-doc/scripts/feishu.py --profile wisepen configure
```

配置后可运行以下命令。默认租户仍使用原有的环境变量或 `~/.claude/feishu/credentials.json`。

```bash
python3 ~/.codex/skills/feishu-doc/scripts/feishu.py --profile wisepen check
python3 ~/.codex/skills/feishu-doc/scripts/feishu.py --profile wisepen tree --depth 1
python3 ~/.codex/skills/feishu-doc/scripts/feishu.py --profile wisepen check --edit '<库内新版文档链接>'
```

`check --edit` 查询应用对具体文档的编辑权限，不执行写入。实际写入还取决于对应接口的 scope，执行用户授权的编辑后回读确认。配置文件和令牌缓存独立保存在本机 `~/.claude/feishu/profiles/wisepen/`。
