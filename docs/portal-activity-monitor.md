# Droidrun Activity Monitor

控制端可以附带一个只监听本机的网页监控窗口。它不需要额外的 Web 框架或数据库，
事件只保存在控制进程内存中，默认保留最近 1000 条。网页支持搜索、方向过滤、只看
错误、展开原始 JSON、清空当前视图和自动滚动。

## 监控默认控制面

默认安装已经包含监控所需代码。编辑控制端根目录的 `config.yaml`，加入：

```yaml
monitor:
  port: 8766
  open: true
```

然后正常启动：

```bash
uv run droidrun serve
```

浏览器会自动打开 `http://127.0.0.1:8766`，也可手动打开。程序只从配置文件读取这些
监控设置，不读取 `DROIDRUN_PORTAL_MONITOR_*` 环境变量。运行期间，`droidrun serve`
与控制面 CLI 使用同一个 `DROIDRUN_CONTROL_DB` 时，监控会增量读取已持久化的事件，
因此其他进程中执行的发布、结果接收和异常处理也会出现在窗口中。

默认控制面使用短 HTTPS 签名发布包，不保持 Portal WebSocket 连接。监控窗口展示：

- `控制端 → Portal`：完整签名发布包、弃用或撤销时发布的签名状态文件。
- `Portal → 控制端`：`droidrun control results ingest` 接收的每条完整动作结果；
  `failed` 和 `recognition_failure` 以红色显示。
- 系统事件：控制面启动和当前计数、工作流/模型注册、结果批次去重汇总、异常进入
  队列和处理结果。
- 顶部状态：控制面是否运行，以及工作流、模型、发布包、动作结果和异常数量。

Portal 主动拉取发布包的 HTTP 请求和单纯下载模型二进制目前不在这一监控链路中。
窗口显示的是控制面写入签名发布包和接收批量结果时产生的数据。

## 配置项

- `monitor.port`：监控 HTTP 端口，必填才会启用监控；设置为 `0` 可使用随机可用端口，
  实际地址会写入控制端日志。
- `monitor.open`：设为 `true` 时自动打开浏览器；默认 `false`。
- `monitor.host`：可选绑定地址，默认 `127.0.0.1`。

没有 `monitor` 段、`monitor.port` 为 `null` 或 `monitor.enabled` 为 `false` 时不会
启动监控。修改配置后需要重新启动 `droidrun serve`。默认只绑定回环地址；只有在确实
需要从其他机器访问时才使用 `0.0.0.0`，因为事件可能包含设备交互摘要。

查看器会遮罩名称含 `token`、`password`、`secret`、`authorization`、`cookie`
或 API key 的字段，并截断过长的字符串和集合。遮罩只作用于监控副本，不会改变实际
发布文件、动作结果或通信数据。

## 保留的 Portal reverse 路径

旧 reverse 控制端仍可在自己构造 `ReversePortalClient` 的进程中监控实时 WebSocket，
并读取同一个 `monitor` 配置段：

```bash
uv sync --extra legacy

uv run --extra legacy droidrun legacy <原 reverse 启动命令>
```

这条路径继续显示连接/断线、设备 ID 和名称、分辨率、已安装模型、模型目录差集、
请求/响应与 ACK。默认 `droidrun serve` 不连接设备，因此不会产生这些 reverse
协议事件。

如果只需要启动 Portal reverse host、模型目录分发和监控，可直接运行：

```bash
uv run --extra legacy python -m droidrun.tools.android.portal_activity_monitor \
  --listen-url ws://0.0.0.0:8765/reverse \
  --catalog /path/to/vision-model-catalog.json \
  --monitor-port 8766 \
  --open
```

`--catalog` 可省略；省略时仍可监控连接和消息，但不会自动筛选和下发模型。控制端与
Portal 使用同一套持久化设备分辨率文件，默认为
`<platform user config directory>/droidrun/device_resolutions.json`，也可以用
`--resolution-state` 指定。

在代码中集成 reverse 客户端时：

```python
from droidrun.activity_monitor import PortalActivityMonitor
from droidrun.tools.android.reverse_portal_client import ReversePortalClient

monitor = PortalActivityMonitor(port=8766)
monitor.start()
client = ReversePortalClient(
    listen_url="ws://0.0.0.0:8765/reverse",
    vision_model_catalog=catalog,
    activity_monitor=monitor,
)
```

## 安全与生命周期

- HTTP 服务只提供只读页面和 `/api/state`，不会暴露控制命令或鉴权 token。
- 监控事件不额外写入磁盘；控制进程退出后内存中的监控事件消失。控制面业务记录仍按
  原设计保存在 SQLite 和静态发布目录中。
- 监控端口启动失败不会阻断默认控制 TUI 或 reverse 控制端连接，日志中会记录错误。
- 默认控制面的网页进程只读共享数据库；真正修改状态的仍是原有 CLI/服务接口。
