# droidrun 源码分析索引

> **历史存档说明**
>
> 本目录是旧 LLM Agent 架构的源码教学分析存档，记录了保留在仓库中的旧模块，不再描述默认启动路径。
>
> 当前默认控制端使用确定性后端控制面，安装与启动为：
>
> ```bash
> uv sync
> uv run droidrun serve
> ```
>
> 默认环境不安装旧 Agent 依赖；需要阅读或运行这些模块时，先显式安装：
>
> ```bash
> uv sync --extra legacy
> uv run --extra legacy droidrun legacy --help
> ```
>
> 当前架构和运维说明请以 [README](../../README.md) 与 [控制面文档](../control-plane.md) 为准。下文涉及的旧聊天 TUI、Manager/Executor/FastAgent、Macro、MCP、设备驱动、LLM Provider、Tracing、持久 WebSocket 模型推送均不属于默认 `droidrun serve` 流程。

> 本索引按编号维护。每完成一轮分析，新增条目并附一句话摘要。

## 规则与模板
1. [00 文档化执行规则](./00-文档化执行规则.md)
2. [教程式分析模板](./templates/教程式分析模板.md)

## 分析文档
1. [01 第一轮架构总览（Phase A + Phase B）](./01-第一轮架构总览-PhaseA-PhaseB.md)
2. [02 Agent 子系统教程（Manager、Executor、FastAgent）](./02-Agent子系统教程-Manager-Executor-FastAgent.md)
3. [03 动作系统教程（Actions、UIState、StateProvider）](./03-动作系统教程-Actions-UIState-StateProvider.md)
4. [04 UI树处理与事件展示教程（Filters、Formatters、EventHandler）](./04-UI树处理与事件展示教程-Filters-Formatters-EventHandler.md)
5. [05 事件系统与共享状态教程（Events、State）](./05-事件系统与共享状态教程-Events-State.md)
6. [06 外部扩展与可观测性教程（MCP、Tracing、Telemetry）](./06-外部扩展与可观测性教程-MCP-Tracing-Telemetry.md)
7. [07 配置系统教程（Config、PromptLoader、PathResolver、Migrations）](./07-配置系统教程-Config-PromptLoader-PathResolver-Migrations.md)
8. [08 LLM工具链教程（ChatUtils、Inference、LLMLoader、LLMPicker）](./08-LLM工具链教程-ChatUtils-Inference-LLMLoader-LLMPicker.md)
9. [09 应用知识与任务流教程（AppCards、Oneflows、Macro）](./09-应用知识与任务流教程-AppCards-Oneflows-Macro.md)
10. [10 CLI配置与设备直连教程（DeviceCommands、OAuth、ConfigureWizard）](./10-CLI配置与设备直连教程-DeviceCommands-OAuth-ConfigureWizard.md)
11. [11 Provider选择与用量统计教程（Providers、Usage、LogHandlers）](./11-Provider选择与用量统计教程-Providers-Usage-LogHandlers.md)
12. [12 动作协议与MCP配置教程（ActionContext、ActionResult、CommonEvents）](./12-动作协议与MCP配置教程-ActionContext-ActionResult-CommonEvents.md)
13. [13 Portal健康检查与Prompt解析教程（Portal、Manager、Executor）](./13-Portal健康检查与Prompt解析教程-Portal-Manager-Executor.md)
14. [14 事件展示与工具分发教程（EventHandler、ToolRegistry、Signatures）](./14-事件展示与工具分发教程-EventHandler-ToolRegistry-Signatures.md)
15. [15 FastAgent与外部代理教程（FastAgent、XMLParser、External、Telemetry）](./15-FastAgent与外部代理教程-FastAgent-XMLParser-External-Telemetry.md)
16. [16 驱动层与状态采集教程（AndroidDriver、IOSDriver、StateProvider）](./16-驱动层与状态采集教程-AndroidDriver-IOSDriver-StateProvider.md)
17. [17 UI树过滤与格式化教程（Filters、Formatters、UIState）](./17-UI树过滤与格式化教程-Filters-Formatters-UIState.md)
18. [18 AndroidPortal通信教程（PortalClient、TCP、ContentProvider）](./18-AndroidPortal通信教程-PortalClient-TCP-ContentProvider.md)
19. [19 驱动抽象与坐标几何教程（DriverBase、Coordinate、Geometry）](./19-驱动抽象与坐标几何教程-DriverBase-Coordinate-Geometry.md)
20. [20 iOS状态与元素搜索教程（IOSProvider、ElementSearch、StealthState）](./20-iOS状态与元素搜索教程-IOSProvider-ElementSearch-StealthState.md)
21. [21 CLI编排与诊断教程（Main、Doctor、ConfigurePrompts）](./21-CLI编排与诊断教程-Main-Doctor-ConfigurePrompts.md)
22. [22 Macro回放与CLI桥接教程（MacroCLI、Replay）](./22-Macro回放与CLI桥接教程-MacroCLI-Replay.md)
23. [23 AppCards提供器教程（Local、Server、Composite）](./23-AppCards提供器教程-Local-Server-Composite.md)
24. [24 Prompt与轨迹追踪教程（PromptResolver、Trajectory、TracingSetup）](./24-Prompt与轨迹追踪教程-PromptResolver-Trajectory-TracingSetup.md)
25. [25 轨迹写入子系统教程（TrajectoryWriter、WriteJobs）](./25-轨迹写入子系统教程-TrajectoryWriter-WriteJobs.md)
26. [26 MCP集成链路教程（Config、Client、Adapter）](./26-MCP集成链路教程-Config-Client-Adapter.md)
27. [27 配置加载与密钥解析教程（EnvKeys、Loader、PathResolver）](./27-配置加载与密钥解析教程-EnvKeys-Loader-PathResolver.md)
28. [28 Telemetry事件与导出教程（Events、Tracker、Init）](./28-Telemetry事件与导出教程-Events-Tracker-Init.md)
29. [29 Tracing后端教程（Phoenix、LangfuseProcessor、TracingSetup）](./29-Tracing后端教程-Phoenix-LangfuseProcessor-TracingSetup.md)
30. [30 TUI终端界面教程（DroidTUI、Commands、SettingsData、InputBar）](./30-TUI终端界面教程-DroidTUI-Commands-SettingsData-InputBar.md)
31. [31 凭证管理教程（CredentialManager、FileCredentialManager）](./31-凭证管理教程-CredentialManager-FileCredentialManager.md)
32. [32 Oneflows任务编排教程（AppStarter、StructuredOutputAgent、OpenApp）](./32-Oneflows任务编排教程-AppStarter-StructuredOutputAgent-OpenApp.md)
33. [33 Manager规划分叉教程（ManagerAgent、StatelessManagerAgent、ManagerConfig）](./33-Manager规划分叉教程-ManagerAgent-StatelessManagerAgent-ManagerConfig.md)
34. [34 外部消息插队教程（DroidAgentState、ExternalUserMessageEvents、FastAgent-Manager消费链）](./34-外部消息插队教程-DroidAgentState-ExternalUserMessageEvents-FastAgent-Manager消费链.md)
35. [35 Config资源层教程（Prompts、AppCards、CredentialsExample）](./35-Config资源层教程-Prompts-AppCards-CredentialsExample.md)
36. [36 Manager提示词模板教程（system、stateless、rev1、trained）](./36-Manager提示词模板教程-system-stateless-rev1-trained.md)
37. [37 Features文档教程（AppCards、Credentials、CustomTools、Variables、StructuredOutput、Telemetry、Tracing）](./37-Features文档教程-AppCards-Credentials-CustomTools-Variables-StructuredOutput-Telemetry-Tracing.md)
38. [38 Guides文档教程（Overview、CLI、DeviceSetup、Docker）](./38-Guides文档教程-Overview-CLI-DeviceSetup-Docker.md)
39. [39 SDK文档教程（DroidAgent、Drivers、Configuration、Reference）](./39-SDK文档教程-DroidAgent-Drivers-Configuration-Reference.md)
40. [40 Provider配置联动链教程（Providers、CLI向导、TUI设置数据串联）](./40-Provider配置联动链教程-Providers-CLI向导-TUI设置数据串联.md)
