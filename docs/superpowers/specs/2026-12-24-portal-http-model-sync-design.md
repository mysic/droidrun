# Portal HTTP 纯模型 Bundle 同步规格

- 日期：2026-12-24
- 状态：业务范围已确认，供后续设计和实现使用
- 适用仓库：`droidrun` 控制端与 `droidrun-portal`

## 1. 目的

将 Portal 冷启动时的模型上报和模型下发迁移到普通 HTTP/HTTPS，并让模型分发成为独立业务，不再依赖工作流或旧的反向 WebSocket 连接。

本规格用于约束后续开发范围。未在本规格中明确要求的功能不得自行加入；第 8 节列出的未决事项在获得用户确认前也不得自行设计成既定契约。

## 2. 已确认的业务规则

1. Portal 只在以下两个动作中向控制端发送带正文的模型同步请求：
   - Portal App 冷启动；
   - 用户点击 **Upload now**。

   请求通过 HTTP/HTTPS 上送：
   - 当前屏幕分辨率；
   - 当前已经安装的模型清单。
   - 模型安装完成后不上报、不发送任何请求。
   - 用户在设置中确认模型同步地址时只发送 `HEAD` 请求测试地址连通性，`HEAD` 请求不携带正文，不触发模型同步或安装。

2. 控制端根据分辨率确定唯一命中的比例桶：
   - 必须覆盖所有 App；
   - 不检查手机是否安装了对应 App；
   - 不按设备身份做哈希分桶或灰度分配；
   - 选择哪个比例桶只由当前屏幕分辨率决定，不保存按设备分配的 Bundle。
   - 分辨率没有命中任何比例桶时返回 0 个 Bundle，不强行归入最接近的桶。

3. 控制端把适用模型与 Portal 上报的已安装模型做差集：
   - 手机已经安装的相同模型不重复下发；
   - 手机没有的适用模型全部下发；
   - 同一 App、同一比例桶只采用版本号最新的模型，旧版本不能满足新版本要求；
   - 版本号必须是规范的三段格式 `MAJOR.MINOR.PATCH`：每段不能有前导零；`MAJOR` 范围 `0..100`，`MINOR` 范围 `0..1000`，`PATCH` 范围 `0..10000`；不支持预发布版本；比较时逐段按整数大小比较，禁止按字符串排序。

4. Portal 安装新版本后的本地生命周期：
   - 模型分发和清理只属于模型包管理，与工作流执行、工作流激活或工作流模型切换无关；不得因为模型分发修改工作流逻辑；
   - 同一 App、同一比例桶的新版本必须依次完成下载、大小与 SHA-256 校验、ZIP 内容校验、安装到独立版本目录并确认新版本可用；在任何一步完成前都不得删除旧版本；
   - 新版本确认可用后，Portal 停用并删除该 App、该比例桶下所有旧版本，而不是只删除紧邻的一个旧版本；旧版本不再视为已安装或可用模型；
   - 清理失败时 Portal 必须在后续 App 冷启动时继续清理，直到该 App、该比例桶只保留当前版本；这不依赖服务端任务记录或 outbox；
   - 清理后，Portal 的已安装模型清单不再包含该 App、该比例桶的旧版本；
   - 清理范围只限同一 App、同一比例桶的旧版本，不得影响其他 App 或其他比例桶的模型；
   - 新版本下载、校验或安装失败时，不删除旧版本，旧版本继续保留并可使用；
   - 一个 Bundle 中包含多个 App 时，各 App 独立处理：成功的 App 安装新版本并清理旧版本，失败的 App 保留旧版本，不因一个 App 失败而回滚其他 App 已成功的安装。

5. 模型必须通过已签名 Bundle 下发：
   - 一个纯模型 Bundle 对应一个纵横比桶，内部包含这一相同比例桶下的模型集合；
   - Bundle 至少包含一个模型，允许只有一个 App 的模型；每个 App 在该 Bundle 中最多出现一次，且必须是该 App、该比例桶的最新版本；
   - 一次同步按屏幕分辨率命中一个比例桶；没有缺失模型时返回 0 个 Bundle，有缺失时返回该比例桶当前的 1 个 Bundle 引用；
   - Bundle 引用只负责定位控制端认可的 Bundle，不是可信的模型安装命令；
   - Portal 必须自行 GET Bundle 并验证签名；
   - Portal 只能从验签成功的 Bundle 中读取模型 URI、SHA-256、大小及兼容性等信息；
   - Portal 下载模型 ZIP 后必须校验大小、SHA-256 和包内容，再交给现有模型安装器安装。

