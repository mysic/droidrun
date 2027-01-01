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

2027-01-01 使用 OnePlus 7（Android 12，1080×2340）和本次控制端代码的隔离临时服务完成冷启动及 `Upload now` 联调。设备完成模型空结果和工作流包下载、验签、安装，同步没有改变原有激活项；详细证据及联调中修复见 Portal 仓库对应记录。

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
