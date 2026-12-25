# PixelFlow 桌面版技术文档

[项目首页](README.md) · [用户指南](docs/README.md) · [协议与复测](contracts/README.md) · [构建与验收](tools/release/README.md) · [软件许可](LICENSE)

Electron 与 Vue 负责编辑与呈现，Python 引擎负责业务规则、预览、批次和工作流调度。计算密集的步骤可由 Python 调用 Rust 原生库加速。需要识别或推理的功能使用本地模型，运行环境按模型独立维护。

[新功能的扩展流程](#新功能的扩展流程) · [界面交互规范](#界面交互规范) · [批量调度与性能边界](#批量调度与性能边界) · [Rust 加速评估](#rust-加速评估) · [大批量复测](contracts/README.md#大批量复测)

## 进程与职责

```mermaid
flowchart TD
    V[Vue 工作台和工作流画布] --> P[preload 受限接口]
    P --> M[Electron 主进程]
    M -->|JSON 请求| S[Python 本机服务]
    S -->|响应和任务事件| M
    S --> B[单功能批处理]
    S --> W[工作流调度]
    B --> F[功能注册与处理器]
    W --> F
    F --> C[图像和文档处理]
    C -->|可选计算加速| R[Rust 像素库]
    F --> A[独立模型进程与放大运行时]
    C --> D[文件提交和任务记录]
```

| 位置 | 维护边界 |
| --- | --- |
| [界面入口](desktop/renderer/App.vue) · [单功能工作区](desktop/renderer/workspace/) · [工作流](desktop/renderer/workflow/) | Vue 3、TypeScript 管理素材、参数草稿、画布、批次及结果视图 |
| [预加载接口](desktop/preload/index.mts) · [主进程](desktop/main/index.mts) | 通过限定接口调用系统选择器、剪贴板和本机服务。[授权逻辑](desktop/main/permissions.mts)核对路径和覆盖操作 |
| [引擎客户端](desktop/main/engine-client.mts) · [接收循环](engine/interfaces/stdio.py) · [服务入口](engine/interfaces/service.py) | 主进程启动一个常驻服务，按行交换 UTF-8 JSON。开发时使用 `PF_PYTHON` 或本机解释器，发行包使用独立引擎 |
| [消息定义](contracts/requests.json) · [请求类型](contracts/requests.mts) · [响应类型](contracts/responses.mts) | 协议按请求编号返回结果或错误。进度使用 `job.event` 和 `workflow.event`，预览传资源编号 |
| [应用流程](engine/application/) · [领域规则](engine/domain/) · [适配器](engine/adapters/) | 分离批次和工作流调度、命名与依赖规则、文件与运行时操作 |
| [Python 调用层](core/rust_pixels.py) · [Rust 像素库](native/pixels.rs) | Python 选择实现、管理图像缓冲区并校验返回值。Rust 在引擎进程内完成指定计算，文件操作和任务状态仍由引擎管理 |

渲染进程启用沙箱和上下文隔离，关闭 Node 集成。主进程验证调用窗口和载荷，按操作授权，不透传任意命令或文件写入。Python 服务持有运行计划和任务状态，界面按事件更新显示。领域规则只接收所需的文件状态查询接口，文件读写、字体解析和硬件探测留在适配器。依赖方向见[边界测试](tests/test_engine_boundaries.py)。

## 新功能的扩展流程

1. 开工前按[新功能设计与评审](docs/功能开发清单.md#新功能设计与评审)记录成品、常见前后步骤、逐图判断、误判处理和可复用能力。先判断是现有功能中的选项、快捷入口、独立工具还是工作流组合。搜索入口可以指向同一面板，快捷入口只定位控件，保留已有草稿。
2. 在[设计记录](docs/功能开发清单.md#设计记录)中给出 [Rust 加速评估](#rust-加速评估)结论。新增独立处理功能时登记唯一的 `feature_id`，声明参数版本、有效输入、输出类型、资源要求、执行方式和恢复能力。更新下方目录、注册表及预设迁移。扩展已有处理器时沿用其 ID。按输入能力和实际解码结果筛选素材，不能从输出格式推断可读格式。
3. 同步[工具目录](desktop/renderer/workspace/tools.ts)、[参数表单](desktop/renderer/features/FeatureFields.vue)和[格式联动](desktop/renderer/domain/formats.ts)。普通模式与对应节点共用处理器、校验、表单和预设，各自保存参数快照。路径和覆盖策略独立于功能参数。涉及消息变更时同步[协议与测试](contracts/README.md#复测)。
4. 按[通用验收](docs/功能开发清单.md#每项交付时的通用验收)补有效与无效请求、输出计划、样图与回读断言。自动处理要用混合批次核对正常样本、不同程度的异常及需要复核的样本。分别验证单功能和适用的工作流路径，记录环境、结果和未测项，更新清单与使用说明。

## 文件工具

[设计与验收](docs/design/file-tools.md)记录质检、信息导出、分类归档、高级批量重命名和查重的处理边界。五个入口共用 [FileWorkspace](desktop/renderer/fileTools/FileWorkspace.vue)。[桌面宿主](desktop/main/file-tools.mts)校验所选范围、外部文件、输出目录和修改原件的授权，负责确认及进度通知。[应用服务](engine/application/file_tools.py)在后台分析并分页返回清单，按预览编号提交，按会话记录撤销。读取失败可保留错误行，复制前再次检查源文件版本及目标位置。

批量模式通过 [OutputPanel](desktop/renderer/workspace/OutputPanel.vue) 和 [PathFields](desktop/renderer/workspace/PathFields.vue) 展示同一份策略。文件工具只向引擎传递适用的选项，禁止覆盖。按功能接入 [PresetBar](desktop/renderer/workspace/PresetBar.vue) 和[参数校验](engine/features/file_presets.py)，复用原有本机预设存储。文件工具的编号不加入图像处理器及旧版迁移列表。新增可调参数的工具时，核对默认值、预设往返和重启恢复，验收输出栏只展示适用选项。

[工作流计划](engine/application/workflow_plan.py)复用[命名规则](engine/features/organize.py)生成副本目标。表格匹配来源与实际落盘路径分开传递。重命名原文件的入口只在单功能提供。工作流直接复制原件时复用[文件复制与校验](engine/adapters/source_files.py)，避免 RAW 和原始元数据经过重新编码。

## 六项功能的代码入口

[功能目录](services/features/catalog.py)提供稳定 ID、预设版本和能力。[引擎功能注册](engine/features/registry.py)负责规范化、检查资源、组织预览和正式执行。[界面参数](desktop/renderer/domain/catalog.ts)分别供工作台草稿与节点参数使用。修改默认值时，同时检查新建草稿与迁移预设。

| 功能 | 面板 | 处理路径 |
| --- | --- | --- |
| [透明图处理](docs/features/transparent.md) | [Transparent.vue](desktop/renderer/features/Transparent.vue) | [参数和能力](engine/features/transparent.py) · [抠图与裁边](core/processors/transparent_processor.py) · [透明副本与编码](engine/adapters/transparent.py) |
| [基础处理](docs/features/basic.md) | [Basic.vue](desktop/renderer/features/Basic.vue) · [几何设置](desktop/renderer/features/Geometry.vue) · [裁框](desktop/renderer/features/CropEditor.vue) | [方向和尺寸](core/geometry.py) · [多规格](engine/features/basic.py) · [命名和冲突](engine/domain/output.py) · [精准压缩](core/precision.py) · [编码与 DPI](engine/adapters/image_outputs.py) |
| [高清放大](docs/features/upscale.md) | [Upscale.vue](desktop/renderer/features/Upscale.vue) | [运行时状态](engine/adapters/runtime.py) · [DLSS 计划](core/upscale/dlss5.py) · [原生会话](core/upscale/dlss5_session.py) · [ImageSR 依赖](core/runtime/imagesr_env.py) · [权重校验](engine/adapters/imagesr.py) · [推理进程](core/upscale/imagesr.py) |
| [排版导出](docs/features/layout.md) | [Document.vue](desktop/renderer/features/Document.vue) | [排序与分组](engine/features/documents.py) · [页面合成](engine/adapters/pages.py) · [文档写出](engine/adapters/documents.py) |
| [图片叠加](docs/features/overlay.md) | [Layers.vue](desktop/renderer/features/Layers.vue) · [LayerProperties.vue](desktop/renderer/features/LayerProperties.vue) | [旧图层迁移](engine/features/layers.py) · [文字与图片绘制](engine/adapters/layers.py) · [字体](engine/adapters/fonts.py) |
| [元数据编辑](docs/features/metadata.md) | [Metadata.vue](desktop/renderer/features/Metadata.vue) | [字段取值](engine/adapters/image_outputs.py) · [读写与兼容格式](core/metadata_utils.py) |

[Excel 读取](engine/adapters/excel.py)按文件版本、列和用途缓存。叠加逐图取第一条，页面按每页首图取最后一条，元数据区分未匹配和主动留空，排序保留值类型。对应[功能回归](tests/test_engine_features.py)。

## 界面交互规范

| 场景 | 实现与验收要求 |
| --- | --- |
| 导航与布局 | 「工具箱」和分类按独立工具计数。页内步骤通过名称和编号搜索直达，可独立固定。最近使用按主工具去重。顶栏默认先列基础处理，已有常用项和分组沿用用户顺序。窄窗下隐藏的工具仍可搜索。待开发页仅展示布局，不能运行、写盘或加入可执行流程 |
| 素材与范围 | 宫格、列表、单张和工作流的「当前素材」共用条目 ID。单击定位、双击或 Enter 打开，切换视图保留勾选。表头全选只作用于筛选后的可见项。底栏按「全部」或「仅选中」显示实际数量，空范围禁止执行。移出素材保留磁盘原件 |
| 预览与结果 | 区分原始素材、当前草稿和已提交结果。Ctrl 或 ⌘ 配合滚轮以指针为中心缩放，1:1 按屏幕像素核对。只在效果预览中编辑主体或图层，将拖动换算回源图或页面坐标。结果缺失、变更或不可解码时显示原因，禁止用草稿替代 |
| 操作栏 | 按容器宽度排列相关选项，窄栏将标签、数值和单位整组换行，路径和文字优先伸展。操作栏和输出设置可分别收起，保留草稿、目标摘要、风险提示和日志入口。验证窄屏、长文件名、键盘焦点与 100%–200% 缩放 |
| 数值与依赖 | 复用[数值框](desktop/renderer/shared/ValueField.vue)。输入时允许临时留空，空串不能写成零。回车或失焦结束编辑，Esc 恢复原值，滚轮和方向键不改变数字。就地提示单位、范围与组合错误。无效时阻止保存和运行。禁用组不可用键盘或菜单绕过，引擎重算生效参数 |
| 图层与排版 | 图片坐标用 px，页面用 cm，页面字号用 pt。锚点按各底图或页面重算，拖动更新偏移或自由坐标。外部图片层不增加主图数量，缺引用标明图层。DOCX 段落隐藏绝对坐标 |
| 预设与操作 | 预设只保存功能参数和格式，排除批次素材、处理范围、输出目录与覆盖授权。快捷键、菜单和按钮共用校验及运行锁。运行时仍可查看、筛选、查日志和取消，日志区分本轮与全批的成功、失败、未完成 |

## 从导入到回读

1. **导入**　[桌面输入](desktop/main/inputs.mts)处理本地文件和剪贴板。[素材管理](engine/adapters/materials.py)保存条目身份、版本和相对路径。[文档抽图](engine/adapters/extraction.py)处理内嵌图片和外部引用。
2. **预览**　[请求管理](desktop/renderer/preview/request.ts)标记视口和修改轮次。[预览服务](engine/adapters/previews.py)按源文件版本缓存解码，按模型和参数复用抠图与裁边。最终画面区分图层、页码和成员。界面从[本机资源](desktop/main/resources.mts)读取预览。
3. **规划**　[输出规划](engine/application/output_plan.py)根据输入顺序、原图目录、格式和命名策略预留主文件与透明副本。[路径适配](engine/adapters/paths.py)处理 Windows 长路径。[输出检查](engine/adapters/output_files.py)在预检与提交前检查目录和权限。
4. **执行**　[批次调度](engine/application/batches.py)消费有效计划，按原始输入生成成片。[文件提交](engine/adapters/output_commit.py)负责临时文件、覆盖确认和目标版本检查。实际成片从源文件处理，预览缓存只供查看。
5. **恢复**　[会话存储](engine/adapters/sessions.py)结合[事件记录](engine/adapters/journal.py)恢复状态。续跑沿用原参数、次序和路径。结果视图按提交记录回读磁盘文件。日志和结果数据应区分批次与轮次。

### 文件保护与成片校验

- 文件夹递归导入，保留跨目录同名文件。同批文档抽图按内容去重，外部引用另行确认。粘贴优先读取可用文件和目录，再尝试截图、内嵌图或路径文本。输入框保留原生粘贴。扩展名只用于初筛，实际格式以解码结果为准。
- [默认输出](desktop/renderer/domain/plan.ts)选桌面、自动建子目录并保留目录结构，同名避让。原图目录副本不得覆盖原图。覆盖要明确确认，换扩展名时展示实际目标并保留原文件，RAW 禁止写回原格式。跨目录合并文档需公共目标或按目录分组。
- 输出前核对所有工作区原图，包括未勾选项。编码到目标同目录的临时文件后，复查取消、源文件和目标版本再提交。外部改图需显式刷新并重新规划。普通文件版本依赖文件系统属性，无法保证识别保留全部属性的原位改写。提交状态不明的项先人工核对，避免重复覆盖。
- 预览和写出统一 EXIF 方向、ICC 转换、Alpha 预乘、几何与取整。透明图先抠图和裁边，再按需留存透明 PNG，最后布局。JPG 用不透明画布或明确选择的底色合成，按 sRGB、质量 95、4:4:4 写出。仅 Alpha 为零处的隐藏 RGB 不同时，合成结果应一致。用明暗两种底色核对毛发、阴影、细字及多主体边界，分别比较编码前像素和有损编码后的误差。

## 批量调度与性能边界

| 范围 | 当前策略与限制 |
| --- | --- |
| [视口](desktop/renderer/preview/virtualGallery.ts) | 可见集合超过 64 项后只挂载视口附近的行，上下各预留两行。缩放、窗口变化和键盘跳转要重定位。素材及计划仍保留在内存中 |
| [分页与事件](contracts/README.md#导入计划和批次快照分页) | 分页接收导入结果、普通清单和批次快照。普通批次通知合并发送，常驻日志只展示最近 180 条匹配记录，回放以磁盘记录为准 |
| [预览缓存](contracts/README.md#预览资源) | 模型、候选蒙版、智能抠图增强或精炼变化时按参数缓存推理结果和逐图说明，切换[内部保护](core/matting/interior.py)复用原始推理，裁边变化重算边界及下游，改背景和位置复用主体。排版同页共享索引，[目录变化监测](engine/adapters/preview_changes.py)在 Windows 本地固定磁盘每份索引最多监听 64 个目录，超限或失败时回退到复查 |
| [资源预算](engine/adapters/resources.py) | 标准档参考可用逻辑核心的 50% 和空闲物理内存的 50%，高级档普通任务参考 75% 和 65%。考虑进程可用核心、系统负载和本进程消耗，最多 32 个并行名额。内存预留至少 512 MiB，预算不足时逐项执行。抠图两档共用标准预算 |
| [普通批次](engine/application/image_schedule.py) | 多项、非覆盖时允许独立解码、计算、编码。每项提交前等待上一项记入日志，再核对取消和版本。关闭加速或覆盖时逐项处理。[单项估算](engine/adapters/image_budget.py)以每像素 32 字节、至少 32 MiB 为基准，另计画布、放大、图层和文档分组。RAW、未知格式和超大图在本批内独占，放大最多 3 项在途，独立文档最多 4 份 |
| [透明图](core/processors/transparent_processor.py) | 标准档按组依次执行预处理、模型推理、裁边、布局、编码，每一步结束再开始下一步。高级档可在下一批推理时处理上一批结果。带抠图时两档最多 6 张在途，读图、待推理、后处理和等待写出共用额度。裁边和画布还按各自尺寸检查临时内存 |
| [工作流](engine/application/workflows.py) | 按最大像素量估算每节点开销，每像素 32 字节、至少 96 MiB。受本机负载、内存、用户并行上限和依赖关系约束，节点内任务分摊预算。抠图与放大节点依次运行，其他独立分支可继续。关闭批量加速时节点和条目均串行 |

[模型进程](core/matting/workers/pixelflow_device.py)在推理前报告可用显存及当前进程的空闲缓存。按空闲缓存的 75% 估计可复用空间，预留至少 512 MiB 和总显存的 10% 两者中的较大值。按模型、总显存和当前余量选择 1–3 张，CPU、精炼和探测异常时按 1 张处理。显存不足逐级缩小批量并记住上限，显式清理模型缓存后重新判断。日志的 `batch_acceleration` 记录本轮偏好，`matting_batch` 记录实际推理张数。不同批量可能因浮点计算产生细微像素差异。

预算用于限制并发，单图实际峰值可能更高。性能调整需在相同输入、设备和处理条件下比较首图、连续预览、吞吐、峰值内存、取消响应与重启恢复，分开记录窗口与引擎开销。复测步骤见[大批量复测](contracts/README.md#大批量复测)。

[智能抠图增强](core/matting/smart.py)在长边不超过 512 像素的分析图上估计底色和轮廓，生成前景、未知、背景三种区域。可靠时按原图坐标截取推理输入。[BEN3 工作进程](core/matting/workers/ben3_worker.py)在自动模式下复用同一次前向推理的三个候选，在分析尺寸比较后只输出选定的蒙版。该路径依赖锁定版本的输入转换和后处理函数，升级 BEN3 时需复测。手动候选和其他模型跳过评分。将蒙版映射回原图时只约束有把握的区域，未知区域沿用模型透明度。证据冲突时最多追加一次原图推理。随后按选项执行内部保护、裁边、保留副本和画布布局。离线对照见[智能抠图样本](tools/acceptance/smart_matting.py)。

### Rust 加速评估

**每项新功能和已有功能的扩展都要评估，是否采用由实测决定。** 只改界面、配置或轻量业务规则时，在设计记录中说明原因即可。涉及大图、逐像素运算、重复扫描或成批比较时，按以下顺序评估。

1. **定位耗时。** 用代表性素材分开测量读取与解码、数据转换与复制、核心计算、模型推理及编码写盘。若时间主要花在重复解码、磁盘等待或模型推理上，优先解决对应环节。先检查能否复用已有结果或合并多次遍历。
2. **选择实现。** 先对照现有 Pillow、NumPy 和[已接入的 Rust 能力](native/README.md#透明像素缩放)。只有仍占主要耗时或产生大量临时内存的计算步骤，才值得单独实现并做对照。多个功能复用同一实现，预览和正式输出走同一套选择逻辑。
3. **决定是否启用。** 在同一设备上对照相同输入和参数，计入跨语言调用、缓冲区复制和首次加载。分别记录计算耗时、完整批次耗时与峰值内存。确认目标场景有稳定收益，且结果一致、取消与恢复正常、缺库时仍可完成任务，再启用加速。收益有限时保留现有路径并记录原因。

例如透明缩放只把预乘和反预乘交给 Rust，重采样仍由 Pillow 完成。全不透明图片跳过预乘，因此要单独观察这类图片的开销。组装和验证方法见[接入新的计算内核](native/README.md#接入新的计算内核)，后续方向见[功能清单](docs/功能开发清单.md#rust-加速候选)。

3A 的[八连通扫描](native/matting_pixels.rs)服务内部保护和弱边裁切。普通裁边已有行列投影，保留该路径。DLSS 在最后一帧使用[原地透明度还原](native/upscale_pixels.rs)。ImageSR 在 Python 调用层复用只读 RGB 数据和已解码的单帧 PNG，保留单独的图像信息及复制回退。前述逻辑都在公共处理器或引擎适配层，页面和工作流无需各自实现。

[3B 独立推理验证](native/inference/README.md)只对照 BEN3。Rust 进程加载 ONNX Runtime，读取 RGB8 PNG，单次请求返回一张等尺寸蒙版。正式工作台继续使用 Python 模型进程，安装程序不收录试验程序、运行库、转换权重和测试数据。

[本地模型连续推理](docs/design/steady-inference.md)以预热后的原始单图路径为基准。BEN3 复用现有编码和解码层，BEN2 只省去未消费的注意力权重均值，ImageSR 在支持的权重布局上使用整数查表。各自保留原模型路径，单独对照选图、浮点值或成品像素。替代后端与 CUDA Graph 仅在独立验证进程中运行。

## 工作流执行

[画布定义](desktop/renderer/domain/workflow.ts)维护节点与版本迁移，[端口规则](desktop/renderer/domain/workflowPorts.ts)区分图片、文档和保存目录。[目录规则](desktop/renderer/domain/workflowDestination.ts)计算继承关系及覆盖限制。工作流的保存文件包含参数快照和引用路径，示例见[工作流教程](docs/workflow.md)。

[工作流规划](engine/application/workflow_plan.py)检查输入、依赖和跨分支目标。[执行器](engine/application/workflows.py)按可用并发数调度，失败影响依赖它的下游。读取保存目录时只使用本批结果清单。覆盖原图前，[产物管理](engine/adapters/workflow_artifacts.py)保存必要的原图副本与摘要。重试根据[运行记录](engine/adapters/workflow_store.py)核对任务及已提交文件。

- 功能节点默认独立输出。关闭后只传递中间结果。直接传主结果保留原目录分组，读取保存目录按新目录分组，排除旧文件、透明副本及其他分支产物。路径连到输出端只指定去向。批量编号只对独立另存生效。
- 覆盖上游要求直接上游未被分支共用，且文件一一对应、格式相同并经确认。同名覆盖不能代替此授权。跨分支目标冲突在预检时拦截并定位节点。失败标出阻塞源，无关分支继续。取消停止派发，重试前核对快照和已提交版本，必要中间文件缺失时重新规划。
- [模板](desktop/renderer/domain/workflowTemplate.ts)按本机桌面还原相对位置，其他外部路径重新指定。导入不授予目录权限、不自动运行，不携带本机解释器、代理或安装状态。[工作流文件与恢复协议](contracts/README.md#工作流文件)独立于界面草稿。

### AI Agent 接入

[MCP 与 CLI](engine/agent.py)共用[动作定义](engine/agent_api.py)，连接桌面主进程的[本机 HTTP 服务](desktop/main/agent-server.mts)。成包后复用 `pixelflow-engine --agent`。服务默认关闭，启用时只在 127.0.0.1 动态端口监听，连接信息按系统用户和工作台资料分开。主进程按动作和字段白名单检查请求，拒绝浏览器 Origin。复制的命令只包含配置路径。升级时同步 [Agent 版本和安装指令](desktop/agent.mts)、客户端、动作表、使用说明和兼容测试。

[固定启动入口](desktop/main/agent-entry.mts)沿用旧版按工作区路径派生的连接目录，启用时在 profile 写入不含凭据的标识。当前用户的 appData 保存归属、开关和运行期连接文件。程序切换版本或连同工作区搬迁后，启动时只为已开启的服务更新目录链接。Windows 使用目录联接，其他平台使用目录符号链接。只替换目标与登记记录一致的链接，被占用或不支持时回退到实际程序路径。原工作区仍在时分离副本，不共享授权。

接口版本与 Skill 版本分别维护。同步更新 `desktop/agent.mts` 和 [Skill 检查器](engine/agent_skill.py) 的版本。MCP 初始化和能力发现、CLI 及工具调用按本次连接文件中的版本进行比较。只解析指定文件或常用技能目录内 PixelFlow 的前言，最多读取 8 KiB 加一个越界检测字节。输出客户端标识、版本与状态，不返回安装路径或正文。HTTP 只比较调用方主动传入的版本。检查不依赖网络、后台轮询或新增进程。

[宿主](desktop/main/agent-workflows.mts)通过受限 IPC 复用[模板库](desktop/renderer/workflow/agentTemplates.ts)，在访问素材前核对路径、在保存和执行前确认。模板说明是库元数据，版本 2 的流程 JSON 及旧条目仍可用。主进程专用的 `workflow.agentPlan` 和 `workflow.agentStart` 不向渲染进程开放。隔离的素材集合和最多四份短期计划不替换桌面画布的当前计划。通过普通工作流执行器提交，沿用模型、历史与取消，状态查询按提交事件核对成品。外部接口和限制见[接入说明](docs/agent.md)。

验证时执行[协议与桌面回归](contracts/README.md#复测)。其中 `desktop/test/agent.cjs` 使用隔离的 Electron 资料和真实本机客户端，指定 `PF_AGENT_TEST_EXE` 为独立引擎的绝对路径可同时验证冻结版客户端。

## 模型环境与加速

- [模型状态](desktop/renderer/workspace/runtimeSettings.ts)区分可配置和可执行。BEN3、BEN2、RMBG 2.0 分别检查解释器、依赖、权重和设备。[权重加载](core/matting/workers/pixelflow_checkpoint.py)使用用户指定的实际文件。[BEN3 Worker](core/matting/workers/ben3_worker.py)与 BEN2 共用单次和常驻进程协议，使用官方 `predict_masks` 进行单图或批量推理。[模型注册表](core/matting/model_registry.py)锁定 BEN3 代码提交、权重版本和 SHA-256，安装包不内嵌模型。
- [首次加载](core/matting/inference.py)先检查隔离环境的解释器版本、位数和创建时的 Python 小版本。已有就绪记录时只向[推理进程](core/matting/workers/pixelflow_device.py)传入基础依赖，模型按需导入其余模块。CPU 子进程隐藏显卡，自动和 CUDA 模式在检测到显卡时执行小规模张量运算。仅自动模式在运算验证失败后以独立 CPU 进程重试一次。依赖导入失败时清除对应缓存并完整复检，手动校验仍独立运行。
- BEN2 标准配置和 BEN3 0.1.0 在独立进程中只延迟参数分配，正常构造位置编码等缓冲区。safetensors 的键、形状和精度完全匹配时用 `strict=True, assign=True` 绑定权重。BEN3 仅在构造期间替换网络工厂，保留官方权重键转换和设备迁移。结构不兼容时重新用原加载器构造，读取错误和内存不足直接上报。升级模型包后需复测 CPU 与 CUDA 的逐像素输出及候选分数。RMBG 2.0 沿用 Transformers 的本地加载器，指定文件时保持权重格式与路径。
- [ImageSR 进程](core/upscale/imagesr_worker.py)复用 Kandinsky 的 W4A8 空参数构造和权重绑定。首次导入时跳过 Diffusers 可选的文本模型支持，CPU 的 VAE 以一次转换完成 FP32 和通道布局调整。升级依赖时需复测直接加载、分层加载与 CPU。设置页仍校验完整环境。[运行时](engine/adapters/runtime.py)按相关设置释放会话，ImageSR 使用已校验的环境和权重版本，DLSS 复用前核对运行文件版本及实际路径。
- [加载计时](tools/acceptance/matting_load.py)复用 Windows Python 3.12、已校验的本机环境和权重。运行 `python -B tools/acceptance/matting_load.py --model ben3`，也可选 `ben2` 或用 `--device cpu` 只测内存加载。每轮新建引擎，分别记录首次和驻留时的 `runtime.matting` 请求耗时，再核对镜像变更与手动释放。结果保存在独立的 `build/acceptance/` 子目录。计时不含引擎启动、首图推理或文件输出，不清除系统文件缓存。
- [环境维护](engine/adapters/maintenance.py)和[常驻抠图进程](core/matting/inference.py)共用[子进程管理](core/runtime/process_tree.py)。Windows 维护进程加入 Job Object 后才接收指令。中断后根据[维护记录和备份](engine/adapters/maintenance_storage.py)恢复。常驻抠图进程在启动时加入独立的 Job Object，引擎退出时系统会回收受管进程。系统拒绝加入时记录诊断，保留原有的单进程关闭流程。
- 新建节点采用当前偏好，载入预设、模板或复制节点时保留显式配置。预览、规划及执行前核对已启用能力，缺失时说明原因并定位[设置](docs/settings.md#开发环境)。ImageSR 与抠图共用设备偏好，自动模式允许回退 CPU，显式 CUDA 不得静默改用 CPU。下载与安装要可取消、可诊断，完成后复检环境和权重。
- [透明缩放](core/image_processor.py)沿用 Pillow 采样方式。Windows x64 可选择 [Rust 像素库](native/README.md)做预乘和反预乘，加载自检失败时使用 NumPy。

## 开发与发布

- [开发版启动](README.md#开发环境)使用 Python 3.12 和[根目录依赖](requirements.txt)。若修改协议，更新 [requests.json](contracts/requests.json) 后执行 `node contracts/generate.mjs`，同步检查响应类型、Node 进程和 Python 引擎的测试。
- 对照[功能索引](docs/README.md#按任务查找)核对操作与成片。旧预设由用户主动导入，先备份并保留原件。[迁移测试](tests/test_engine_migration.py)覆盖重名、校验失败、中断和撤销。用[六项功能样本](tests/fixtures/qt_1_1_7_features.json)和[透明图样本](tests/fixtures/qt_1_1_7_transparent.json)核对[参数与布局](tests/test_engine_preset_compat.py)及[成片回读](tests/test_engine_service.py)，区分编码差异与实际像素变化。
- [构建检查](desktop/scripts/identity.mjs)核对标准版产品信息、图标和许可。经审核的许可或标准品牌变动需要同步更新这里的基准，许可按 LF 行尾计算 SHA-256。需要轮换公钥时先保存旧公钥与可信校验工具，供旧发行包核验。
- Windows 作者签名构建由[发行脚本](tools/release/origin.py)对程序文件和最终安装包分别签名。[主进程](desktop/main/release.mts)在连接引擎前按内置公钥与发行编号验证程序。独立取证请使用可信仓库中的[离线核验工具](tools/release/verify_release.py)，详见[发行核验](tools/release/README.md#离线核验)。
- [桌面构建](tools/release/build_desktop.py)调用 [Vite 配置](desktop/vite.config.mjs)读取公开产品信息，冻结本机引擎。Vite 构建时按 `config.py` 的 `APP_VERSION` [同步 npm 项目版本](desktop/scripts/sync-version.mjs)，只更新清单、锁文件顶层和锁文件根包的版本。打包器在构建后重新读取两份文件，核对 `dist/product.json`，使用同一版本生成目录和归档。Windows [安装器与启动器](tools/release/WindowsHost.cs)按文件清单校验，通过 `active.txt` 记录版本。用户工作区独立于程序目录。

[版本更新配置](README.md#版本更新配置) · [测试命令](contracts/README.md#复测) · [发行包验收](tools/release/README.md#验收) · [验收范围与限制](tools/release/README.md#验收范围与限制)
