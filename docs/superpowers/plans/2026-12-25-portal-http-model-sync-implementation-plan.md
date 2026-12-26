# Portal HTTP 纯模型 Bundle 同步实施计划

- 日期：2026-12-25
- 状态：待审核
- 适用仓库：`droidrun` 控制端与 `droidrun-portal`
- 权威规格：[Portal HTTP 纯模型 Bundle 同步规格](../specs/2026-12-24-portal-http-model-sync-design.md)
- 原则：纯模型分发独立于旧 `WorkflowRelease`；复用现有 HTTP、静态文件服务、SQLite、Canonical JSON、Ed25519、ZIP 下载器和安装器，不新增平行服务器或第二套 JSON/ZIP 处理系统。

## 1. 已确认基础契约

路由、POST/HEAD、请求/响应 JSON、认证、错误语义和 Bundle URL 定位已确认，权威内容位于规格第 4.1 节。本计划不得重复定义这些字段；实现冲突时以规格为准。

## 2. 总体依赖顺序

1. 冻结身份、比例桶、旧模型兼容和信任根契约。
2. 冻结 Bundle 条目与 ZIP manifest 的逐字段映射。
3. 实现控制端训练产物导入、注册、ZIP 发布和纯模型 Bundle 组包。
4. 实现 Portal 纯模型 verifier、大小/内容/身份校验和安装生命周期状态。
5. 实现活动模型交接与旧版本清理恢复。
6. 接入规格第 4.1 节的 HTTP 契约和多 App 协调器，拆除安装完成自动上报。

每个阶段必须独立可测试、可回滚。不得先修改目录布局或删除逻辑，再补协议类型。

### 2.1 问题与开发文档映射

| 问题 | 状态 | 开发计划 |
|---|---|---|
| 1. HTTP 路由、JSON、认证、Bundle URL、错误语义 | 契约已确认 | 本节 2.2；权威字段见规格 4.1 |
| 2. 新版本确认可用与崩溃恢复 | 候选设计待审核 | 第 3.1 节 |
| 3. Bundle 元数据与 ZIP 身份绑定 | 候选设计待审核 | 第 3.2 节 |
| 4. 注册/发布/Portal 身份不一致 | 候选设计待审核 | 第 4.1 节 |
| 5. 比例桶唯一命中 | 候选设计待审核 | 第 4.2 节 |
| 6. 活动模型交接与旧版本清理 | 候选设计待审核 | 第 6 节 |
| 7. 训练产物自动导入 | 候选设计待审核 | 第 5 节 |
| 8. 旧模型兼容与迁移 | 候选设计待审核 | 第 7 节 |
| 9. 信任根与传输策略 | 候选设计待审核 | 第 8 节 |
| 10. 多 App 同步边界 | 候选设计待审核 | 第 9 节 |

除问题 1 外，本计划中的类型、状态名、存储位置、模块名和函数职责均为候选实现，必须在对应决策审核后才可升级到正式规格或开始实现。

### 2.2 问题 1：HTTP 同步接口实现蓝图

权威契约见规格第 4.1 节。本节只说明现有 Codebase 的接入位置，不重新定义路由、字段或状态码。

**当前控制点**

- `droidrun/control_plane/package_server.py` 的 `PackageFileServer` 和 `_PackageRequestHandler` 目前只处理静态 GET/HEAD。
- `droidrun/cli/tui/__init__.py` 的 `run_tui()` 是当前包服务器生命周期入口。
- `droidrun/control_plane/service.py` 的 `ControlPlaneService` 是控制端模型、Bundle 和查询业务入口。
- Portal 的 `DeviceReportRuntime` 当前覆盖冷启动、Upload now 与安装完成回调；`DeviceReportUploader` 只执行 POST，并丢弃响应正文。
- `SettingsActivity.setupDeviceReportSettings()` 当前在确认地址时触发自动上传。

**控制端改动顺序**

1. 在 `package_server.py` 增加精确路径分发：同步路径由现有 path prefix 和规格 4.1 的 `/sync` 组合；非该路径继续走静态文件解析。
2. 为 handler 注入一个同步业务回调和只读 token 校验依赖，不把业务逻辑写进 `BaseHTTPRequestHandler`。
3. 在 `service.py` 增加同步查询入口：触发导入扫描、按请求分辨率选择桶、计算已安装差集、返回 0/1 个 Bundle 引用。
4. 在 `run_tui()` 中用同一个 `PackageFileServer` 实例挂接 handler、service 和生命周期，不启动第二个端口/线程服务器。
- HTTPS 公共地址不能直接作为本地监听地址：新增本地 HTTP 监听配置；公开地址继续用于生成链接和反向代理配置。
- 反向代理将 `/models/sync` 的 HEAD/POST 和静态制品路径转发到同一个本地 PackageFileServer 实例；代理不得绕过同步 handler 或启动第二套路由。
- 若需要无交互常驻，复用相同服务器实现另批准一个启动入口，不新建第二个包服务器。
5. 从 `DROIDRUN_CONTROL_SYNC_TOKEN` 读取 token；服务端 token 缺失或为空时，静态文件服务可继续运行，但同步 HEAD/POST 必须 fail closed，不得退化为匿名端点。
6. HEAD 只做认证与服务可达性，不调用 service 的扫描或 Bundle 查询。

该缺失 token 行为是实现候选，最终需与 Gate 5 的部署错误语义一起审核；不能修改规格 4.1 已确认的认证要求。

**Portal 改动顺序**

1. 保留 `DeviceReportPayload` 字段和 `deviceReportAddress` 完整端点语义。
2. 将 `DeviceReportUploader` 扩展为两个明确操作：`head` 与 `syncPost`；POST 必须返回可解析响应正文，HEAD 不解析业务响应。
3. `DeviceReportRuntime` 的冷启动和 Upload now 只调用 `syncPost`；设置地址确认只调用 `head`。
4. 解除 `VisionRuntimeFactory -> DeviceReportRuntime.onModelInstalled()` 的网络回调，避免安装后自动发请求。
5. 2xx、401/400/413/5xx/网络错误分别保持为稳定的 Portal 本地结果；UI 不以错误 message 做机器分支。

