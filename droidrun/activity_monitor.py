"""Local browser-based activity monitor shared by the control-plane paths."""

from __future__ import annotations

import json
import logging
import threading
import webbrowser
from collections import deque
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Mapping
from urllib.parse import parse_qs, urlparse

from droidrun.monitor_config import (
    DEFAULT_MONITOR_HOST,
    DEFAULT_MONITOR_PORT,
    load_activity_monitor_config,
)

logger = logging.getLogger("droidrun")

_MAX_STRING_LENGTH = 8_000
_MAX_COLLECTION_ITEMS = 100
_SENSITIVE_KEY_PARTS = (
    "authorization",
    "password",
    "secret",
    "token",
    "cookie",
    "api_key",
    "apikey",
)


@dataclass(frozen=True)
class PortalActivityEvent:
    seq: int
    timestamp: str
    direction: str
    kind: str
    level: str
    summary: str
    data: Any


class PortalActivityMonitor:
    """Thread-safe in-memory event stream exposed by a tiny HTTP dashboard."""

    def __init__(
        self,
        host: str = DEFAULT_MONITOR_HOST,
        port: int = DEFAULT_MONITOR_PORT,
        max_events: int = 1_000,
    ) -> None:
        self.host = host
        self.port = port
        self.max_events = max_events
        self._events: deque[PortalActivityEvent] = deque(maxlen=max_events)
        self._lock = threading.RLock()
        self._seq = 0
        self._server: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._state: dict[str, Any] = {
            "mode": "reverse",
            "listening_url": None,
            "connected": False,
            "control_plane_running": False,
            "device_id": None,
            "device_name": None,
            "resolution": None,
            "installed_models": None,
            "catalog_model_count": None,
            "workflow_count": None,
            "model_count": None,
            "release_count": None,
            "result_count": None,
            "exception_count": None,
            "signing_key_id": None,
            "package_base_url": None,
            "database_path": None,
            "last_error": None,
        }

    @classmethod
    def from_config(
        cls,
        *,
        config_path: str | None = None,
        mode: str = "reverse",
    ) -> PortalActivityMonitor | None:
        try:
            config = load_activity_monitor_config(config_path)
        except (OSError, ValueError):
            logger.exception("Unable to read activity monitor configuration")
            return None
        if config is None:
            return None
        assert config.port is not None
        monitor = cls(host=config.host, port=config.port)
        monitor.update_state(
            mode=mode,
            control_plane_running=mode == "control_plane",
        )
        try:
            monitor.start()
        except OSError:
            logger.exception("Unable to start activity monitor on port %s", config.port)
            return None
        if config.open_browser:
            threading.Timer(0.3, webbrowser.open, args=(monitor.url,)).start()
        logger.info("Activity monitor: %s", monitor.url)
        return monitor

    @property
    def url(self) -> str:
        if self._server is None:
            return f"http://{self.host}:{self.port}"
        port = self._server.server_address[1]
        return f"http://{self.host}:{port}"

    @property
    def events(self) -> list[PortalActivityEvent]:
        with self._lock:
            return list(self._events)

    def start(self) -> str:
        if self._server is not None:
            return self.url
        monitor = self

        class Handler(_MonitorRequestHandler):
            activity_monitor = monitor

        server = ThreadingHTTPServer((self.host, self.port), Handler)
        server.daemon_threads = True
        self._server = server
        self.port = server.server_address[1]
        self._thread = threading.Thread(
            target=server.serve_forever,
            name="droidrun-activity-monitor",
            daemon=True,
        )
        self._thread.start()
        return self.url

    def stop(self) -> None:
        server = self._server
        self._server = None
        if server is not None:
            server.shutdown()
            server.server_close()
        thread = self._thread
        self._thread = None
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=2)

    def update_state(self, **values: Any) -> None:
        with self._lock:
            self._state.update(_monitor_copy(values))

    def record(
        self,
        *,
        direction: str,
        kind: str,
        summary: str,
        data: Any = None,
        level: str = "info",
    ) -> PortalActivityEvent:
        with self._lock:
            self._seq += 1
            event = PortalActivityEvent(
                seq=self._seq,
                timestamp=datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
                direction=direction,
                kind=kind,
                level=level,
                summary=summary,
                data=_monitor_copy(data),
            )
            self._events.append(event)
            if level == "error":
                self._state["last_error"] = summary
            return event

    def record_message(
        self,
        *,
        direction: str,
        message: Mapping[str, Any],
        summary: str | None = None,
    ) -> PortalActivityEvent:
        if direction == "portal_to_control":
            kind = "message" if message.get("method") else "response"
        else:
            kind = "message" if message.get("method") else "response"
        resolved_summary = summary or _message_summary(message)
        level = "error" if message.get("status") == "error" or "error" in message else "info"
        return self.record(
            direction=direction,
            kind=kind,
            summary=resolved_summary,
            data=message,
            level=level,
        )

    def record_connection(
        self,
        *,
        connected: bool,
        device_id: str | None = None,
        device_name: str | None = None,
        detail: str | None = None,
    ) -> None:
        self.update_state(
            connected=connected,
            device_id=device_id,
            device_name=device_name,
        )
        action = "连接已建立" if connected else "连接已断开"
        who = device_name or device_id or "Portal"
        self.record(
            direction="system",
            kind="connection",
            summary=f"{action}：{who}",
            data={
                "connected": connected,
                "deviceId": device_id,
                "deviceName": device_name,
                "detail": detail,
            },
            level="info" if connected else "warning",
        )

    def snapshot(self, after: int = 0) -> dict[str, Any]:
        with self._lock:
            latest = self._seq
            reset = after > latest
            events = [
                asdict(event)
                for event in self._events
                if reset or event.seq > after
            ]
            return {
                "state": dict(self._state),
                "latest": latest,
                "reset": reset,
                "events": events,
            }