6. 下次 Portal 冷启动时重新执行相同流程：
   - 再次上送分辨率和完整已安装模型清单；
   - 控制端根据最新清单重新计算差集；
   - 已安装成功的模型自然不再下发；
   - 上次下载或安装失败的模型仍然缺失，后续冷启动会再次返回对应比例桶的当前 Bundle；
   - Portal 验签后只下载仍缺失且未成功的模型，已经成功安装的其他 App 模型不会重复下载。

## 3. Bundle 必须是纯模型包

模型下发与工作流相互独立。新链路的签名 Bundle 是纯模型制品清单，不得包含工作流。

具体要求：

- Bundle 不得包含 `workflow` 字段、工作流定义或工作流标识。
- 不得继续把现有 `WorkflowRelease` 当作模型下发 Bundle。
- 模型 Bundle 只包含：
  - Bundle 自身身份；
  - 该 Bundle 对应的比例桶定义；
  - 一个或多个模型制品；
  - 验签所需的元数据；
  - 模型兼容性、下载和安装所需的元数据。
- 模型身份至少包含 `appId`、`modelId` 和 `version`，并与 Portal 上送的已安装模型身份使用同一语义。
- 纯模型 Bundle 只携带分发和安装真正需要的信息：`app_id`、`model_id`、`version`、runtime、ZIP URI、ZIP SHA-256、ZIP 大小、输入宽高、package format、平台和纵横比兼容范围。
- 纯模型 Bundle 不再携带 `app_versions` 或 `labels`；App 内类别等信息保留在 ZIP 内部的 `manifest.json` 中，由现有安装器读取。
- Bundle 至少包含一个模型，允许只有一个 App；同一个 App 在 Bundle 中最多出现一次，多个模型必须来自不同 App。
- 同一个 Bundle 内的所有模型必须具有相同的比例桶 ID、输入尺寸和纵横比范围。纵横比命中区间固定为下界包含、上界不包含的 `[min, max)`。
- 同一个 Bundle 内的不同 App 模型可以具有不同模型版本，因此 Bundle 顶层不得使用单一 `app_id` 或 `model_version`。
- 同一 App、同一比例桶存在多个版本时，只把版本号最新的模型放入当前 Bundle；版本号必须匹配 `(0|[1-9][0-9]{0,2}).(0|[1-9][0-9]{0,3}).(0|[1-9][0-9]{0,4})`，且 `MAJOR <= 100`、`MINOR <= 1000`、`PATCH <= 10000`，逐段按整数比较。
- 只有某个 App 在该比例桶下被选中的最新版本发生变化，才生成新的不可变 Bundle 并设为当前 Bundle；重复导入相同版本与相同摘要，或导入更旧版本，不改变当前 Bundle。
- 同一 `app_id + aspect_bucket + version` 已存在但 ZIP SHA-256、大小或关键模型元数据不一致时，必须作为冲突拒绝，不覆盖旧注册，不改变当前 Bundle。
- `models` 数组按 `app_id` 的字典序稳定排序，保证相同内容生成相同规范化载荷。
- 纵横比比较必须使用整数运算：`width * 1_000_000 >= height * min_ppm` 且 `width * 1_000_000 < height * max_ppm`，禁止使用浮点除法。训练配置中的小数范围转换为整数 PPM 时必须精确转换为整数，不能四舍五入或截断。
- 模型选择不读取工作流，也不读取设备灰度字段。
- 旧的工作流 Bundle 不得被当作纯模型 Bundle 接受。

现有实现中可复用的部分：

- 模型兼容性数据类型和校验思路；
- Canonical JSON、Ed25519 验签、可信公钥及跨语言测试向量；
- 现有模型 ZIP 下载、完整性校验和安装器；
- 旧链路中“按分辨率筛选所有适用模型，再减去已安装模型”这一行为参考。