**测试**

- `droidrun/tests/test_package_server.py`：POST/HEAD 路由、Bearer 校验、device ID 校验、请求大小上限、HEAD 无 service 调用、静态 GET/Range 回归。
- `droidrun/tests/test_control_plane.py`：0/1 Bundle 选择、缺失模型差集、不读取设备分桶字段。
- `DeviceReportTest.kt`：完整地址、POST/HEAD 方法、请求头、200 空结果、1 个引用、错误体与响应解析。
- Settings/runtime 测试：确认地址只 HEAD；冷启动和 Upload now 使用 POST；安装后无 HTTP 调用。

## 3. 状态与真相源

### 3.1 新版本生命周期

目标是消除“目录已提交但尚未确认可用”与已安装清单之间的歧义。

- 在 `vision/store` 增加最小持久生命周期记录，避免新增 Portal SQLite 数据库。
- 推荐使用版本目录内的原子状态文件。
- 状态至少区分 `staging`、`committed`、`verified`、`current`、`pending_cleanup`。
- `FileModelCatalog.commit()` 后只形成 `committed`。
- Bundle/ZIP 身份复核和目录文件校验完成后才原子写入 `verified`。
- 只有 `verified/current` 的模型进入完整已安装上报清单。
- 冷启动或下一次同步前恢复可验证的中间态；状态与目录冲突的版本不得删除仍可用旧版本。
- `DeviceReportRuntime` 从 Catalog 的可上报视图读取，保留现有 resolution/models JSON 结构。

**当前 Codebase 控制点**

- `FileModelCatalog.list()` 以目录存在和 manifest 可读为已安装，`find()` 才校验文件摘要；`commit()` 原子移动 staging 目录到最终目录。
- `DefaultVisionModelManager.commitAndMarkReady()` 在目录 commit 后将 job 置为 READY；当前 job repository 是内存态。
- `ModelCatalog` 目前只有 `list/find/commit`，没有生命周期查询、删除或 current 选择。

**候选类型与状态转移**

```text
staging -> committed -> verified -> current -> pending_cleanup -> removed
                 \-> failed verification
```

- `staging` 只存在安装 staging root，不参与 Catalog list。
- `committed` 表示目录原子落盘，但不得上报、不得用于清理旧版本。
- `verified` 表示 ZIP 身份、大小、SHA-256、内容和 manifest 映射已全部通过。
- `current` 表示该 App/桶用于下一次上报与差集的版本。
- `pending_cleanup` 表示版本已不再 current，但目录/资源仍待删除。
- 状态文件写入采用临时文件 + 原子 replace；失败不得改变旧状态。

**改动清单**

- `VisionPorts.kt`：为 `ModelCatalog` 增加生命周期读取和原子状态更新的最小接口；不要把 UI/install job 状态放进 Catalog。
- `FileModelCatalog.kt`：增加状态文件解析、可上报过滤、按 App/桶查询与删除前身份校验。
- `DefaultVisionModelManager.kt`：commit 后持久化 committed；Bundle/ZIP/manifest 复核后写 verified/current；失败时保留旧 current。
- `DeviceReportRuntime.kt`：只读取 Catalog 的 verified/current 视图。
- `VisionRuntimeFactory.kt`：只注入 Catalog/状态存储，不引入第二个数据库。

**恢复规则**

- `committed` 状态必须关联持久化证据：已验签 Bundle 的引用/摘要、目标模型条目的规范化载荷、原始 ZIP SHA-256、精确大小以及提交前的目录 manifest 摘要。
- 推荐使用目录外生命周期记录保存这些证据，避免向已校验的模型目录加入额外状态文件并破坏现有严格文件集校验。
- 进程重启后，先读取证据和目录；证据完整且所有映射仍一致时，才允许晋升为 `verified/current`。
- 证据缺失、ZIP 摘要无法恢复或 Bundle 条目无法比对时：不得晋升为 `verified/current`；保留旧 `current`，保留新目录并标记待重新验证，不删除旧版本。
- 状态文件缺失时不得猜测已验证；只有重新获取 Bundle、重新下载并完整校验后才能晋升。
- `current` 与已存在的更高版本冲突时，以严格 SemVer 和已持久化生命周期为准，迟到旧任务不得回退新 current。

待审核决策：`verified` 是否只表示 ZIP、manifest 和文件哈希验证完成，还是还必须成功构造 detector。推荐不强制加载 detector，避免同步过程改变当前推理状态。

验证场景：commit 后崩溃、verified 写入前崩溃、current 切换前崩溃、状态文件缺失/损坏、目录已存在重试、并发 list/commit/cleanup，以及同一 App/桶旧任务迟到。

### 3.2 Bundle 与 ZIP 绑定

- 新增独立 `ModelBundleVerifier` 和纯模型不可变类型。
- 复用 `CanonicalJson`、Ed25519 和现有异常风格，不修改旧 `ReleaseBundleVerifier` 的 workflow 语义。
- 严格字段白名单；先拒绝重复键，再校验 `payload_sha256`、公钥、签名、`bundleId` 和业务约束。
- 验签后只消费 verifier 返回的不可变模型条目。
- 下载请求增加 `expectedSizeBytes`，检查 Content-Length（若存在）并最终严格比较实际下载字节数。
- `DefaultModelPackageInstaller` 继续完成 ZIP 内容和文件哈希验证。
- Catalog commit 前比较 Bundle 条目与 staging manifest 的 `appId`、`modelId`、`version`、runtime/engine、输入尺寸、bucket ID、PPM 范围、平台和 `package_format`。
- 任一字段不一致时该 App 安装失败并保留旧版本。

**签名与安装边界**

