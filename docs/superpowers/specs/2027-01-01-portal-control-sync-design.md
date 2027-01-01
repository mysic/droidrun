# Portal 与控制端通用设备同步设计

- 日期：2027-01-01
- 适用仓库：`droidrun`、`droidrun-portal`
- 状态：本次通用同步模块和工作流下发的实现基线

## 1. 目标

Portal 的冷启动和 **Upload now** 使用同一个同步入口。这个入口负责和控制端交换多个有名字、有独立格式版本的同步数据段，不再只认识模型。

同步通道负责认证、触发、串行调度、信封解析和结果汇总。模型、工作流各自是同步项目，负责自己的字段校验、下载、验签、安装和结果。增加同步项目不修改公共通道。

控制端不下发启动命令。工作流同步可以下载、验签、安装，并在本机门禁全部满足时切换已激活包；它不开始执行工作流。

## 2. 触发与完成

- 触发只有 Portal App 冷启动和用户点击 `Upload now`。
- 两个触发调用同一个同步调度器；同一进程同一时间只执行一个同步会话。
- 会话中再次触发时排队执行下一次，不并发下载或安装。
- 设置页确认同步地址仍只发送无正文 `HEAD`，不运行同步项目。
- 没有周期同步、自动重试或安装完成后再次上报。失败项在下一次冷启动或手动同步时重试。
- `Upload now` 等待本轮已注册项目处理结束；HTTP 成功但项目失败必须显示为失败或部分失败。

## 3. 协议信封

新请求带有 `protocolVersion: 2`、`requestId`、公共设备 ID 和 `sections`。每个数据段包含自己的 `schemaVersion` 和 `data`：

```json
{
  "protocolVersion": 2,
  "requestId": "request-uuid",
  "deviceId": "device-1",
  "sections": {
    "vision.models": {"schemaVersion": 1, "data": {}},
    "portal.workflows": {"schemaVersion": 1, "data": {}}
  }
}
```

响应沿用同一信封，每个请求段返回明确结果：

```json
{
  "protocolVersion": 2,
  "requestId": "request-uuid",
  "sections": {
    "vision.models": {"schemaVersion": 1, "status": "ok", "data": {}},
    "portal.workflows": {
      "schemaVersion": 1,
      "status": "unavailable",
      "reason": "workflow_catalog_unavailable"
    }
  }
}
```

`status` 是 `ok`、`unavailable` 或 `unsupported`。未知响应数据段被忽略；对已请求但未返回或标为不支持的数据段，不得解释成“没有变化”。一个项目不可用不阻止其他项目完成。

新协议复用现有配置的完整同步地址。旧 `/sync` 请求没有 `protocolVersion`，继续按原纯模型协议处理；控制端先支持新版，再升级 Portal。Portal 不把新版字段缺失静默降级成旧模型同步。

## 4. 两端模块边界

公共模块不读取或生成模型、工作流字段。它执行以下流程：

1. 向已注册的 Portal 同步项目收集请求数据段。
2. 通过一次认证请求发送信封。
3. 校验公共信封并把响应数据段交回匹配项目。
4. 汇总每个项目的最终结果；项目未注册时暂存有效响应段，等待注册后再处理。

控制端按数据段名称分发请求，由对应提供方校验数据并构造返回数据。Portal 的同步项目自行决定下载地址、签名公钥、大小限制、持久化和安装策略。公共通道不能执行任意 URL、脚本或未注册的数据段。

新增同步项目需要双端设计和测试，并在两端编译时注册。运行时下载模块不属于同步核心。

## 4.1 每设备认证

Portal 的 `connectionToken` 是当前设备专用凭证，不得在多台设备间复制。请求使用
`Authorization: Bearer <connectionToken>` 和 `X-Device-ID`；控制端按设备 ID 查找独立
凭证并校验，不能使用一个全局 Token 代表所有客户端。

设备注册是唯一不需要 Bearer Token 的同步控制接口：

- 地址是与已配置同步地址同前缀的 `POST /models/enroll`，请求体为 `{"deviceId": "..."}`，
  且 `X-Device-ID` 必须与请求体一致。
