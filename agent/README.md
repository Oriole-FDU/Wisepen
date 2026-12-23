# WisePen Agent 基础设施

本目录用于存放 WisePen 根仓库级别的 Agent 能力与跨仓协作流程。根目录 [`../AGENTS.md`](../AGENTS.md) 是常驻入口，本目录下的 Skill 按任务类型按需加载。

## 目录结构

| 目录 | 用途 |
| --- | --- |
| `skills/` | 可复用的任务流程与能力包，每个 Skill 以 `SKILL.md` 为入口 |

Skill 维护约定：
- `SKILL.md` 聚焦触发条件、核心流程、边界约束与验收标准；长模板、清单、接口细节放 `references/`，确定性脚本放 `scripts/`。
- 跨仓业务规范与 PRD 真源统一沉淀在飞书《Wisepen研发文档库》，不在仓库内复制另一套易漂移的文档副本。
- 严禁在 Skill 或脚本中硬编码密钥、Token，也严禁在未经授权的情况下执行对外写入或仓库推送。
