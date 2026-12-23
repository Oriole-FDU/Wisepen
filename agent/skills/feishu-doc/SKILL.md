---
name: feishu-doc
description: 经飞书开放平台 API 读取和编辑飞书云文档、知识库及内嵌白板，包括复旦软工实验室知识库和烟台数字软件有限责任公司的《Wisepen研发文档库》。遇到 feishu.cn 链接（/wiki/ /docx/ /docs/ /sheets/ /base/ /file/）或用户要求读写飞书内容时使用。
---

# feishu-doc：飞书云文档与白板读写

通过飞书开放平台自建应用的 tenant_access_token 调 API 读取、创建和编辑内容。实际能力取决于应用的 API scope 和目标资源的协作权限；不要因本 skill 曾标为“只读”就认定资源不可编辑。
优先用附带脚本调用 API。不要用匿名 WebFetch/curl 抓取飞书云文档网页（登录墙 + JS 渲染）；API 不覆盖的操作或视觉检查，可使用已登录浏览器。

## 编辑工作流

- 用户要求修改文档或白板，即授权该范围内的编辑；已有授权继续有效，不重复索要确认。只要求阅读时不写入。
- 先读取目标内容、节点和必要的版本信息，按用户指定范围修改，保留无关内容及用户的新改动。不要把读取成功当成写权限已验证。
- 默认直接编辑原文档，利用飞书版本历史；不强制创建备份副本或额外审批。
- 编辑正文或白板前，阅读 [references/editing.md](references/editing.md)，其中含接口示例、白板样式与连线要点。
- 写入后重新读取验证；涉及布局时刷新已登录页面检查实际显示。遇到明确权限错误，说明缺少的 API scope 或资源编辑权限；修改本 skill 不会替用户授予平台权限。

## 知识库与租户

- 复旦软工实验室知识库（用户最常让看的）：
  `https://hcngjh5z7dky.feishu.cn/wiki/DkhEwAauMi0Xyikv4aocAOCgnmb`
- 烟台数字软件有限责任公司《Wisepen研发文档库》使用 `--profile wisepen`。本机配置后，`--profile wisepen tree --depth 1` 从已保存的知识库入口列目录。
- 脚本按已配置的专属域名选择租户。只有文档 token、公共域名链接或 API 路径时，操作 Wisepen 须显式加 `--profile wisepen`。配置和令牌按租户分别保存。

## 用法（脚本：本 skill 目录下 scripts/feishu.py，Python 3 标准库，无依赖）

```bash
python3 "<本skill目录>/scripts/feishu.py" [--profile 配置名] <命令> <链接>
```

| 命令 | 作用 | 何时用 |
|---|---|---|
| `configure` | 在本机交互设置新租户，隐藏输入密钥 | `--profile wisepen configure` |
| `check [链接]` | 检查凭据及目标的读取权限，`--edit` 查询指定文档编辑权限 | 首次使用/排障 |
| `read <链接>` | 读取内容（自动识别 wiki/docx/旧doc/表格/多维表格） | **默认首选** |
| `children <链接>` | 列出 wiki 节点的直接子节点（含各子链接） | 用户说"还有些子链接" |
| `tree <链接> [--depth N]` | 递归列 wiki 子树（默认 2 层） | 摸清知识库结构 |
| `blocks <链接>` | docx 结构化输出（**含超链接 URL**，read 的纯文本会丢链接） | 需要文内链接/结构时 |
| `resolve <链接>` | 只解析类型与 token，不读内容 | 排障 |
| `api <METHOD> <API路径> [--body-file JSON] [--params-file JSON]` | 通用 JSON API 读写，支持 GET/POST/PATCH/PUT/DELETE | 正文与白板编辑，详见 editing.md |
| `download <链接> --out <路径>` | 下载 drive 文件（pdf/pptx 等，存 scratchpad） | file 类型节点 |

- `resolve`/`children`/`blocks` 支持 `--json` 得原始 API JSON。
- 推荐流程：`read` 拿正文 → 若提示"还有子节点"且任务需要，`children`/`tree` 拿子链接逐个 `read`。
- wiki 链接里的 token 是 **node_token**，脚本会自动经 get_node 换成真实文档的 obj_token，无需手动处理。
- 表格类输出有上限（sheet 300 行 / bitable 200 条，输出里会标注）——需要更多时用 `read --max-rows N` / `--max-records N` 放宽。
- `/wiki/settings/{id}` 形态的链接包含知识空间 ID。用 `check` 验证空间和目录，或用 `children`/`tree` 列顶层节点。

## 首次配置（凭据缺失时按此办）

默认租户继续读取 `FEISHU_APP_ID` / `FEISHU_APP_SECRET` 或 `~/.claude/feishu/credentials.json`。Wisepen 使用本机 `--profile wisepen configure`，配置保存在 `~/.claude/feishu/profiles/wisepen/`。应用发布、知识库授权和验证步骤见 [references/setup.md](references/setup.md)。密钥在本机终端输入。

## 排障速查

| 现象 | 原因与处理 |
|---|---|
| code=131006 permission denied | 应用无该知识空间/节点阅读权限：请用户按 setup.md 第 4 步，**建群→应用作机器人入群→知识库设置·成员设置里添加该群**（读取需要可阅读；编辑需要对应可编辑权限） |
| code=131005 not found | 节点/空间不存在，**或应用不是知识空间成员**（member not found）——同上按 setup.md 第 4 步处理 |
| code=99991672 | 应用缺 scope：请用户在开放平台「权限管理」补对应读写权限；标"需审核"的 scope 还要创建版本发布+管理员审批 |
| code=10003/10013 | app_id/app_secret 错误：核对 credentials.json |
| code=99991663/99991665/20005 | token 失效：对当前租户运行 `check --refresh` |
| code=99991400（HTTP 400） | 限流（docx 读取 5 QPS/应用）：脚本自动重试；批量读多篇文档时放慢节奏 |
| 新加的权限/能力不生效 | 「免审」权限申请后立即生效；「需审核」权限与新增能力（如机器人）须**创建新版本发布**并等审批 |
| read 出来缺超链接 | raw_content 只有纯文本，改用 `blocks` 命令 |
| 需要关键词搜索知识库 | 搜索 API 仅支持 user_access_token，本 skill（tenant token）用不了——改用 `tree` 列目录后按标题定位 |

## 安全边界

- 只在用户授权的内容范围内读写；不把内容编辑授权扩大成分享、权限变更或发送消息的授权。
- 不把 app_secret、访问令牌或凭据文件写入仓库、日志、对外输出或技能分发包。
- 引用飞书内容进入代码仓库/报告前，注意其中可能有内部数据，摘要优先于全文粘贴。