- 新增 Portal `ModelBundleVerifier`，输入为响应正文、预期 bundle ID、当前分辨率和 pinned key 集合；输出为不可变 `VerifiedModelBundle`。
- `VerifiedModelBundle` 只能在本 verifier 成功后构造，不允许下载器、安装器或 UI 从原始 JSON 再读取可信字段。
- Bundle 全体校验在任何模型下载前完成；一个 App 条目非法导致整 Bundle 拒绝，不进入逐 App 失败隔离。
- 通过整 Bundle 校验后，每个模型独立下载；单个 ZIP 校验失败只影响该 App。

**候选字段映射**

| Bundle | ZIP manifest | 规则 |
|---|---|---|
| `app_id` | `app.id`，历史回退仅可用 `metadata.appId` | 完整相等 |
| `model_id` | `modelId` | 完整相等 |
| `version` | `version` | SemVer 三段完整相等 |
| `runtime` | `engine` | 完整相等 |
| `input_width/height` | `input.width/height` | 完整相等 |
| bucket ID/PPM | `aspectBucket` | ID、尺寸、范围一致 |
| `size_bytes` | ZIP 文件实际大小 | 下载字节数严格相等 |
| `sha256` | ZIP 文件实际摘要 | 严格小写摘要相等 |
| `package_format`/平台 | 现有 manifest 字段或新字段 | 先审核映射，再实现 |

**提交前不可绕过的 Gate**

- 先完成整 Bundle 签名和业务校验；整包失败不得进入任何模型下载。
- 下载后同时校验实际字节数和 SHA-256；任一失败不得解压或提交。
- 解压后校验 ZIP 内容、manifest 和包内文件摘要；之后再与已验签 Bundle 条目逐字段比对。
- 比对成功后才允许进入 Catalog `committed/verified` 状态；失败保留旧目录和旧 `current`，清理临时 staging。
- 原始 ZIP 可在提交前删除或保留缓存，但不能以目录存在作为重新验证证据；恢复所需的 Bundle 条目和摘要必须来自持久化证据。

**改动清单**

- 新增 verifier/verified type 文件，独立于 `ReleaseBundleVerifier` 的 workflow 类型。
- `VisionModelTypes.kt`：`ModelDownloadRequest` 增加 `expectedSizeBytes`；只在同步调用路径传入，手动安装可保持兼容默认值。
- `OkHttpModelDownloader.kt`：Content-Length 若存在必须与预期大小一致；最终以实际字节数严格比较。
- `DefaultModelPackageInstaller.kt` 或 manager commit 前：增加验证条目到 `StagedModelPackage.manifest` 的纯比较函数。
- 新的比较函数只返回稳定领域错误，不读取或写网络状态。

**测试**

- `ModelBundleVerifierTest`：重复键、非法字段、旧 workflow 包、unknown key、错误签名、错误 bundle ID、重复 App、桶/分辨率不匹配。
- `OkHttpModelDownloaderTest`：Content-Length 与实际大小均严格检查，redirect 后仍校验。
- `DefaultModelPackageInstallerTest`/manager test：每个映射字段逐项篡改，失败不 commit，staging 清理，旧 current 保留。

待审核决策：ZIP manifest 是否显式增加 `package_format` 和平台信息；若不增加，应定义从现有 manifest 字段的推导规则。

验证场景：大小差 1 字节、SHA 正确但身份字段不一致、URI 篡改、未知字段、重复键、未知 key、重复 App、跨桶字段不一致。

## 4. 身份与比例桶

### 4.1 模型身份

- 权威制品身份：`app_id + aspect_bucket_id + version`。
- 当前推荐基线：保留方案 A 的低迁移成本，但必须先消除拼接歧义。Agent 不得直接实现没有冲突约束的 `app_id + "__" + aspect_bucket_id` 拼接。
- 推荐约束二选一：限制 `app_id` 和 `aspect_bucket_id` 中不得出现 `__`，或改为由长度前缀、Base64URL 或显式编码组成无歧义的 `model_id`；现有默认配置不含 `__` 时方案可先兼容历史目录。
- 导入时同时校验正式身份与 `model_id` 映射。
- 同一 `model_id/version` 映射到其他 App/桶时立即冲突。
- Bundle、上报和差集继续使用 `appId/modelId/version/engine`，Bucket 由经验证的正式 `model_id` 映射恢复。
- 旧目录只读兼容，不强制重命名。

**候选方案 A：低迁移成本**

- 正式约束 `model_id = app_id + "__" + aspect_bucket_id`。
- 控制端 store 继续使用 `(model_id, version)` 物理主键，同时保存并校验 `app_id/aspect_bucket_id` 唯一映射。
- 发布路径继续是 `models/<model_id>/<version>/model-package.zip`。
- Portal 目录继续是 `models/<modelId>/<version>`，但 commit 前校验目录身份与 manifest/Bundle 一致。
- 请求模型字段不增加 `aspectBucketId`。

**候选方案 B：显式桶身份**

- 请求每个模型增加 `aspectBucketId`。
- 控制端新表主键使用 `(app_id, aspect_bucket_id, version)`，`model_id` 不再是路径唯一键。
- Portal 新目录布局纳入 App 与桶，旧 `modelId/version` 目录提供只读兼容读取器。
- 该方案改动面更大，但移除对 `model_id` 命名的隐含约束。

**共同不变量**

- 训练产物、Bundle、下载路径、Catalog 与上报清单必须能从同一个正式身份双向验证。
- 同一 `app_id + bucket + version` 不同摘要/关键元数据冲突。
- 两个不同正式身份不得共享同一 ZIP 文件或 Portal 最终目录。

**受影响文件**

- 训练：`TrainingTask`/`build_manifest` 中的 model ID 生成。
- 控制端：`models.py`、`store.py`、`publisher.model_url_for()`、注册/Bundle builder。
- Portal：`FileModelCatalog` 路径解析、上报模型 identity、差集 identity、manifest codec。

如果不批准 `model_id` 命名约束，则必须把 `aspectBucketId` 加入请求清单、数据库键和 Portal 目录键，迁移成本更高。

