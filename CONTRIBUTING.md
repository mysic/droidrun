# 参与 Droidrun 开发

感谢参与 Droidrun。当前默认产品是确定性后端控制面，旧 LLM Agent 能力仅作为显式 `legacy` 扩展保留。

## 获取代码

```bash
git clone https://github.com/YOUR_USERNAME/droidrun.git
cd droidrun
```

## 开发环境

项目使用 uv 管理 Python、虚拟环境和依赖，支持 Python 3.11～3.13。

安装默认控制面与开发工具：

```bash
uv sync --group dev
```

运行当前主路径测试：

```bash
uv run --group dev --with pytest pytest tests/test_control_plane.py
```

如果需要测试保留的旧 Agent 模块，必须显式安装 `legacy` extra：

```bash
uv sync --group dev --extra legacy
uv run --group dev --extra legacy --with pytest pytest
```

## 架构边界

- 新的业务逻辑应优先放入 `droidrun/control_plane/`，不要把控制面编排逻辑加入旧 Agent 工具目录。
- 默认入口 `droidrun serve` 不得导入或启动旧 Agent、设备驱动、Macro、MCP、LLM Provider 或旧聊天 TUI。
- 旧模块继续保留，只能通过 `droidrun legacy` 或现有 SDK 显式访问。
- 包入口必须保持惰性；不要通过在 `droidrun/__init__.py` 或 `droidrun/cli/__init__.py` 中 eager import 旧模块来增加便利接口。
- 发布包应保持不可变。弃用、撤销等信息使用新的签名状态文件，不要覆盖已发布包。
- 新增默认依赖前，先确认 `legacy` extra 是否才是正确位置。

## 代码要求

- 为公开函数和类提供类型注解。
- 遵循现有格式化与 Ruff 规则。
- 提交信息使用清晰的 `feat:`、`fix:`、`docs:` 或 `refactor:` 前缀。
- 修改控制面行为时同时更新测试和文档。
- 业务代码注释使用英文；面向项目维护者的说明文档可以使用中文或英文，但同一文档内保持一致。

创建分支并提交：

```bash
git checkout -b feature/your-feature-name
git add .
git commit -m "feat: describe the change"
git push origin feature/your-feature-name
```

## 文档要求

- `README.md` 只把默认控制面写成主路径。
- 已退出默认路径的旧功能统一放在 README 末尾，并说明旧依赖安装方式。
- 当前架构说明更新到 `docs/control-plane.md`。
- `docs/analysis/` 是旧架构源码分析存档。修改旧模块时可以更新对应分析，但不能将其内容描述为默认启动流程。
- 可选反向 Portal 和视觉模型分发文档必须明确标注其不属于默认 `droidrun serve` 路径；监控文档需区分默认控制面模式与旧 reverse 模式。

## 安全检查

提交前建议运行：

```bash
uv run --group dev bandit -r droidrun
uv run --group dev safety scan
```

## 社区

- [Discord](https://discord.gg/ZZbKEZZkwK)
- [Twitter/X](https://x.com/droid_run)
- [GitHub Issues](https://github.com/droidrun/droidrun/issues)

## 发布流程

发布由维护者负责，版本号遵循语义化版本。发布新版本前必须确认 `uv lock --check`、默认控制面安装和 `droidrun serve` 均可用。

## 语言

代码标识符、提交信息和 Pull Request 标题优先使用英文；用户文档可以使用中文，但一个文档内应保持语言一致。