必须调整的部分：

- 不能继续要求模型 Bundle 具备工作流字段；
- 不能把旧的 `VerifiedReleaseBundle` 工作流投影当作新模型 Bundle 的最终类型；
- 不能保留设备灰度选择算法。

### 3.1 注册与组包责任

已确认的职责边界：

- 训练脚本只负责训练并产出模型制品，不负责向控制端注册模型，也不负责生成或签名纯模型 Bundle。
- 注册由控制端负责。训练得到的每个 `App × aspectBucket` 模型都是一个独立模型制品，必须分别注册；同一 App 的多个比例桶模型不能合并成一条模型注册记录。
- 纯模型 Bundle 也由控制端负责生成和签名，不由训练脚本生成。
- 多个 App 的相同比例桶模型统一组成一个纯模型 Bundle，只对整个 Bundle 的模型清单生成并签名一次，不为每个模型分别生成 Bundle。
- 一个纯模型 Bundle 以比例桶为边界：同一个 Bundle 包含多个 App，但不得混入不同比例桶的模型；不同比例桶进入不同的纯模型 Bundle。
- 同一 App、同一比例桶存在多个已注册模型版本时，当前 Bundle 只选择版本号最新的模型；旧版本不能继续占据该 App 在当前比例桶 Bundle 中的位置。
- 出现同一 App、同一比例桶的更新版本后，控制端必须为该比例桶生成新的不可变 Bundle 并设置为当前 Bundle，不能修改已经签名的旧 Bundle。
- Bundle 内的每个模型继续保留自己的独立身份、URI、SHA-256、大小、输入尺寸和纵横比兼容范围；这些信息一起进入该 Bundle 的签名载荷。

例如，三个 App 分别训练出同一个 `portrait_416x896` 比例桶的模型：

```text
douyin__portrait_416x896@1.0.0
wechat__portrait_416x896@1.2.0
kuaishou__portrait_416x896@2.0.0
```

控制端必须分别注册三个模型制品，然后按相同的 `portrait_416x896` 比例桶把它们统一组成并签名一个纯模型 Bundle。不同 App 的模型版本可以不同。抖音的 `portrait_416x928` 模型、微信的 `portrait_416x928` 模型等其他 App 的相同比例桶模型组成另一个 `portrait_416x928` 纯模型 Bundle。

纯模型 Bundle 的签名载荷格式固定为：

```json
{
  "schema_version": 1,
  "bundle_type": "model_bundle",
  "bundle_id": "<该比例桶 Bundle 的不可变标识>",
  "aspect_bucket": {
    "id": "portrait_416x896",
    "input_width": 416,
    "input_height": 896,
    "aspect_ratio_min_ppm": 455000,
    "aspect_ratio_max_ppm": 473000
  },
  "created_at": "2026-12-24T06:00:00Z",
  "models": [
    {
      "app_id": "douyin",
      "model_id": "douyin__portrait_416x896",
      "version": "1.0.0",
      "runtime": "onnxruntime",
      "uri": "http://192.168.46.146:8000/models/models/douyin__portrait_416x896/1.0.0/model-package.zip",
      "sha256": "558156a48f184cd54ecf54b2d1a58f2c42f6d5b5453120351599a37eaa3b390f",
      "size_bytes": 3355482,
      "input_width": 416,
      "input_height": 896,
      "package_format": "vision-zip-v1",
      "compatibility": {
        "platforms": ["android"],
        "aspect_ratio_min_ppm": 455000,
        "aspect_ratio_max_ppm": 473000
      }
    }
  ]
}
```

以上只展示一个模型的 Bundle，允许只有一个 App；同一比例桶下存在多个 App 时，`models` 会增加其他 App 的独立模型制品。每个模型至少包含 `app_id`、`model_id`、`version`、下载与完整性字段以及兼容性字段。顶层不得包含 `app_id`、`model_version`、`workflow`、`channel` 或 `rollout_percent`。完整 JSON 文件另外携带 `key_id`、`payload_sha256` 和 `signature`；实际签名的内容是上述规范化载荷。

Portal 遇到以下任一情况必须拒绝整个 Bundle，不下载、不安装其中任何模型：