验证场景：相同 modelId/version 的不同 App、相同 App/桶的不同 modelId、非法映射、重扫同身份、同身份内容冲突、旧目录读取。

推荐编码验收约束：

- 已实现的 `app_id + "__" + aspect_bucket_id` 编码必须能证明是双向可解析的；禁止只靠字符串拼接且不记录两个组件。
- 控制端注册前必须同时保存 `app_id`、`aspect_bucket_id`、`model_id` 和版本，并拒绝两组正式身份映射到同一 `model_id/version`。
- 两个正式身份不得共享同一公开 ZIP 或 Portal 最终目录；碰撞时拒绝训练产物，不覆盖已有制品。
- 方案 B 的请求字段、数据库主键和目录布局只有在修改正式规格后才能实现。

### 4.2 比例桶定义

- 两仓库统一使用 `id`、输入宽高、`min_ppm`、`max_ppm`。
- 命中固定为 `[min_ppm, max_ppm)`。
- 使用 `width * 1_000_000 >= height * min_ppm` 和 `width * 1_000_000 < height * max_ppm`。
- 训练配置中的小数按十进制字符串精确转换；结果不是整数 PPM 时拒绝配置。
- 同 ID 定义冲突或任意跨桶重叠时配置/导入失败，不按顺序选择第一个桶。

**实施位置**

- `tools/services/_prepare_aspect_bucket_dataset.py`：`BucketDefinition`、`load_bucket_config()` 和 `select_bucket()` 从 float 迁到整数 PPM，保留训练输入宽高。
- 控制端纯模型类型：验证每次导入的桶 ID/尺寸/范围；Bundle 校验所有模型条目具有相同定义。
- Portal `AspectBucketRegistry` 与纯模型 verifier：同样采用整数交叉乘法，不使用 `Float` 比较命中。
- 旧 manifest 中只有 `aspectMin/aspectMax` Float 时，读取兼容可保留，但不得把它当作新纯模型桶的权威精确值。

**配置验证顺序**

1. 解析十进制字符串并验证 `0 < min < max <= 1`。
2. `decimal * 1_000_000` 必须得到整数；否则拒绝。
3. 校验 ID 唯一和输入尺寸合法。
4. 对所有桶两两检查 PPM 区间重叠；边界相接允许。
5. 比较训练配置、报告、manifest 和 Bundle 中同 ID 的定义；任一不同拒绝产物。

**测试文件**

- `tests/test_prepare_aspect_bucket_dataset.py`：配置解析、精确转换、重叠、唯一匹配、max 边界不命中。
- 控制端测试：导入时同 ID 定义冲突、跨桶混入 Bundle。
- Portal verifier/AspectBucketRegistry 测试：整数边界与浮点旧逻辑的区别、无桶/横屏返回。

待审核决策：是否确认重叠一律导致配置失败。推荐确认该行为。

验证场景：min 命中、max 不命中、边界相邻、重叠、同 ID 不同定义、`0.455 -> 455000`、不可精确小数、横屏或无桶。

## 5. 控制端训练产物导入与组包

### 5.1 产物契约

- 增加 `control_plane.training_artifacts_root`。
- 训练脚本默认输出读取该配置；显式 `--output-root` 只改变训练输出，不改变控制端扫描目录。
- 外层 manifest、ZIP 内 manifest 和 report 必须交叉验证 App、model、version、runtime、输入尺寸、bucket ID 和 PPM 范围。
- 训练脚本只产出制品；控制端负责校验、注册、ZIP 发布、组包和签名。
- 移除训练脚本直接发布公开 `model.onnx` 的职责；控制端原子发布 `model-package.zip`。
- 采用完成标记或原子目录提交，避免扫描读取训练中的部分产物。

### 5.2 控制端导入

- 扫描根只能来自配置，不接受请求或 CLI 路径覆盖。
- 拒绝路径越界、symlink 越界和不完整产物。
- 单次解析产物，计算 ZIP 摘要、大小和包内模型文件摘要。
- 验证外层 manifest、ZIP manifest 和 report 一致。
- 单个损坏或冲突产物只记录错误，不影响其他产物，也不破坏当前 Bundle。
- 按正式身份注册，重复内容幂等，相同身份不同内容冲突。
- 只在 ZIP 原子发布完成并可读后允许参与组包。

### 5.3 纯模型 Bundle

- 为每个 App×桶独立制品建新纯模型类型，不复用 `WorkflowRelease`。
- 每桶按 App 选择规范 SemVer 最新模型。
- `models` 按 `app_id` 稳定排序。
- 内容变化时生成不可变 Bundle、签名并原子发布。
- SQLite 保存每桶当前 Bundle 指针；`package_root` 只保存不可变文件，不维护第二个 current 文件。
- 先保存 Bundle，再更新当前指针；失败时继续使用旧指针。
- 扫描只在控制端启动及同步/查询前执行，不增加 watcher、轮询或 Worker。

**训练工具改动**

- `tools/services/_train_models.py`：保留 `TrainingTask`、`build_tasks()`、`build_manifest()`、`package_model()` 的训练职责；新增统一产物完成写法，并删除训练成功后直接公开 `model.onnx` 的职责。
- `report.json` 增加可交叉验证的 schema、runtime、输入尺寸、bucket ID/PPM、ZIP 路径、ZIP 摘要和大小；字段名与 ZIP manifest 的映射要在审核后固定。
- `package_model()` 只写训练私有输出，不向 `package_root` 写最终公开文件。
- `tools/services/_prepare_aspect_bucket_dataset.py` 继续产出训练用桶数据，但必须以同一精确 PPM 定义供 report/manifest 写入。

**控制端新增模块边界**

- `training_artifact_importer`：发现、路径约束、三份文件交叉验证、ZIP 校验、产出规范化 `RegisteredModelCandidate`。
- `model_bundle_builder`：按桶选每个 App 最新 SemVer、稳定排序、构造纯模型载荷。
- `model_distribution_service`：串行化导入、ZIP 发布、Bundle 发布和当前指针更新；失败不泄漏部分业务状态。
- `models.py`：新增纯模型、桶、Bundle 类型；旧 `ModelArtifact` 与 `WorkflowRelease` 保持原语义。
- `signing.py`：新增纯模型 payload projector，不修改旧 `release_payload()`。

