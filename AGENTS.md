# WisePen 根仓库 Agent 指南

本仓库是 WisePen 项目的总入口与部署编排仓。跨仓协作、系统级设计与研发文档规范统一由本仓库下的 `agent/` 承载。

## 组件仓库地图

跨仓需求或变更定位，先确认涉及以下哪些子仓（详见 `README.md`）：

| 组件 | 职责 | 主要技术 |
| --- | --- | --- |
| `wisepen-view`（`WisePenView`） | Web 界面与用户交互 | React、Vite、TypeScript |
| `wisepen-cloud`（`WisePenCloud`） | 用户、资源、权限、文档、文件等核心业务服务 | Java、Spring Cloud |
| `wisepen-cloud-ai`（`WisePenCloud-AI`） | Chat、MCP、Sandbox 与 Agent 相关服务 | Python |
| `wisepen-cloud-sidecar`（`WisePenCloud-Sidecar`） | 基于 Yjs 的笔记实时协作服务 | Node.js、TypeScript、NestJS、Yjs |
| `wisepen-cloud-gateway-deploy`（`WisePenCloud-GatewayDeploy`） | 网关配置与部署支持 | Shell、容器配置 |
| `wisepen-deploy-kit` | 部署配置向导与编排入口 | React、Python、Docker |
| `wisepen-document` | 用户、部署、开发、架构与案例文档 | Docusaurus |

## 任务路由

| 任务类型 | 入口文档 | 说明 |
| --- | --- | --- |
| 跨仓 PRD 撰写、补全、评审 | [`agent/skills/prd-writing/SKILL.md`](agent/skills/prd-writing/SKILL.md) | 跨仓需求以飞书《Wisepen研发文档库》为唯一真源，本地仅作临时文件不入 Git |
| 读写飞书云文档、知识库、白板 | [`agent/skills/feishu-doc/SKILL.md`](agent/skills/feishu-doc/SKILL.md) | 操作《Wisepen研发文档库》需使用 `--profile wisepen` |

## 基本原则

- 跨仓 PRD 不在本仓库 `git` 中长期落盘，统一同步至飞书线上文档并回读校验。
- 涉及具体子仓代码实现与规范校验时，必须进一步读取目标子仓根目录的 `AGENTS.md`（及 `BUSINESS.md`、`agent/` 等规约），不以本文件替代子仓规则。
- 严禁将任何飞书凭据、`app_secret` 或访问令牌写入仓库。