- JSON 无法解析、存在重复键或包含非法字段；
- `payload_sha256` 与规范化载荷不一致；
- 未知或不受信任的 `key_id`，或 Ed25519 验签失败；
- `bundle_type` 不是 `model_bundle`，或 `schema_version` 不受支持；
- `bundle_id` 与同步响应给出的引用不一致；
- `aspect_bucket` 缺少 ID、输入宽高或纵横比范围，或范围不是合法的 `0 < min < max <= 1000000`；
- 当前分辨率没有落入该 Bundle 的 `aspect_bucket` 范围；
- `models` 为空；
- `models` 中同一个 App 出现多次，或模型兼容性中的平台、输入尺寸、纵横比范围与 Bundle 的比例桶定义不一致；
- 任何模型缺少 URI、SHA-256、大小、版本、runtime、`vision-zip-v1` 包格式或 Android 兼容性信息；
- 任何模型 URI 不是合法的 HTTP(S) 下载地址，或 SHA-256、大小字段非法；
- 出现 `workflow`、工作流标识、`channel` 或 `rollout_percent` 等非纯模型 Bundle 字段。

### 3.2 控制端开发范围：自动导入注册与纯模型 Bundle 生成

本次控制端要交付的完整功能是“自动导入注册、按比例桶批量组织多个 App 的模型以及纯模型 Bundle 的生成和签名”。该功能必须完整覆盖：

- 从训练产物自动发现并导入模型信息；
- 分别批量注册训练产物中的每个 `App × aspectBucket` 模型制品；
- 以比例桶的 ID、输入尺寸和纵横比范围为依据，将多个 App 的相同比例桶已注册模型组成一个纯模型 Bundle；
- 对纯模型 Bundle 清单进行一次签名；
- 保存和查询可下发给 Portal 的纯模型 Bundle。

现有的 `register_model()` 只是可复用的单制品写入底层能力，不能作为本次功能的替代品。新增流程必须在控制端内完成上述五个环节，不交给训练脚本，也不要求操作人员逐个模型手工注册或手工组包。

### 3.3 训练完成到可下发模型的自动链路

训练和控制端注册当前是断开的，本次必须新增以下自动链路：

```text
训练脚本完成一个 App × aspectBucket 任务
  -> 原子写出模型 ZIP、manifest.json 和 report.json
  -> 控制端自动扫描训练产物目录
  -> 校验产物完整性并自动注册模型
  -> 将可下载 ZIP 原子发布到 package_root
  -> 按 aspectBucket 重新计算该比例桶的当前纯模型 Bundle
  -> 若内容变化则签名并保存新的不可变 Bundle
  -> 更新该比例桶的当前 Bundle
  -> Portal 下一次冷启动或 Upload now 时即可取得该 Bundle
```

目录配置与职责：

```yaml
control_plane:
  package_root: ~/.local/state/droidrun/public
  package_base_url: http://192.168.46.146:8000/models
  training_artifacts_root: ../artifacts/models
```

- `training_artifacts_root` 是控制端私有读取的训练产物目录，不能直接作为公开下载目录。
- 训练脚本的新默认输出目录取自 `control_plane.training_artifacts_root`；显式 `--output-root` 只能覆盖训练输出，控制端仍只扫描配置指定的目录。
- `package_root` 继续作为公开下载目录。纯模型 Bundle 指向的模型 `uri` 必须指向 `package_root` 中已经原子发布完成的 `model-package.zip`。

自动扫描不增加文件监控服务、定时 Worker 或后台轮询。控制端只在两个时机执行扫描：

- 控制端服务启动时；
- 处理模型同步请求或查询可下发 Bundle 之前。

因此训练在控制端运行期间完成时，下一次 Portal 冷启动、Upload now 或控制端查询会自动导入；不需要人工逐项注册或组包。

每个训练产物必须按以下规则导入：