**导入事务顺序**

1. 扫描只读取配置根下完整产物；不持有 SQLite 写锁读取/校验 ZIP。
2. 产出规范候选后，在 SQLite 事务内校验正式身份冲突并登记制品元数据。
3. 将 ZIP 原子发布到公开目录；已有文件同 digest/size 可复用，不同内容冲突。
4. 在桶作用域重建候选 Bundle，重新读取该桶最新状态以避免旧扫描结果覆盖新版本。
5. 纯模型 JSON 先规范化、签名、原子发布到 `model-bundles/`。
6. 再以短事务保存 Bundle 记录和该桶 current ID；事务失败只留下不可引用的孤立不可变文件，下一次重建可重试。

**存储候选**

- 同一 SQLite 文件新增纯模型注册表、不可变 Bundle 表和 `bucket_id -> current_bundle_id` 表。
- 保留旧 `models/releases` 表不变；不得把 Workflow Release 迁入新表语义。
- Bundle、current 指针不得各自在文件系统和 SQLite 同时维护真相源。
- 候选表字段：
  - `model_model_artifacts`：正式身份键、`model_id`、runtime、URI、ZIP SHA-256/size、输入尺寸、bucket PPM、兼容性、规范化元数据、`created_at`；
  - `model_bundles`：`bundle_id`、bucket ID、规范化 payload、签名信封、`payload_sha256`、公开 URL、`created_at`；
  - `model_current_bundles`：bucket ID、`bundle_id`、单调更新序号、`updated_at`。
- `model_current_bundles` 更新必须带已观察序号或目标 `bundle_id` 的条件：旧扫描事务不能覆盖更新后的 current 指针。
- 为桶集合增加独立的单调 `model_generation`；生成/发布 Bundle 前读取当前模型集合快照和 generation，提交 current 前必须同时确认集合和 generation 未变化，否则丢弃候选并重新构建。
- 组包时只读取已发布且可下载的制品；未发布、发布失败或校验失败的登记记录不得进入可组包集合。
- 以上表名和字段均为候选实现，不得在问题 4、5、7 的身份/桶决策完成前固定为正式 schema。

**导入结果模型**

- 导入器返回稳定分类：`imported`、`unchanged`、`conflict`、`incomplete`、`publish_failed`、`bundle_failed`。
- 控制端同步/查询不能因为一个产物为 `incomplete/conflict` 而失败；这些记录只影响对应产物，并进入日志/审计。
- `publish_failed` 或 `bundle_failed` 必须在下次扫描重新尝试未完成阶段，不把已登记模型永久当作“已经完成”。
- 同一次扫描中，已发布可组包的其他产物仍可独立生成新 Bundle。

**改动文件与测试**

- 配置：`control_plane/configuration.py`、`droidrun/config.yaml`、示例配置。
- 业务：`models.py`、`store.py`、`service.py`、`publisher.py`、`signing.py`。
- 测试：`tests/test_train_models.py`、`droidrun/tests/test_control_plane.py`、`droidrun/tests/test_package_server.py`。
- 新测试名称应覆盖：产物原子完成、重复导入幂等、身份/摘要冲突、坏产物隔离、ZIP 先于 Bundle、同桶多 App、旧指针保留、并发重建不回退。

待审核决策：训练产物 schema 版本、原子完成标记、历史产物迁移策略和 `training_artifacts_root` 相对路径基准。

验证场景：训练中目录、缺文件、manifest/report 不一致、ZIP 摘要错误、非法 version、越界、重复扫描、旧版本、冲突版本、发布失败、单坏产物隔离。

## 6. Portal 模型交接与清理

- 清理属于模型包管理，不接入 workflow runtime。
- 新版本到 `verified/current` 后才清理旧版本。
- 未活动旧版本可标记 `pending_cleanup` 后删除。
- 活动旧版本采用“成功创建/切换新模型后关闭旧模型”的顺序，失败时保留旧 detector、选择器和目录。
- 持久选择更新完成后才能删除旧目录。
- 删除与状态变更不是单事务；崩溃后按 `pending_cleanup/current` 恢复。
- 清理只接受正式 `app_id + aspect_bucket_id` 作用域。
- 冷启动重试本地清理，不新增周期任务、outbox 或服务端结果接口。

**当前运行时控制点**

- `DefaultVisionModelManager.selectAppInternal()` 当前先关闭活动 detector、清选择器，再加载新模型。
- `activateInternal()` 能先构造新 detector，并在部分路径中替换旧 detector。
- `JsonActiveModelStore` 持久化活动选择，支持原子替换和损坏文件隔离。
- `FileModelCatalog` 没有删除 API，删除时必须新增身份与资源安全边界。

**候选交接顺序**

1. 新版本已经是 `verified/current`；收集同 App、同桶旧版本集合。
2. 若旧版本未活动，写入 `pending_cleanup` 后删除目录。
3. 若旧版本活动，先创建并加载新 detector；成功前不关闭旧 detector。
4. 持久化新选择成功后，替换内存 detector 并关闭旧 detector。
5. 只有旧 detector 已不再持有文件资源后，才删除旧目录；删除失败保留 `pending_cleanup`。
6. 任何前置步骤失败，旧 current、旧 detector、旧选择和旧目录都保持可用。

**恢复规则**

- 启动时先恢复 active selector，再处理 `pending_cleanup`；缺失目录与持久选择冲突时返回稳定错误，不自动选择其他模型。
- current 指针已经切换但删除未完成时，冷启动继续清理，不再次自动上报。
- 新 detector 已加载但进程中途退出时，依据持久选择和目录状态重建，不依赖内存 job。

**改动清单**