ActivityEvent = PortalActivityEvent
ActivityMonitor = PortalActivityMonitor


def _message_summary(message: Mapping[str, Any]) -> str:
    method = message.get("method")
    if isinstance(method, str) and method:
        return method
    reply_to = message.get("_replyTo")
    if isinstance(reply_to, str) and reply_to:
        return f"{reply_to} 的响应"
    if message.get("status") == "error" or "error" in message:
        return "错误响应"
    if message.get("id") is not None:
        return "JSON-RPC 响应"
    return "Portal 通知"


def _monitor_copy(value: Any, depth: int = 0) -> Any:
    if depth > 12:
        return "[max-depth]"
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        if len(value) > _MAX_STRING_LENGTH:
            return f"{value[:_MAX_STRING_LENGTH]}… [{len(value)} chars]"
        return value
    if isinstance(value, Mapping):
        result: dict[str, Any] = {}
        for index, (raw_key, raw_value) in enumerate(value.items()):
            if index >= _MAX_COLLECTION_ITEMS:
                result["_truncated"] = f"{len(value) - _MAX_COLLECTION_ITEMS} more keys"
                break
            key = str(raw_key)
            lowered = key.lower()
            if any(part in lowered for part in _SENSITIVE_KEY_PARTS):
                result[key] = "***"
            else:
                result[key] = _monitor_copy(raw_value, depth + 1)
        return result
    if isinstance(value, (list, tuple)):
        result_list = [
            _monitor_copy(item, depth + 1)
            for item in list(value)[:_MAX_COLLECTION_ITEMS]
        ]
        if len(value) > _MAX_COLLECTION_ITEMS:
            result_list.append(f"[{len(value) - _MAX_COLLECTION_ITEMS} more items]")
        return result_list
    return _monitor_copy(str(value), depth + 1)


class _MonitorRequestHandler(BaseHTTPRequestHandler):
    activity_monitor: PortalActivityMonitor

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        if parsed.path == "/":
            self._send(200, "text/html; charset=utf-8", DASHBOARD_HTML.encode("utf-8"))
            return
        if parsed.path == "/api/state":
            raw_after = parse_qs(parsed.query).get("after", ["0"])[0]
            try:
                after = max(0, int(raw_after))
            except ValueError:
                after = 0
            payload = json.dumps(
                self.activity_monitor.snapshot(after),
                ensure_ascii=False,
            ).encode("utf-8")
            self._send(200, "application/json; charset=utf-8", payload)
            return
        if parsed.path == "/favicon.ico":
            self._send(204, "image/x-icon", b"")
            return
        self._send(404, "text/plain; charset=utf-8", b"Not found")

    def _send(self, status: int, content_type: str, payload: bytes) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(payload)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        if payload:
            self.wfile.write(payload)

    def log_message(self, format: str, *args: Any) -> None:
        return