1. 只处理位于 `training_artifacts_root` 下、结构完整且 `report.json` 表示训练成功、文件校验通过的目录；正在训练、缺少 ZIP、缺少 manifest 或路径越界的产物跳过并记录错误。
2. 从训练报告和 `manifest.json` 读取并交叉验证 `app_id`、`model_id`、版本、runtime、输入宽高和 `aspectBucket`；两处身份不一致时拒绝该产物。
3. 版本必须符合本规格的语义版本格式。
4. 对 `model-package.zip` 实际计算 SHA-256 和大小，并与训练报告一致；验证 ZIP 内 `manifest.json` 与外层 manifest 一致，验证包内模型文件与 manifest 声明的摘要一致。
5. 将比例范围精确转换为整数 PPM，确认 `0 < min < max <= 1000000`。
6. 以 `app_id + aspect_bucket + version` 为不可变身份注册单个模型；相同身份、相同摘要和元数据的重复扫描幂等忽略；相同身份但摘要或关键元数据不同则作为冲突拒绝。
7. 将 ZIP 以原子方式放到 `package_root/models/<model_id>/<version>/model-package.zip`，确认目标可读后才允许进入 Bundle。
8. 按比例桶读取每个 App 在该桶下的最新版本，按 `app_id` 排序并组成 Bundle；仅当被选中的模型内容相对当前 Bundle 发生变化时才生成新 Bundle。
9. 新 Bundle 必须先完成规范化、签名和原子保存，再更新该比例桶的当前 Bundle；保存失败时继续使用旧的当前 Bundle。

单个训练产物损坏或冲突时，不得影响其他有效产物的导入，也不得破坏已经存在的当前 Bundle。

## 4. Portal 执行流程

```text
Portal 冷启动或用户点击 Upload now
  -> 收集当前屏幕分辨率和完整已安装模型清单
  -> 通过 HTTP/HTTPS 上送
  -> 控制端按分辨率确定命中的唯一比例桶
  -> 没有命中任何比例桶时返回 0 个 Bundle
  -> 控制端读取该比例桶当前包含多个 App 模型的已签名纯模型 Bundle
  -> 将该 Bundle 中的模型与已安装清单做差集
  -> 无缺失时返回 0 个 Bundle；有缺失时返回该比例桶当前的 1 个 Bundle 引用
  -> Portal GET 该 Bundle
  -> Portal 按第 3 节的拒绝条件完整验签并校验 Bundle、比例桶和模型
  -> 只从验签后的 Bundle 读取模型 URI、SHA-256、大小和兼容性
  -> Portal 从 Bundle 中筛选出自己仍缺少的模型，各 App 独立安装
  -> 对每个 App：下载 ZIP，校验大小、SHA-256 和包内容
  -> 对每个 App：安装到独立的新版本目录并确认新版本可用
  -> 该 App 成功后：停用并删除该 App、同一比例桶下的所有旧版本
  -> 该 App 失败时：保留该 App 的旧版本，不影响其他 App
  -> 旧版本删除失败时：后续 App 冷启动继续清理
  -> 下次冷启动重新上报完整已安装模型清单
```

Portal 不得把同步响应中的 URL、摘要或安装动作直接当作可信安装指令。可信模型信息必须来自验签后的纯模型 Bundle。

用户安装模型完成后不得自动再次上报或发送任何网络请求。用户点击 Upload now 时使用与冷启动完全相同的带正文同步流程。用户在设置中确认地址时只向该地址发送不带正文的 `HEAD` 请求测试连通性；`HEAD` 的成功响应不得被解析为 Bundle 同步结果，也不得触发模型下载或安装。

### 4.1 HTTP 同步接口开发契约

以下事项已经由需求方确认，可作为 `droidrun` 控制端与 `droidrun-portal` 的共同实现契约。

#### 4.1.1 地址与路由

- Portal 复用现有 `deviceReportAddress`，保存为完整 HTTP(S) 端点，不增加第二套模型同步地址配置。
- 控制端同步端点为 `package_base_url + "/sync"`。
  - 示例：`package_base_url = http://192.168.31.137:8000/models`；
  - 同步端点：`http://192.168.31.137:8000/models/sync`。
- 不恢复旧的 `/portal/v1/sync` 契约。
- 冷启动和 Upload now 向该端点发送带正文 `POST`。
- 设置中确认地址只向该端点发送无正文 `HEAD`，不触发模型扫描、下载或安装。
- 控制端将动态 `POST`/`HEAD` 路由接入现有 HTTP 服务生命周期，不新增平行服务器。

