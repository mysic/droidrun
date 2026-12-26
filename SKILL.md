---
name: droidrun-docs
description: Droidrun documentation reference. Use for setup, control-plane releases, signed workflow/model packages, result metrics, audits, controlled exceptions, TUI usage, or explicitly requested legacy Agent features.
---

# Droidrun

Droidrun 是一个 MIT 许可的移动自动化控制端。默认主路径是确定性后端控制面：发布签名工作流/模型包，Portal 在端侧完成常规执行，后端汇总结果、指标和异常。

## 默认启动方式

```bash
uv sync
uv run droidrun serve
```

`uv sync` 默认只安装 `click`、`cryptography`、`rich` 和 `textual`。`droidrun serve` 只启动后端控制 TUI，不启动 LLM Agent、设备驱动或持久 WebSocket。

## 当前控制面

- `droidrun/control_plane/`：工作流/模型注册、Ed25519 签名、发布、结果指标、审计和受控异常校验。
- `droidrun/cli/tui/control_plane_app.py`：默认控制台，展示概览、发布、工作流/模型、指标审计和异常队列。
- `droidrun/cli/entrypoint.py`：分发 `serve`、`control` 和显式 `legacy` 命令。
- `docs/control-plane.md`：当前控制面权威说明。
- `docs/vision-model-distribution.md`：保留的可选反向 WebSocket 模型分发路径，不属于默认启动流程。
- `docs/portal-activity-monitor.md`：本地监控页面；默认模式监控签名发布与结果接收，另含旧 reverse 可选模式。

## 常用命令

```text
droidrun serve
droidrun control workflow register FILE
droidrun control model register FILE
droidrun control release publish --workflow ID@VERSION --model ID@VERSION
droidrun control release deprecate BUNDLE_ID
droidrun control release revoke BUNDLE_ID
droidrun control results ingest FILE
droidrun control report
droidrun control exception list
droidrun control exception resolve CASE_ID RESOLUTION
```

控制端状态默认保存在 `$XDG_STATE_HOME/droidrun` 或 `~/.local/state/droidrun`。发布目录需要通过 HTTPS 反向代理或 CDN 对外提供服务。

## 旧 Agent 功能

`droidrun/agent/`、`droidrun/tools/`、`droidrun/macro/`、`droidrun/mcp/` 和旧聊天 TUI 仍保留在源码中，但默认不安装、不导入、不启动。

只有用户明确询问旧 Agent、ADB/iOS 驱动、Macro、MCP、多供应商 LLM 或旧 TUI 时，才读取相应源码和 `docs/analysis/`。使用前必须安装可选依赖：

```bash
uv sync --extra legacy
uv run --extra legacy droidrun legacy --help
```

旧命令通过 `droidrun legacy <command>` 访问，不得把旧命令描述成默认控制面的启动方式。`docs/analysis/` 是旧架构历史分析，其中的架构结论不代表当前主路径。

## 支持版本

- Python 3.11～3.13
- uv 安装与运行
- MIT License
- GitHub: https://github.com/droidrun/droidrun
