# 正文与白板编辑

## 调用方式

先用 `resolve`、`blocks` 或 `api GET` 读取目标，再构造 JSON 文件；不要将文档内容拼接进 shell 命令。

在 Wisepen 执行 `api` 时，把 `--profile wisepen` 放在子命令前，沿用解析目标时使用的租户。

```bash
python3 scripts/feishu.py api PATCH /open-apis/docx/v1/documents/DOCUMENT_ID/blocks/BLOCK_ID --body-file patch.json
```

例如替换一个正文块的文本元素（会替换该块的原有元素；需要保留链接、样式时先读取并合并）：

```json
{"update_text_elements":{"elements":[{"text_run":{"content":"修订后的文字"}}]}}
```

正文编辑参考[更新块官方说明](https://open.feishu.cn/document/server-docs/docs/docs/docx-v1/document-block/patch)。创建子块通常使用 `POST /open-apis/docx/v1/documents/{document_id}/blocks/{block_id}/children`；删除、批量更新、表格和多维表格写入应查阅对应接口当前的 schema、权限和批次限制。通用命令不自动把 Markdown 转成文档块。

Python 调用可复用脚本模块：

```python
import feishu  # 将本 skill 的 scripts 目录加入 sys.path
result = feishu.api_call("PATCH", path, params=query, body=payload)
# Wisepen: feishu.api_call("PATCH", path, params=query, body=payload, profile="wisepen")
```

GET 会有限重试。写请求不自动重试，避免响应丢失后重复创建；网络失败或中途失败时先读取实际状态，只补做尚未完成的操作。接口支持 `client_token` 时，为同一逻辑请求保留同一个幂等 token，不在重试时生成新 token。

## 白板定位与节点操作

知识库 URL 的 token 是 wiki node_token，需解析为 document obj_token。内嵌白板另有 whiteboard_id：可从 URL 的 `blockToken` 或文档块的白板字段获取。不要把文档 token、blockId 和白板 token 混用。

以下节点接口已在实际白板编辑中使用：

| 操作 | 方法与路径 |
|---|---|
| 读取节点 | `GET /open-apis/board/v1/whiteboards/{whiteboard_id}/nodes` |
| 创建节点 | `POST /open-apis/board/v1/whiteboards/{whiteboard_id}/nodes` |
| 删除指定节点 | `DELETE /open-apis/board/v1/whiteboards/{whiteboard_id}/nodes/batch_delete` |

创建请求体为 `{"nodes":[...],"overwrite":false}`；查询参数可以传 `client_token`。响应返回 `data.ids`。删除请求体为 `{"ids":[...]}`。处理分页时遵循响应的分页字段，不假设一次 GET 永远返回全部内容。批量创建/删除可分为每批不超过100个节点，并核对当前接口限制。

局部修改优先使用当前 API 支持的节点更新能力；需要替换节点时，只处理目标节点集合。整体重排时先准备好新节点，再读取一次当前状态确认没有覆盖用户新改动；创建成功并核对数量后，删除本次明确替换的旧节点。不要默认使用 `overwrite:true` 清空画板。图表应保留原生可编辑节点，除非用户明确要求静态图片。

## 白板绘制与验证经验

- 自定义颜色需同时设置 `fill_color_type`、`border_color_type`、`text_color_type` 为 `1`，颜色用 `#RRGGBB`；type 为 `0` 时可能使用系统主题色。
- 回读节点再提交时保留有效的文字背景主题字段，例如 `text_background_color_type` 和 `theme_text_background_color_code`；只保留前者可能导致参数校验失败。新建节点不要带旧 id，引用旧 id 的分组或连接关系需映射到新 id。
- 节点按从底到顶的顺序提交，设置递增 `z_index`；底框必须先于文字。分批重建时也保持全局顺序，否则卡片背景可能遮住文字。
- 指定坐标连线的 start/end.position 使用画板绝对坐标；turning_points 使用相对连线包围盒最小 x/y 的坐标。以返回数据和实际显示校验路线。
- 字号和文字宽度要按飞书实际字体检查，SVG 预览不保证与飞书字体一致。长标题、窄目标框尤其容易换行。
- 写入后重新读取，核对目标文字、节点数、关键连线、保留内容及待删内容。刷新已登录页面检查字体换行、遮挡、重叠和颜色。
- 白板图片导出可能短暂返回旧缓存；不要仅凭立即导出的图片断言修改失败。以节点回读和刷新后画板为准。

不要把一次任务的文档 token、案例内容、用户专属路径或凭据写进通用技能包。