- `VisionPorts.kt`/`FileModelCatalog.kt`：增加受身份约束的清理查询与删除接口。
- `DefaultVisionModelManager.kt`：复用 install/activate/close 的串行边界，增加“验证后清理”流程；禁止直接改 workflow 选择语义。
- `JsonActiveModelStore.kt`：提供清除/更新后可回读验证的操作。
- `DeviceReportRuntime`：清理完成后不发网络请求；下一次自然上报已排除旧版本。

**测试**

- `FileModelCatalogTest`：只删同 App/桶、拒绝未知身份、删除失败保留状态。
- `DefaultVisionModelManagerTest`：新 detector 失败保留旧状态、选择器写失败、活动资源释放后再删除、中途恢复、其他 App/桶隔离。
- `JsonActiveModelStoreTest`：切换时原子写失败保留旧 selector、重启恢复。

待审核决策：旧模型活动时是否立即切换到新版本。推荐采用先成功加载新模型再替换旧模型。

验证场景：新 detector 加载失败、选择器写失败、目录删除失败、中途崩溃、旧版本正在推理、不同 App/桶隔离、多旧版本一次清理。

## 7. 旧模型兼容与迁移

- 旧目录继续由现有 manifest codec 和 Catalog 读取。
- 不修改旧非 SemVer、无桶或 `appId=null` 模型的可用性。
- 不根据名称猜测旧模型的 App 或桶。
- 身份不足或非规范版本继续上报，但不参与新身份去重和 SemVer 最新版本比较。
- 允许控制端针对新 Bundle 重复下发新模型，不把未知旧模型当成满足新版本。
- 自动清理只处理由新分发链路标记、身份完整的模型。
- 未知 App/桶或未由新链路安装的旧模型不自动删除。
- 不在同步链路中重命名或复制旧目录；显式迁移单独执行。
- 当前推荐基线：旧模型继续可上报，但不参与新身份差集、SemVer 最新版本选择或自动清理；未知目录不得阻断新模型下发。
- 同名旧目录不会被覆盖：正式新模型若命中已有 `modelId/version` 目录，先核验目录是否已经是同一正式身份；身份一致时可接纳并继续其余校验，身份不一致时拒绝该 App 安装并保留旧目录。

**兼容分类**

- `formal`：App、model、SemVer、bucket、runtime、manifest 目录身份全部可验证，可参与新差集和清理。
- `legacy-known`：可从现有 manifest/metadata 唯一恢复 App，但桶或版本不符合新规则；继续读取和上报，不自动清理。
- `unknown`：缺 App、缺桶、目录与 manifest 不一致或身份冲突；只保留为本地旧资产，不参与新身份匹配。

**Portal 实现**

- `JsonModelManifestCodec` 保持读取旧 schema、`metadata.appId` 和 nullable App；不要在 codec 内猜测桶。
- `FileModelCatalog` 返回模型时同时给出兼容分类，或由独立纯函数从 `InstalledModel/ModelManifest` 分类。
- `DeviceReportRuntime` 仍生成完整模型清单，但请求结构可保留现有 nullable `appId`；控制端必须能容忍该记录。
- 新清理接口只接收 `formal` 模型，其他分类直接排除。

**控制端实现**

- 同步请求解析允许旧记录存在。
- 差集只将 `formal` identity 与 Bundle 模型比较。
- `legacy-known/unknown` 不会阻挡新模型下发，也不会通过名称相似被当作满足新版本。
- 控制端不得因为旧记录未知而拒绝整个同步请求。

**测试矩阵**

- `FileModelCatalogTest`/codec test：旧 `metadata.appId`、缺 App、缺 bucket、非法 SemVer、目录/manifest 不一致。
- `DeviceReportTest`：nullable `appId` 仍完整序列化。
- 控制端差集测试：未知旧模型不阻挡新版本、不同 App 同名模型不冲突、未批准清理的旧记录不进入删除。
- 分类必须是确定性的纯函数测试；不得依赖安装时间、目录名猜测或配置顺序。
- `formal` 之外的模型不得进入 `pending_cleanup`，该约束要由 Catalog 级测试证明，而不只依赖同步协调器过滤。

待审核决策：身份不足的旧模型是否继续出现在请求中。推荐保留上报但不参与新身份差集；正式请求中仍可保留现有 nullable `appId/modelId/version/engine` 字段，除非另行批准方案 B 增加桶和来源字段。

验证场景：appId=null、缺 bucket、旧 metadata.appId、非法 version、目录/manifest 不一致、未知模型与新模型同名。

## 8. 信任根与传输策略

- Portal 应用内置可信 Ed25519 公钥集合，不从 Bundle URL、同步响应或远端配置获取信任根。
- key ID 使用现有控制端派生规则。
- 首版支持多个 key，允许新旧 key 重叠轮换。
- 控制端继续从 `DROIDRUN_SIGNING_KEY`/状态目录读取私钥，增加只读公钥导出或测试向量生成入口。
- HEAD/POST、Bundle GET、ZIP GET 和重定向复用显式 transport policy。
- 推荐 release 强制 HTTPS；Debug/受控局域网可显式允许 HTTP。
- 禁止 HTTPS 到 HTTP 的降级重定向。
- 公开 Bundle/ZIP GET 不要求同步 token；签名、SHA-256、大小与内容校验负责内容可信。
- 建立固定跨语言向量，确认旧 Workflow Bundle 与新 Model Bundle 不能互签/互验。

**控制端信任实现**

- `SigningKey.load_or_create()` 继续管理私钥文件；新增只读公钥导出和固定向量生成，不改变私钥文件兼容格式。
- 新的纯模型 payload projector 与旧 `release_payload()` 保持独立；签名算法、canonical JSON 和 key ID 派生可复用底层函数。
- 控制端不得从 HTTP 请求携带公钥或让 Portal 影响 signing key 选择。

**Portal pinned key 实现**