- 控制端首次看到该设备 ID 时生成独立随机 Token，只保存其 SHA-256 摘要，并在这一次成功
  响应中返回明文。已有设备 ID 再次匿名注册返回 `409 device_already_enrolled`，不得轮换、
  覆盖或再次返回既有 Token。
- Token 与随机设备 ID 绑定，属于首次使用即信任（TOFU）注册。撤销会删除该设备的凭证，
  使同一设备可以重新注册；撤销只用于凭证恢复或隔离，不影响其它设备。
- Portal 没有当前同步地址对应的已注册凭证时，冷启动、`Upload now` 或地址探测必须先完成
  注册；注册失败时不得继续请求 `/models/sync` 或其 `HEAD`。注册成功后保存 Token，并把
  凭证绑定到注册使用的完整同步地址；地址变化后不得把旧地址的 Token 发送到新地址。
- `/models/sync` 的 `POST` 与 `HEAD` 只接受匹配该设备 ID 的 Bearer Token。未知设备、
  错误 Token、已撤销 Token 和缺失设备 ID 均返回 `401`；请求体设备 ID 与认证头不一致
  返回 `400`。同步请求返回 `401` 时 Portal 清除本地失效凭证，在下一次冷启动或
  `Upload now` 重新注册，本轮不静默重试。

控制端不再提供人工签发或复制 Token 的正式流程，Portal 设置页也不提供 Token 输入框。
生产部署必须使用 HTTPS，HTTP 仅用于本地开发。

## 5. 模型数据段

数据段名称是 `vision.models`，格式版本为 1。它保留当前模型同步语义：

- Portal 上送当前分辨率与完整已安装模型清单。
- 控制端输入和输出继续使用现有模型 Bundle 契约。
- Portal 只信任验签成功的模型 Bundle，不从同步响应直接取模型下载参数。
- 模型安装、切换和旧版本清理仍由模型项目负责。
- `current_app` 是早期开发占位模型的保留标识，不属于当前 App 模型目录；训练制品源、制品注册表和当前 Bundle 均不得继续发布它。

## 6. 工作流数据段

数据段名称是 `portal.workflows`，格式版本为 1。

Portal 上送完整已安装工作流身份：

```json
{
  "installed": [
    {"bundleId": "wf-bundle-2", "workflowId": "daily-coins", "version": "2.0.0"}
  ]
}
```

控制端返回当前被明确选择下发的完整工作流目标集；是否缺失、已安装未激活或已经激活由 Portal 在本地对账：

```json
{
  "workflows": [
    {
      "bundleId": "wf-bundle-2",
      "workflowId": "daily-coins",
      "version": "2.0.0",
      "name": "每日金币",
      "url": "https://control.example/workflow-packages/wf-bundle-2.json"
    }
  ]
}
```

控制端的包发布与选择下发分开：发布产生不可变签名包；`workflow-package select` 把某个版本选为该 `workflowId` 当前下发版本。未选择任何版本时返回空清单。

名称和 URL 只是发现信息。Portal 下载后必须验证固定公钥、签名、摘要、期望包 ID，以及签名包内的工作流 ID、版本和名称。任一不一致都拒绝整个包。验证前的响应信息不改变本地安装目录或激活状态。

工作流项目先下载、验签和安装缺失包；已存在的相同身份不重复下载。随后复用本机
`WorkflowActivationCoordinator` 执行安全激活门禁：签名包未过期、运行时能力和动作受支持、
每个 declared model 的精确版本与已安装制品摘要一致、目标 App 版本、屏幕比例、Android SDK
和设备条件满足。激活过程必须持有设备执行租约，运行中的工作流会使本轮保持“已安装未激活”，
不能并发切换。条件不满足的包保留安装记录，在下一次冷启动或 Upload now 重新检查；匹配且已经
激活的包直接算无需变化。同步绝不调用运行入口，也不绕过运行前观察与动作门禁。

## 7. 不包含的能力

- 不新增控制端远程启动、暂停或取消工作流的接口。
- 不把工作流塞入纯模型 Bundle。
- 不实现任意远程命令、脚本、反射插件或动态数据段注册。
- 不增加周期调度、后台轮询或安装后的即时回传。
- 不在本次修改工作流运行时的动作、恢复或模型推理规则。
