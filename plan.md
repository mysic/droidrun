# 历史归档：旧 Agent 源码教学分析计划

> 状态：已归档。本文件记录项目早期对旧 LLM Agent 代码库进行源码教学分析的原始计划，不是当前产品路线图，也不是启动说明。

## 当前架构入口

当前默认主路径已改为确定性后端控制面。开始阅读或修改项目前，请先查看：

- [README.md](README.md)：当前安装、启动和旧功能加载方式
- [docs/control-plane.md](docs/control-plane.md)：控制面职责、数据流和运维命令
- [docs/analysis/INDEX.md](docs/analysis/INDEX.md)：旧 Agent 架构源码分析存档索引

## 历史目标

早期计划希望面向有其他语言经验、但 Python 基础有限的读者，对当时的 Droidrun 旧 Agent 栈进行分阶段源码分析，包含：

- 旧 Agent 编排与设备工具架构图谱
- 文件级职责、调用关系、异常处理和易错点说明
- 结合真实源码的 Python 语法与异步编程教学
- 文档覆盖率、源码证据和一致性检查

计划覆盖的旧目录主要是 `droidrun/agent/`、`droidrun/tools/`、`droidrun/config_manager/`、`droidrun/telemetry/`、`droidrun/macro/` 和旧 CLI。

## 与当前主路径的关系

- 这些旧模块的源码仍保留，但默认 `uv sync` 不安装其依赖。
- `droidrun serve` 不导入或启动旧 Agent。
- 只有显式安装和运行 `legacy` extra 时才会使用旧模块。
- `docs/analysis/` 中的教程用于理解保留代码，不应作为新功能放置位置或默认运行流程的依据。
- 新业务逻辑应放在 `droidrun/control_plane/`，并在 `docs/control-plane.md` 中说明。

## 历史完成情况

该计划产生的 01～40 号源码分析教程保存在 `docs/analysis/`。索引已标记为历史存档；其中涉及旧聊天 TUI、旧 Agent、MCP、Macro、设备驱动和持久 WebSocket 模型推送的内容不再代表默认启动方式。