#### 4.1.2 POST 请求

- `Content-Type: application/json; charset=utf-8`。
- 复用现有 Device Report JSON 和 camelCase 字段，不增加新的 `schemaVersion`。

```json
{
  "deviceId": "portal-device-1",
  "deviceName": "Pixel",
  "resolution": {
    "width": 1080,
    "height": 2400
  },
  "models": [
    {
      "appId": "douyin",
      "modelId": "douyin__portrait_416x896",
      "version": "1.0.0",
      "engine": "onnxruntime"
    }
  ]
}
```

- `models` 必须是 Portal 当前完整已安装模型清单。
- `X-Device-ID` 必须存在，且必须与请求体中的 `deviceId` 一致。
- `deviceId` 只用于请求关联与认证校验，不参与比例桶选择、Bundle 分配或灰度。

#### 4.1.3 POST 响应

- 成功状态固定为 `200 application/json`。
- 无比例桶命中或无缺失模型时返回 0 个 Bundle：

```json
{
  "bundles": []
}
```

- 有缺失模型时只返回该比例桶当前 Bundle 的 1 个引用：

```json
{
  "bundles": [
    {
      "bundleId": "portrait_416x896_immutable_id",
      "url": "http://192.168.31.137:8000/models/model-bundles/portrait_416x896_immutable_id.json"
    }
  ]
}
```

- `url` 必须是完整 HTTP(S) 绝对地址。
- `bundleId` 必须与 GET 到的纯模型 Bundle 中已签名 `bundle_id` 一致。
- Portal 不得把同步响应当作安装指令。只有下载 Bundle 并完整验签后，才可读取模型 URI、SHA-256、大小和兼容信息。

#### 4.1.4 认证

> 2027-01-01 更新：正式 Portal 同步已按 `2027-01-01-portal-control-sync-design.md` 的 4.1 节改用按设备首次注册和独立 Token。当前正式组合根不再读取 `DROIDRUN_CONTROL_SYNC_TOKEN`；以下预共享 Token 仅保留为初版纯模型 `/sync` 的兼容说明，不得用于新 Portal 注册或回退认证。

- 同步 `POST` 与 `HEAD` 复用现有请求头：
  - `Authorization: Bearer <reverseConnectionToken>`；
  - `X-Device-ID`；
  - `X-Device-Name`；
  - `X-Device-Country`。
- 控制端从 `DROIDRUN_CONTROL_SYNC_TOKEN` 读取预共享 token，并以常量时间方式比较完整 Bearer token。
- 缺少 token、token 不匹配时返回 `401`。
- `X-Device-ID` 缺失或与请求体中的 `deviceId` 不一致时返回 `400`。
- token 只认证同步 `POST/HEAD`。公开 Bundle JSON 和模型 ZIP 的 GET 不要求同步 token，内容可信分别依赖 Bundle Ed25519 签名和 ZIP SHA-256/大小/内容校验。

#### 4.1.5 HEAD 与错误语义

- `HEAD` 成功返回 `204 No Content`，无响应正文。
- `HEAD` 只验证端点、认证和服务可达性，不执行训练产物扫描、比例桶选择、Bundle 查询、模型下载或安装。
- `POST` 非成功状态返回 JSON：

```json
{
  "error": {
    "code": "invalid_request",
    "message": "sync request is invalid"
  }
}
```

- `400 invalid_request`：Content-Type、JSON、请求字段或设备头非法。
- `401 unauthorized`：Bearer token 缺失或不匹配。
- `413 payload_too_large`：同步请求超过服务端配置的大小上限。
- `500 internal_error`：控制端内部错误。
- `503 sync_unavailable`：自动扫描、当前 Bundle 查询或公开产物状态暂不可用。
- Portal 以 HTTP 状态判断成功或失败；`message` 只用于日志/UI，不作为机器协议分支。

#### 4.1.6 Bundle URL 定位

