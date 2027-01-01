# Portal Control Sync Implementation Plan

> 执行状态：代码和本地验证已完成；计划复选框等待独立评审后再勾选。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 把控制端现有模型同步扩展为可扩展的数据段同步，并通过它下发工作流包。

**Architecture:** 保留旧纯模型 `/sync`，新增协议版本 2 的信封和数据段分发器。模型与工作流分别是独立提供方；控制端新增显式工作流下发选择。

**Tech Stack:** Python 3.11+、SQLite、现有控制面包服务器和 pytest。

**Spec:** `docs/superpowers/specs/2027-01-01-portal-control-sync-design.md`

## Global Constraints

- 公共同步层不得理解模型或工作流字段。
- 控制端不能远程启动工作流。
- 不允许把验签前的同步响应字段当成可信安装数据。
- 保留现有模型同步与旧工作流发布语义。

### Task 1: 控制端协议和数据段分发

**Files:** `droidrun/control_plane/portal_sync.py`、`package_server.py`、`tests/test_package_server.py`、`tests/test_portal_sync.py`

- [ ] 先写失败测试：版本 2 请求按数据段路由，未知段明确返回 `unsupported`，一个段不可用不影响其他段。
- [ ] 实现公共信封校验和注册表；旧请求仍调用 `sync_callback`。
- [ ] 在服务组合位置注册模型提供方并接入现有模型同步函数。

### Task 2: 控制端工作流下发选择

**Files:** `store.py`、`service.py`、`cli.py`、`tests/test_control_plane.py`

- [ ] 先写失败测试：发布不会被隐式选择；显式选择按 `workflowId` 替换当前版本；重复选择幂等；未知包拒绝。
- [ ] 持久化当前下发映射并提供查询。
- [ ] 新增 `workflow-package select BUNDLE_ID`，记录审计。
- [ ] 实现 `portal.workflows` 提供方，只返回当前选择和未安装的完整身份。

### Task 3: 共享协议样例与错误隔离

**Files:** `tests/test_portal_sync.py`、`tests/test_package_server.py`

- [ ] 固定同时供两端使用的版本 2 请求、响应和错误样例。
- [ ] 验证认证、设备 ID、段版本、不可用和未知段。
- [ ] 验证旧纯模型请求和响应不改变。

## Verification

```bash
uv run --group dev --with pytest pytest -q tests/test_package_server.py tests/test_portal_sync.py tests/test_control_plane.py
uv run ruff check droidrun/control_plane tests/test_package_server.py tests/test_portal_sync.py tests/test_control_plane.py
```
