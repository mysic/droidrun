# Portal Control Sync 执行与评审记录

## 任务范围

- 计划：`docs/superpowers/plans/2027-01-01-portal-control-sync-plan.md`
- 要求：版本 2 多数据段同步、模型提供方迁移、显式工作流下发、旧协议兼容
- 明确不做：远程启动工作流、周期同步、向纯模型 Bundle 加入工作流
- 基线：本次开始前工作区已有 `workflow_packages.py`、对应测试和 repeatable workflow 文档改动；这些改动保留，不属于本次结论。

## 实现与证据

| 要求 | 实现位置 | 验证 |
|---|---|---|
| 公共同步信封与按段分发 | `droidrun/control_plane/portal_sync.py` | `tests/test_portal_sync.py` |
| HTTP v2 接入且旧模型入口保留 | `droidrun/control_plane/package_server.py` | `tests/test_package_server.py` |
| 模型段复用现有同步语义 | `droidrun/control_plane/sync_sections.py` | `tests/test_portal_sync.py` |
| 工作流发布与选择下发分离 | `service.py`、`store.py`、`cli.py` | `tests/test_portal_workflow_delivery.py` |
| 双方固定协议样例 | `tests/fixtures/portal-control-sync-v2.json` | 协议 round-trip 测试 |

## 真机联调

2027-01-01 使用 OnePlus 7（Android 12，1080×2340）和本次控制端代码的隔离临时服务完成冷启动及 `Upload now` 联调。控制端返回完整当前选择，设备完成模型空结果、工作流包下载验签、幂等安装和本机安全激活；不满足精确模型门禁的包保持未激活，未启动任何工作流。详细证据及联调中修复见 Portal 仓库对应记录。

## 验证命令

- `uv run --group dev --with pytest pytest -q tests/test_package_server.py tests/test_portal_sync.py tests/test_portal_workflow_delivery.py tests/test_portal_workflow_packages.py tests/test_control_plane.py`
  - 结果：`86 passed`
- 新增 Python 文件的 `ruff check` 和 `ruff format --check`
  - 结果：`All checks passed!`、`4 files already formatted`
- `git diff --check`
  - 结果：无输出

## 独立评审

- 评审者：待用户或独立评审者
- 结论：无法验证（尚未独立评审）
- 剩余项：检查共享契约、错误隔离、迁移兼容和工作区已有改动的边界

## Task 4 执行补充：自动每设备注册

- 范围：仅开放同前缀 `POST /models/enroll`；首次注册生成独立 Token 并只存 SHA-256，重复注册返回 `409`；`/models/sync` 的 `POST/HEAD` 必须提供设备绑定 Bearer Token；撤销后允许同一设备重新注册。
- 正式 `PackageFileServer` 已移除全局静态 `sync_token` 入口；未配置按设备 `sync_authorizer` 时同步与探测均 fail closed。
- 人工签发的 `device-sync issue` CLI 已删除；保留 `device-sync revoke` 用于凭证恢复。
- `uv run pytest -q`：`110 passed, 63 warnings, 10 subtests passed`。
- `uv run ruff format --check ...`：相关 7 个文件全部已格式化；`ruff check --ignore B904 ...` 通过。`store.py:219` 的既有 `B904` 不在本次改动范围。
- OnePlus 7 真机与隔离临时控制端验证：首次 `Upload now` 调用一次注册并完成同步；第二次只认证已存 Token；冷启动返回 HTTP 200 且不重复注册；模拟撤销后本轮显示 401 失败并清除凭证，下一次 `Upload now` 自动重新注册并同步成功。
- 独立评审：仍待用户或独立评审者；计划复选框保持未勾选。