- 在应用资源或构建常量中维护 `key_id -> public key` 集合；推荐支持多个 key 以便轮换。
- verifier 构造时注入集合，避免运行时从同步响应、Bundle URL 或用户设置加载信任根。
- key ID 与公钥摘要不一致、未知 key、重复 key ID 均拒绝启动测试或验签。
- Key 轮换采用新旧重叠；撤销策略以构建更新删除旧 key，不允许旧 Bundle 绕过新 trust policy。

**统一传输策略**

- 为同步、Bundle GET、ZIP GET 建立同一个 policy 接口，例如允许的 scheme 与 redirect 规则；不要复制三份 URL 判断。
- `DeviceReportUploader` 的 POST/HEAD、Bundle 下载客户端与 `OkHttpModelDownloader` 都在发送前和每次 redirect 后应用 policy。
- release 候选策略仅允许 HTTPS；Debug/受控构建可显式允许 HTTP。
- HTTPS→HTTP redirect 一律拒绝；公开 Bundle/ZIP 可不带 Bearer token，但仍受 URL/transport policy。
- Android Manifest cleartext 设置不能替代应用层 policy。
- 同步 Bearer token 与 Bundle signing key 是不同职责：token 只认证 Portal 到控制端的 HEAD/POST；私钥只签 Bundle；两者不得互相替代或从同一远端响应获取。
- `DROIDRUN_CONTROL_SYNC_TOKEN` 缺失时，服务可以启动静态文件能力，但同步 POST/HEAD 必须 fail closed，不得把同步路由退化为匿名端点。
- 公钥轮换发布顺序：先将新公钥固定到 Portal 版本，确认向量通过后再让控制端切换新私钥；旧 Bundle 仍只由重叠期内保留的旧公钥验签。

**跨语言测试向量**

- 共享 fixture 包含 canonical payload、`payload_sha256`、`key_id`、public key、signature 和期待的 typed projection。
- Python 与 Kotlin 都读取同一文件，验证同一字节结果。
- Workflow release 旧 fixture 继续只供旧 verifier；新 verifier 必须拒绝它，反之旧 verifier 也不得接受纯模型包。
- fixture 必须同时覆盖单模型、多 App、排序前后等价 JSON、重复键、非法数字和 `bundle_type/schema_version` 不匹配。
- 密钥来源的测试禁止通过网络或运行时用户配置注入信任根；只验证构建时固定集合与独立测试 fixture。

待审核决策：生产是否允许 HTTP。推荐 release 禁止 HTTP。

验证场景：未知 key、新旧 key 轮换、签名篡改、旧 workflow 包冒充、HTTP release 拒绝、Debug HTTP、降级 redirect、Bundle/ZIP 跨 origin。

## 9. 多 App 同步编排

- 新增单次同步协调器，串联一次 POST、Bundle GET/验签、缺失模型筛选和多 App 下载/安装。
- 同一任务后续 Bundle/ZIP GET 属于已批准同步任务，可以继续。
- 单 App 或整个 Bundle 安装完成后不得触发新的 POST、安装结果回报或重新同步。
- 解除 `VisionRuntimeFactory -> DeviceReportRuntime.onModelInstalled()` 的自动上报接线。
- 冷启动与 Upload now 进入同一协调入口。
- 冷启动与 Upload now 并发采用单飞串行化；只有同步地址、设备快照和请求意图一致的重复触发才可合并或忽略，不同地址、凭据或 payload 快照不得共享同一次结果。
- App 之间独立失败；失败项不回滚其他 App，不上报结果。
- 协调器只消费已验签 Bundle 不可变对象，并在清理前复核当前本地版本，防止迟到旧任务删除较新版本。

**协调器职责**

```text
collect resolution + models
  -> POST sync
  -> parse 0/1 reference
  -> GET bundle + verify whole bundle
  -> filter locally missing App models
  -> for each App: download -> exact size/SHA -> ZIP verify -> commit/verify/current
  -> retryable cleanup for that App
  -> finish without POST/report
```

**候选本地结果类型**

- `ModelSyncResult` 只存在于当前进程/调用栈，用于 UI 与日志：`completed`、`nothing_to_do`、`network_failed`、`unauthorized`、`invalid_response`、`bundle_rejected`、`partial_install`。
- 每个 App 的内部结果可表示 `installed`、`already_installed`、`download_failed`、`verify_failed`、`install_failed`、`cleanup_pending`，但不得持久化为服务端任务、outbox 或结果上报记录。
- `partial_install` 仍是一次本地任务结果，不触发服务端回报；下一次冷启动靠完整模型清单重新对账。
- UI 只消费 HTTP/本地结果枚举；不得依据服务端 `message` 或异常字符串做状态分支。
- 协调器结束时释放 Bundle 下载文件、staging 路径和响应缓存，不保留 URI 或未验证 JSON 供后续自动重试。

- 协调器只负责一次同步事务，不负责周期调度、持久 outbox、安装结果回报或 workflow 激活。
- 安装单 App 失败后继续其他 App；Bundle 级签名/字段失败在下载前终止全部。
- 单个 App 成功后，剩余 App 的 GET 属于同一次已批准同步任务，可以继续。
- 协调器完成后不自动发送新的请求；当前 Catalog 清单作为下一次冷启动对账输入。

**现有入口改造**

- `DeviceReportRuntime`：冷启动和 Upload now 进入同一单飞协调入口；移除 `onModelInstalled()` 的自动上传语义。
- `DeviceReportUploader`：只负责单次 HEAD/POST/响应读取，不能自行递归触发同步。
- `SettingsActivity`：确认地址只调用 HEAD；Upload now 按正常同步协调器执行。
- `VisionRuntimeFactory`：不把安装成功回调接到网络上报。
- `PortalApplication`：只在冷启动触发协调器一次。

**并发与迟到任务**

- 冷启动和 Upload now 共享单线程/单飞状态；并发请求只合并到当前任务或明确忽略重复触发。
- 每个任务持有 Bundle ID 和已验签对象，不从可变响应继续读取。
- 安装或清理前重新读取 Catalog current；任务中的旧版本不得删除已经确认的更高版本。
- 进程退出时未完成任务不回报；下一次冷启动重新采集完整清单，不依赖持久任务表。

