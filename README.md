# Droidrun Control Plane

Droidrun 现在以**确定性后端控制面**作为默认主路径：

- 服务端注册并发布带签名的工作流与端侧模型包。
- Portal 通过短 HTTPS 下载并校验发布包，在本地完成常规页面识别、受限状态机执行和动作后验证。
- 控制端接收批量动作结果，汇总成功率、延迟、重试和人工接管指标。
- 只有未知页面、低置信度和恢复失败等异常才进入受控兜底流程。
- 常规路径不启动 LLM Agent，不依赖逐点击多模态识别或持久 WebSocket 模型推送。

原先的通用 LLM Agent、设备驱动、Macro、MCP、旧聊天 TUI 和遥测代码仍保留在仓库中，但属于可选 `legacy` 功能，默认不安装、不导入、不启动。安装与使用方式见文档末尾。

## 环境要求

- Python 3.11～3.13
- [uv](https://docs.astral.sh/uv/)
- 使用 HTTPS 发布链接时，需要一个终止 TLS 并映射静态目录的反向代理或 CDN

## 安装与启动

在仓库目录执行：

```bash
uv sync
uv run droidrun serve
```

`uv sync` 默认只安装控制端核心依赖：`click`、`cryptography`、`rich` 和 `textual`。

`droidrun serve` 启动终端后端控制台。按 `r` 刷新，按 `q` 退出。首次运行没有业务数据时各面板为空是正常现象；启动控制端不会自动连接设备，也不会启动旧 Agent。

### TUI 内容

| 面板 | 展示内容 |
| --- | --- |
| 概览 | 发布包数量、会话数、终态步骤、成功率、P95、待处理异常、签名密钥和发布源 |
| 发布中心 | Bundle、工作流版本、模型版本、通道、灰度比例、发布状态和签名校验结果 |
| 工作流与模型 | App 版本兼容范围、节点状态、动作白名单、运行时、SHA-256 和制品地址 |
| 指标审计 | 成功率、重试率、人工接管率、P50/P95/P99、分组指标和操作审计 |
| 异常队列 | 异常原因、设备、Bundle、重试次数、处理状态和人工处理结果 |

## 配置

常用环境变量：

| 环境变量 | 作用 |
| --- | --- |
| `DROIDRUN_CONTROL_STATE_DIR` | 覆盖控制面状态目录 |
| `DROIDRUN_CONTROL_DB` | 覆盖 SQLite 数据库路径 |
| `DROIDRUN_SIGNING_KEY` | 覆盖 Ed25519 本地签名密钥路径 |

默认状态目录为 `$XDG_STATE_HOME/droidrun` 或 `~/.local/state/droidrun`。

发布目录、对外访问基地址和监控参数在控制端根目录的 `config.yaml` 中配置，不读取
环境变量：

```yaml
control_plane:
  package_root: ~/.local/state/droidrun/public
  package_base_url: http://192.168.1.20:8080/droidrun

monitor:
  port: 8766
  open: true
```

`package_base_url` 支持 `http://` 和 `https://`。其中配置的协议、域名、端口和路径
前缀会原样用于生成发布包、状态文件和模型下载链接。模型登记 JSON 省略 `uri` 时，
控制面会按
`<package_base_url>/models/<model_id>/<version>/model.onnx` 生成模型地址。

当 `package_base_url` 是 `http://` 地址时，`droidrun serve` 还会启动一个只提供文件
下载的轻量 HTTP 服务，并监听 URL 中的主机和端口。URL 路径是挂载前缀：例如配置
`package_base_url: http://127.0.0.1:8080/models` 后，
`package_root/model.onnx` 的下载地址就是
`http://127.0.0.1:8080/models/model.onnx`。该服务支持 `GET`、`HEAD` 和单段
`Range` 下载，不提供目录列表，也不允许访问 `package_root` 之外或隐藏的文件。

使用 `https://` 时不会启动本地明文服务，TLS 终止和静态文件映射仍由反向代理或 CDN
负责；这适合公网域名或需要 HTTPS 的部署。

监控参数也只从配置文件读取，不使用环境变量。监控页面会读取控制面共享 SQLite
中的增量事件，因此其他进程执行的发布和结果接收也会出现。详情见
[docs/portal-activity-monitor.md](docs/portal-activity-monitor.md)。

然后正常执行：

```bash
uv run droidrun serve
```

控制端会向 `package_root/releases/` 写入不可变发布包，并在弃用或撤销时写入单独的
签名状态文件。配置本地 HTTP 地址时，这些文件由 `droidrun serve` 直接提供；配置
HTTPS 地址时，TLS 终止和静态目录同步仍由反向代理或 CDN 负责。

## 控制面命令

注册工作流和模型元数据：

```bash
uv run droidrun control workflow register workflow.json
uv run droidrun control model register model.json
```

发布签名 Bundle：

```bash
uv run droidrun control release publish \
  --workflow coins@v3 \
  --model coins-detector@m4 \
  --bundle-id coins-v3-m4
```

管理发布生命周期：

```bash
uv run droidrun control release deprecate coins-v3-m4 --reason "superseded"
uv run droidrun control release revoke coins-v3-m4 --reason "incorrect model"
```

接收 Portal 批量结果并查看指标：

```bash
uv run droidrun control results ingest reports.jsonl
uv run droidrun control report
uv run droidrun control exception list
uv run droidrun control exception resolve CASE_ID "operator confirmed"
```

控制端功能、数据结构、异常策略和部署边界见 [docs/control-plane.md](docs/control-plane.md)。

## 目录说明

| 路径 | 当前职责 |
| --- | --- |
| `droidrun/control_plane/` | 工作流/模型注册、签名发布、结果汇总、指标、审计和异常校验 |
| `droidrun/cli/tui/control_plane_app.py` | 默认后端控制 TUI |
| `droidrun/cli/entrypoint.py` | `serve`、`control` 和显式 `legacy` 入口分发 |
| `docs/control-plane.md` | 当前主路径说明 |
| `droidrun/agent/`、`droidrun/tools/`、`droidrun/macro/`、`droidrun/mcp/` | 保留的旧 Agent 功能，仅通过 `legacy` extra 使用 |
| `docs/analysis/` | 旧架构源码分析存档，不代表当前默认启动路径 |

## 开发

安装开发工具组：

```bash
uv sync --group dev
```

运行当前控制面测试：

```bash
uv run --group dev --with pytest pytest tests/test_control_plane.py
```

涉及保留的旧模块测试时，需要显式安装旧依赖：

```bash
uv sync --group dev --extra legacy
uv run --group dev --extra legacy --with pytest pytest
```

## 已退出默认路径的功能

以下能力已退出生产主路径，没有删除源码，但 `uv sync` 和 `droidrun serve` 不会安装或启动它们：

- Manager、Executor、FastAgent 等自主 LLM 规划与执行循环
- LLM Tool Calling、外部 Agent、MCP
- ADB、iOS 和通用设备驱动
- 旧聊天式 TUI 和交互式模型供应商配置
- Macro 动作录制回放
- 多供应商 LLM OAuth 与旧 LLM 追踪
- 通过持久反向 WebSocket 自动推送视觉模型

这些模块只用于兼容、开发调试或明确选择的历史工作流。旧的 `droidrun legacy setup/configure/run` 命令和原有 Agent 文档都不属于默认控制端流程。

## 如何加载旧功能

旧 Agent 依赖统一放在 `legacy` extra 中，包括 LlamaIndex、LlamaIndex Workflows、ADB、MCP、WebSocket、PostHog、Arize Phoenix、InquirerPy 和通用 LLM Provider SDK。

安装旧依赖并查看旧 CLI：

```bash
uv sync --extra legacy
uv run --extra legacy droidrun legacy --help
```

旧 Agent 命令必须通过 `droidrun legacy` 访问，例如：

```bash
uv run --extra legacy droidrun legacy setup
uv run --extra legacy droidrun legacy configure
uv run --extra legacy droidrun legacy run "open settings and turn on dark mode"
```

可选模型和追踪 extras 仍可与 `legacy` 一起安装：

```bash
uv sync --extra legacy --extra anthropic
uv sync --extra legacy --extra deepseek
uv sync --extra legacy --extra langfuse
```

旧反向 Portal 与视觉模型 WebSocket 分发只作为可选兼容/诊断路径保留，说明见
[docs/vision-model-distribution.md](docs/vision-model-distribution.md)。本地监控页面
的默认控制面模式不依赖这些旧功能；只有监控 reverse WebSocket 协议帧时才需要
`legacy` 依赖，见 [docs/portal-activity-monitor.md](docs/portal-activity-monitor.md)。

## 许可证

MIT