- 纯模型 Bundle 文件位于 `package_root/model-bundles/<bundle_id>.json`。
- 对外绝对 URL 为 `package_base_url/model-bundles/<bundle_id>.json`。
- 现有工作流 Bundle 继续位于 `package_root/releases/<bundle_id>.json`，不得与纯模型 Bundle 共用语义目录。
- 纯模型 Bundle 使用现有原子发布能力，但必须使用独立的纯模型类型与签名载荷。
- 模型 ZIP 继续位于公开 `package_root`；具体路径身份约束由后续身份契约确定。

## 5. 明确不做的功能

以下内容不属于本次开发范围：

- 不恢复或依赖旧反向 WebSocket 模型下发；
- 不做周期同步；
- 不做 WorkManager 周期或持久化调度；
- 不做文件监控、目录轮询或控制端后台定时扫描；
- 不在模型安装完成后自动上报或自动发起任何网络请求；
- 用户确认地址时只做 `HEAD` 连通性测试，不发送带正文的模型同步请求；
- 不做持久化 outbox；
- 不做安装结果回报接口；
- 不做服务端安装结果幂等表；
- 不做设备分配历史表；
- 不做设备灰度、哈希分桶或 rollout 百分比；
- 不按设备身份保存或分配 Bundle；Bundle 只由分辨率命中的比例桶决定；
- 不根据手机是否安装某个 App 过滤模型；
- 不把工作流写入模型 Bundle；
- 不因模型分发修改工作流的执行、激活或切换逻辑。

服务端无需维护一份与手机真实状态竞争的“应该安装什么”的持久任务表。手机上报的完整已安装模型清单是下一次对账的依据。

## 6. 现有可复用基础

开发必须优先复用现有能力，不得重新搭建平行系统：

- Portal 已有冷启动设备上报运行时，已经能够收集分辨率和本机模型清单；
- Portal 已有 HTTP 客户端、模型下载器和模型安装器；
- 控制端已有可复用的底层模型写入能力：`ControlPlaneService.register_model()` 接收一个模型制品并写入控制端存储，CLI 入口为 `droidrun control model register model.json`；
- 控制端旧 WebSocket 实现中的模型目录筛选逻辑体现了“按分辨率返回所有缺失模型”的业务语义，可以作为行为参考，但新链路不得依赖旧 WebSocket 服务；
- 本轮保留的纯模型兼容性元数据、规范化 JSON 和 Ed25519 验签能力可以在清理工作流类型后复用；
- 现有模型 ZIP 格式和安装后的模型清单是差集计算和失败后重新下发的依据。

现有 `register_model()` 只解决“写入一个模型制品”，不是本次要求的完整功能。控制端尚未实现训练产物的自动发现与导入、按比例桶跨 App 组包、纯模型 Bundle 的签名、保存和查询；现有的 `publish_bundle()` 仍绑定工作流，不能用来说明纯模型 Bundle 已经实现。

复用旧逻辑不等于照搬旧架构。新链路必须独立于反向 WebSocket。

## 7. 验收条件

实现至少必须证明以下行为：