**测试**

- `DeviceReportTest`：POST/HEAD、响应解析、HTTP 错误。
- 新协调器测试：0/1 引用、整 Bundle 失败零下载、每 App 独立失败、多 App 部分成功、只下载缺失 App。
- runtime/factory/settings 测试：安装后无网络、确认地址只 HEAD、冷启动/Upload now 单飞、旧 Bundle 迟到。
- 本地结果测试：相同失败输入产生稳定枚举；字符串 message 变化不改变 UI/重试分支；进程重建后没有持久化 `ModelSyncResult`。
- 资源测试：失败和中途取消后清理下载文件/staging，不留下可被自动恢复为网络任务的状态。

待审核决策：一次同步允许继续处理同 Bundle 中其他 App；整个任务结束后禁止所有新的网络请求。

验证场景：单/多 App、部分成功、A 安装后继续下载 B、零额外网络、安装回调不发请求、Upload now/冷启动并发、旧 Bundle 迟到、进程中途结束。

## 10. 合入 Gate

### Gate 0：跨仓库契约冻结

- 通过固定 fixture 冻结纯模型 JSON、canonical payload、签名、key ID、SemVer、PPM、Bundle/ZIP 字段映射。
- 控制端与 Portal 对同一 fixture 得到相同验证结果。
- 旧 Workflow Release fixture 仍通过旧 verifier，新 Model Bundle fixture 被旧 verifier 拒绝。
- **交付物：**两仓库共享 fixture、字段映射表、候选错误码；
- **回滚点：**只删除/禁用新 fixture、类型和测试，不触碰现有模型目录或 workflow 表。

### Gate 1：控制端产物与组包

- 训练产物 schema、完成标记、导入、ZIP 发布、桶重建、current 指针全部有单元测试。
- 可在测试/本地环境生成纯模型 Bundle，但不启用 Portal 同步入口。
- 回归旧 `register_model()`、旧 workflow `publish_bundle()`、静态发布路径和 package server 文件安全。
- **交付物：**新表和类型、导入器、builder、publisher 支持、固定产物 fixture；
- **阻断条件：**同身份冲突覆盖、并发重建回退、ZIP 未发布却生成 Bundle、旧 release 行为变化；
- **回滚点：**停用扫描与 builder；保留已写不可变文件，不执行数据删除或旧表迁移。

### Gate 2：Portal verifier 与提交前校验

- 独立纯模型 verifier、精确 size/SHA、Bundle-to-manifest 比对和 pinned key fixture 完成。
- 所有 Bundle/ZIP 非法场景均在 Catalog commit 前失败。
- 未启用网络同步前，现有手动模型安装和旧 workflow model install 行为保持兼容。
- **交付物：**`VerifiedModelBundle`、verifier、精确大小检查、Bundle/manifest 比较函数；
- **阻断条件：**任何非法 Bundle 触发下载、任何条目不一致发生 commit、旧 workflow verifier 回归；
- **回滚点：**网络同步入口尚未启用，撤回新 verifier 接线即可，不迁移旧目录。

### Gate 3：生命周期与清理

- committed/verified/current/pending_cleanup 持久状态、崩溃恢复、活动模型交接和清理重试通过测试。
- 只处理新链路正式身份，未知旧模型永不自动删除。
- 目录删除前完成 detector/selector 资源交接验证。
- **交付物：**状态文件、Catalog 查询/更新接口、删除约束、active detector 交接；
- **阻断条件：**未验证版本进入上报、失败切换丢失旧模型、未知身份进入删除集合；
- **回滚点：**停止新链路写 current/pending_cleanup；已确认删除的数据不可由代码回滚，必须重新从已签名制品安装。

### Gate 4：HTTP 端到端

- 按规格 4.1 接入 HEAD/POST、响应解析、0/1 Bundle、认证、错误状态。
- 冷启动与 Upload now 同步；设置确认只 HEAD；安装后零额外网络请求。
- 控制端启动时以及处理模型同步或可下发 Bundle 查询前执行扫描；HEAD 不触发扫描或业务查询。
- 多 App 部分成功、重启后重试和迟到旧 Bundle 不回退 current。
- **交付物：**同步 handler、Portal coordinator、HEAD probe、安装后网络回调移除；
- **阻断条件：**HEAD 触发扫描、启动或独立查询未扫描、安装后新 POST、Bundle 级失败仍下载、非 2xx 被当成功；
- **回滚点：**关闭 Portal 冷启动/Upload now 新同步入口并移除 handler 接线；已安装模型和不可变 Bundle 保留可读。

### Gate 5：发布与运维

- `DROIDRUN_CONTROL_SYNC_TOKEN`、签名 key、公钥和 transport policy 的部署文档与错误行为确定。
- release HTTP 策略和 Debug/受控网络例外确定。
- 所有文档、测试向量、配置示例与实际 CLI/服务启动入口一致。
- **交付物：**配置示例、密钥导出/测试向量、运维检查清单、回滚说明；
- **阻断条件：**文档要求与启动入口不一致、生产接受未批准 HTTP、签名 key 无可验证来源；
- **回滚点：**停用同步路由或回退 Portal 入口，不回收或重用已发布 `bundle_id`。

每个 Gate 同时运行本阶段行为测试和旧 workflow/旧模型兼容回归，任一契约未通过不得进入下一 Gate。

## 11. 用户审核清单

1. `verified` 定义与状态恢复。
2. Bundle-to-manifest 映射与精确大小检查。
3. `model_id = app_id + "__" + aspect_bucket_id` 是否为正式约束。
4. 桶重叠失败与 PPM 精确转换。
5. 活动旧模型先加载新模型再交接和删除。
6. 训练产物 schema、完成标记和历史产物兼容。
7. 旧未知身份模型保留上报、不参与新身份去重、不自动删除。
8. 应用内 pinned key、release HTTPS、Debug/受控 HTTP。
9. 单飞同步、多 App 单次任务继续执行、任务后零新网络请求。