DASHBOARD_HTML = r"""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width,initial-scale=1">
  <title>Droidrun 实时监控</title>
  <style>
    :root {
      color-scheme: dark;
      --bg:#0b1020; --panel:#121a2d; --panel2:#18243b; --border:#273651;
      --text:#e8eef8; --muted:#91a2bd; --blue:#55a7ff; --green:#49d69c;
      --red:#ff6b76; --amber:#ffc66d; --purple:#bd8cff;
    }
    * { box-sizing:border-box; }
    body { margin:0; background:linear-gradient(160deg,#080d19,#101a2e 55%,#0b1221);
           color:var(--text); font:14px/1.45 ui-monospace,SFMono-Regular,Menlo,Consolas,monospace; }
    header { position:sticky; top:0; z-index:5; padding:18px 22px 14px;
             background:rgba(8,13,25,.94); backdrop-filter:blur(12px);
             border-bottom:1px solid var(--border); }
    h1 { margin:0 0 12px; font-size:19px; letter-spacing:.2px; }
    .status { display:flex; flex-wrap:wrap; gap:9px; }
    .pill { display:inline-flex; align-items:center; gap:7px; padding:6px 10px;
            background:var(--panel); border:1px solid var(--border); border-radius:999px; }
    .dot { width:8px; height:8px; border-radius:50%; background:var(--amber);
           box-shadow:0 0 10px currentColor; }
    .connected .dot { background:var(--green); }
    .disconnected .dot { background:var(--red); }
    main { padding:16px 22px 28px; }
    .toolbar { display:flex; flex-wrap:wrap; gap:10px; align-items:center; margin-bottom:14px; }
    input[type=search], select { color:var(--text); background:var(--panel);
      border:1px solid var(--border); border-radius:9px; padding:8px 10px; outline:none; }
    input[type=search] { min-width:260px; flex:1; max-width:520px; }
    label { color:var(--muted); user-select:none; }
    button { color:var(--text); background:var(--panel2); border:1px solid var(--border);
             border-radius:9px; padding:8px 11px; cursor:pointer; }
    button:hover { border-color:var(--blue); }
    #count { color:var(--muted); margin-left:auto; }
    #timeline { display:flex; flex-direction:column; gap:8px; }
    .event { background:rgba(18,26,45,.93); border:1px solid var(--border);
             border-left:4px solid var(--muted); border-radius:10px; overflow:hidden; }
    .event.portal_to_control { border-left-color:var(--blue); }
    .event.control_to_portal { border-left-color:var(--green); }
    .event.system { border-left-color:var(--purple); }
    .event.error { border-left-color:var(--red); background:rgba(65,18,29,.45); }
    .event.warning { border-left-color:var(--amber); }
    details > summary { list-style:none; cursor:pointer; padding:10px 12px; }
    details > summary::-webkit-details-marker { display:none; }
    .line { display:flex; align-items:center; gap:10px; min-width:0; }
    .time { color:var(--muted); font-size:12px; white-space:nowrap; }
    .badge { font-size:11px; font-weight:700; white-space:nowrap; padding:3px 7px;
             border-radius:6px; background:#22314c; color:#b9d4ff; }
    .portal_to_control .badge { background:#17375d; color:#8bc4ff; }
    .control_to_portal .badge { background:#123e35; color:#70e1b8; }
    .system .badge { background:#32234c; color:#d0adff; }
    .summary { flex:1; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }
    .chevron { color:var(--muted); }
    details[open] .chevron { transform:rotate(90deg); }
    pre { margin:0; padding:12px; overflow:auto; max-height:460px;
          background:#0a101d; border-top:1px solid var(--border); color:#cfe0f7; }
    .empty { color:var(--muted); text-align:center; padding:48px 15px;
             border:1px dashed var(--border); border-radius:12px; }
    @media (max-width:700px) { header,main { padding-left:12px; padding-right:12px; }
      .time { display:none; } input[type=search] { min-width:180px; } }
  </style>
</head>
<body>
<header>
  <h1 id="title">Droidrun 实时监控</h1>
  <div class="status">
    <span id="connection" class="pill disconnected"><i class="dot"></i><span>等待连接</span></span>
    <span id="device" class="pill">设备：-</span>
    <span id="resolution" class="pill">分辨率：-</span>
    <span id="installed" class="pill">已安装：-</span>
    <span id="catalog" class="pill">目录模型：-</span>
    <span id="extra" class="pill">异常：-</span>
  </div>
</header>
<main>
  <div class="toolbar">
    <input id="search" type="search" placeholder="搜索方法、摘要或 JSON…">
    <select id="direction">
      <option value="">全部方向</option>
      <option value="portal_to_control">Portal → 控制端</option>
      <option value="control_to_portal">控制端 → Portal</option>
      <option value="system">系统事件</option>
    </select>
    <label><input id="errorsOnly" type="checkbox"> 只看错误</label>
    <label><input id="autoScroll" type="checkbox" checked> 自动滚动</label>
    <button id="clearView">清空视图</button>
    <span id="count">0 条事件</span>
  </div>
  <div id="timeline"><div class="empty">等待 Portal 连接和消息…</div></div>
</main>
<script>
  let events = [];
  let cursor = 0;
  let pollTimer = null;
  const $ = (id) => document.getElementById(id);
  const labels = {
    portal_to_control: "Portal → 控制端",
    control_to_portal: "控制端 → Portal",
    system: "系统"
  };

  function esc(value) {
    return String(value ?? "").replace(/[&<>"']/g, c => ({
      "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
    }[c]));
  }

  function renderStatus(state) {
    const controlPlane = state.mode === "control_plane";
    const connection = $("connection");
    const active = controlPlane ? state.control_plane_running : state.connected;
    connection.className = "pill " + (active ? "connected" : "disconnected");
    connection.querySelector("span").textContent = controlPlane
      ? (active ? "控制面运行中" : "控制面已停止")
      : (active ? "Portal 已连接" : "等待连接");
    if (controlPlane) {
      $("title").textContent = "默认控制面实时监控";
      $("device").textContent = `工作流：${state.workflow_count ?? "-"}`;
      $("resolution").textContent = `模型：${state.model_count ?? "-"}`;
      $("installed").textContent = `发布包：${state.release_count ?? "-"}`;
      $("catalog").textContent = `动作结果：${state.result_count ?? "-"}`;
      $("extra").textContent = `异常：${state.exception_count ?? "-"}`;
      return;
    }
    $("title").textContent = "Portal ↔ 控制端实时监控";
    const deviceName = state.device_name || state.device_id || "-";
    $("device").textContent = "设备：" + deviceName;
    $("resolution").textContent = state.resolution
      ? `分辨率：${state.resolution.width}×${state.resolution.height}` : "分辨率：-";
    $("installed").textContent = state.installed_models === null || state.installed_models === undefined
      ? "已安装：-" : `已安装：${state.installed_models.length} 个模型`;
    $("catalog").textContent = state.catalog_model_count === null || state.catalog_model_count === undefined
      ? "目录模型：-" : `目录模型：${state.catalog_model_count}`;
    $("extra").style.display = "none";
  }

  function matches(event) {
    const direction = $("direction").value;
    if (direction && event.direction !== direction) return false;
    if ($("errorsOnly").checked && event.level !== "error") return false;
    const query = $("search").value.trim().toLowerCase();
    if (!query) return true;
    return `${event.summary} ${JSON.stringify(event.data || "")}`.toLowerCase().includes(query);
  }

  function renderEvents() {
    const visible = events.filter(matches);
    $("count").textContent = `${visible.length} / ${events.length} 条事件`;
    if (!visible.length) {
      $("timeline").innerHTML = '<div class="empty">暂无匹配事件</div>';
      return;
    }
    $("timeline").innerHTML = visible.slice().reverse().map(event => {
      const levelClass = event.level === "error" ? "error" : event.level === "warning" ? "warning" : "";
      const time = new Date(event.timestamp).toLocaleTimeString("zh-CN", {hour12:false});
      return `<article class="event ${esc(event.direction)} ${levelClass}">
        <details>
          <summary><div class="line">
            <span class="time">${esc(time)}</span>
            <span class="badge">${esc(labels[event.direction] || event.direction)}</span>
            <span class="summary">${esc(event.summary)}</span>
            <span class="chevron">›</span>
          </div></summary>
          <pre>${esc(JSON.stringify(event.data, null, 2))}</pre>
        </details>
      </article>`;
    }).join("");
    if ($("autoScroll").checked) window.scrollTo({top: 0, behavior: "smooth"});
  }

  async function poll() {
    try {
      const response = await fetch(`/api/state?after=${cursor}`, {cache:"no-store"});
      if (!response.ok) throw new Error(`HTTP ${response.status}`);
      const data = await response.json();
      if (data.reset) {
        events = [];
        cursor = 0;
      }
      renderStatus(data.state);
      if (data.events.length) {
        events.push(...data.events);
        if (events.length > 1000) events = events.slice(-1000);
        cursor = Math.max(cursor, data.latest);
        renderEvents();
      } else if (!events.length) {
        $("timeline").innerHTML = data.state.mode === "control_plane"
          ? '<div class="empty">等待新的控制面事件…</div>'
          : '<div class="empty">等待 Portal 连接和消息…</div>';
      }
    } catch (error) {
      $("connection").className = "pill disconnected";
      $("connection").querySelector("span").textContent = "监控服务不可用";
    } finally {
      pollTimer = setTimeout(poll, 400);
    }
  }

  $("search").addEventListener("input", renderEvents);
  $("direction").addEventListener("change", renderEvents);
  $("errorsOnly").addEventListener("change", renderEvents);
  $("clearView").addEventListener("click", () => { events = []; renderEvents(); });
  poll();
</script>
</body>
</html>
"""