1. Portal 只在 App 冷启动和用户点击 Upload now 时通过 HTTP/HTTPS 上送分辨率和完整已安装模型清单，不打开反向 WebSocket。
2. 控制端返回该分辨率下所有 App 的适用缺失模型，不要求手机已经安装对应 App。
3. 手机已安装的相同模型不会重复下发。
4. 同一 `appId`、`modelId` 的旧版本不会阻挡新版本下发。
5. 一个分辨率命中一个比例桶；无缺失模型时同步返回 0 个 Bundle，有缺失时只返回该比例桶当前的 1 个 Bundle 引用。
6. 返回的 Bundle 是纯模型包，不包含工作流。
7. Portal 在下载模型前验证 Bundle 签名和 Bundle 身份。
8. Bundle 验签失败或内容被篡改时，不下载、不安装其中的模型。
9. 模型 ZIP 大小、SHA-256 或内容校验失败时，不安装模型。
10. 成功安装的模型在下一次冷启动时不再下发；下载或安装失败的模型下一次仍会下发。
11. 系统不产生周期同步、outbox、安装结果上报、设备分配历史或灰度桶行为。
12. 工作流相关 Bundle 和模型相关纯 Bundle 使用不同的语义，不能互相冒充。
13. 控制端能够从训练产物自动发现并导入模型信息，不需要逐个模型手工填写或注册。
14. 训练产物中的每个 `App × aspectBucket` 模型都会被控制端识别为独立模型制品并分别注册。
15. 多个 App 在同一个比例桶下的已注册模型会被组织成同一个纯模型 Bundle；不同比例桶必须进入不同的 Bundle，同一 Bundle 内的不同 App 可以具有不同模型版本。
16. Bundle 内所有模型具有相同的比例桶 ID、输入尺寸和纵横比范围；签名覆盖 Bundle 的比例桶定义以及全部模型制品及其下载和兼容性信息。
17. 签名后的纯模型 Bundle 会被保存并可查询，查询结果能够用于向 Portal 返回该比例桶当前可下载的 Bundle 引用。
18. 纯模型 Bundle 顶层不包含 `app_id`、`model_version`、`workflow`、`channel` 或 `rollout_percent`；App 和版本只存在于各模型制品中。
19. 版本号只接受无前导零的 `MAJOR.MINOR.PATCH`，范围为 `MAJOR 0..100`、`MINOR 0..1000`、`PATCH 0..10000`，不支持预发布版本；最新版本按三段整数依次比较，不能使用字符串排序。
20. 同一 App、同一比例桶注册多个版本时，当前 Bundle 只包含版本号最新的模型；出现更新版本后生成新的不可变 Bundle 并将其设为当前 Bundle；重复导入相同版本与摘要或导入旧版本不改变当前 Bundle。
21. Portal 遇到第 3 节列出的任一非法 Bundle 情况时拒绝整个 Bundle，不下载、不安装其中任何模型。
22. 同一 App、同一比例桶的新版本安装成功后，Portal 停用并删除该 App、该比例桶的所有旧版本，后续已安装模型清单不再上报旧版本。
23. 新版本下载、校验或安装失败时，Portal 不删除旧版本，旧版本仍可使用。
24. 旧版本清理只影响同一 App、同一比例桶，不删除其他 App 或其他比例桶的模型。
25. 一个 Bundle 有多个 App 时，各 App 独立安装；成功的 App 安装新版本并清理旧版本，失败的 App 保留旧版本，不影响其他 App。
26. 旧版本删除失败时，Portal 在后续 App 冷启动时继续清理，不需要周期 Worker、服务端任务表或 outbox。
27. 分辨率没有命中任何比例桶时返回 0 个 Bundle；允许只有一个 App 的模型组成 Bundle。
28. 模型安装完成后 Portal 不自动上报、不发送任何网络请求；用户确认同步地址时只发送不带正文的 `HEAD` 请求，不触发模型同步或安装。
29. 比例桶命中采用 `[min, max)`，使用整数交叉乘法判断；训练小数范围精确转换为整数 PPM，不做浮点除法、四舍五入或截断。
30. Bundle 中 `models` 按 `app_id` 字典序稳定排序；相同版本与摘要重复导入不改变 Bundle；相同 App、比例桶、版本但 ZIP 摘要、大小或关键元数据不同必须作为冲突拒绝。
31. 控制端能在服务启动及处理模型同步/查询前自动扫描 `training_artifacts_root`，校验完整训练产物、注册模型、原子发布 ZIP、按比例桶重建并签名 Bundle，无需人工注册或组包；不运行文件监控或后台定时扫描。
32. 单个损坏或冲突训练产物不影响其他有效产物导入，也不破坏已存在的当前 Bundle。

## 8. 尚未确认的实现细节

以下事项尚未确认，开发前必须明确，不能从旧计划中沿用：

- 控制端纯模型 Bundle 的签名密钥配置与密钥轮换流程；
- 比例桶当前 Bundle 在控制端存储中的权威定位方式；
- `bundle_id` 的具体生成规则、比例桶内容变化后生成新 Bundle 的不可变标识规则，以及 `schema_version` 的后续升级策略；
- 旧工作流 Bundle 的兼容策略与迁移方式。

第 4.1 节中的路由、JSON、认证、HEAD、错误语义和 Bundle URL 定位已经确认，属于正式开发契约，不再列为未决事项。

在其余事项确认前，不得恢复此前删除的 `/portal/v1/sync` 契约、outbox、周期 Worker、灰度分配或单 Bundle assignment 设计。
