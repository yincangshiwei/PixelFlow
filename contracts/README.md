# PixelFlow 本机服务 v1

[项目首页](../README.md) · [技术文档](../TECHNICAL.md) · [工作流使用指南](../docs/workflow.md) · [成包验收](../tools/release/README.md#验收)

[主进程](../desktop/main/index.mts)通过 [Node 客户端](../desktop/main/engine-client.mts) 调用 [Python 服务](../engine/interfaces/stdio.py)，核对调用窗口、路径授权、覆盖确认及计划身份。[preload](../desktop/preload/index.mts) 向界面提供限定操作。解释器、数据目录和原始协议均由主进程掌握。

## 基础处理计划

`basic_process` 保持参数版本 1。新字段 `geometry`、`sizes` 和 `precision` 缺省时兼容旧参数。启用缩放后，主规格加最多 7 个附加规格会展开为独立目标。多规格的目标 `entry_id` 用于进度、成片和重试，`inputs[0]` 是原素材 ID。多规格不能覆盖原图或覆盖上游的单份成品。

临时修正随 `output.plan` 的 `crop_overrides` 提交，键为所选素材 ID，值包含 `version`（导入返回的 `source_version`）及方向调整后画面中的像素坐标 `x`、`y`、`w`、`h`。同一原图的各规格共用裁框。修正随计划冻结，恢复时保留，不写入预设或工作流。

## 复测

按[开发环境](../README.md#开发环境)准备 Python 3.12 和 Node.js。在仓库根目录激活虚拟环境后执行以下命令。Python 测试与打包共用[根目录依赖](../requirements.txt)。[旧预设验证](../tests/test_engine_preset_compat.py)读取固定样本。管道测试使用临时目录和测试像素，不需要模型或桌面窗口。

```powershell
$env:PF_PYTHON = (Get-Command python.exe).Source
node contracts/generate.mjs --check
npm.cmd --prefix desktop run build
& $env:PF_PYTHON -m unittest discover -s tests -q
npm.cmd --prefix desktop test
```

以下回归通过隔离的 Electron 测试窗口调用本机引擎。启动前完成上述构建，使用同一 PowerShell 会话。

```powershell
Push-Location -LiteralPath desktop
try {
    node test/desktop.cjs
    node test/import-folders.cjs
    node test/thumbnail-scroll.cjs
    node test/result-previews.cjs
    node test/log-i18n.cjs
    npm.cmd run test:diagnostics
    node test/selection.cjs
    node test/features.cjs
    node test/settings.cjs
    node test/device-info.cjs
    node test/preview.cjs
    node test/file-tools.cjs
    node test/file-presets.cjs
    node test/rename-prefix.cjs
    node test/inspection.cjs
    node test/geometry.cjs
    node test/geometry-retry.cjs
    node test/precision.cjs
    node test/single.cjs
    node test/single-names.cjs
    node test/single-motion.cjs
    node test/single-switch.cjs
    node test/single-model.cjs
    node test/desktop-windows.cjs
    node test/source-files.cjs
    node test/encoding.cjs
    node test/scale.cjs 100
    node test/imagesr.cjs
    node test/long-paths.cjs
    node test/recovery.cjs
    node test/workflow.cjs
    node test/tools.cjs
    node test/templates.cjs
    node test/agent.cjs
} finally {
    Pop-Location
}
```

Windows 下可在仓库根目录运行 `& $env:PF_PYTHON -B -X utf8 tools/acceptance/windows_input.py --single`。下表各项只替换最后一个参数，均在独立桌面使用临时素材，不切换用户桌面或读写系统剪贴板。

| 参数 | 覆盖范围 |
| --- | --- |
| `--single` | 顶栏滑动与点击、[原生另存框的默认名及转格式](../desktop/test/single-names.cjs)、工具切换、临时预览、保留或应用当前效果、跨重启恢复、权限失败和窄窗。读取 Windows 原生文件名后取消，其他另存路径由测试夹具提供 |
| `--motion` | [拖动和微调](../desktop/test/single-motion.cjs)、另存回读及 [4096 × 2304 连续移动采样](../desktop/test/motion-sampling.cjs)。统计文字位置变化、可见性、帧回调间隔及预览请求数，不测显示器实际帧率 |
| `--single-matting` | 可选离线验收。使用已有的 `models/matting/ben3` 权重和 `runtime/envs/ben3/.venv` 中的库。验证首次加载、已驻留模型试看、全尺寸结果逐像素比对和模型释放 |
| `--panels` | 独立看图、正反向连续拖动、放大后平移、缩放锚点、钉图、托盘和退出确认。可配合 `PF_TEST_SCALE` 验证不同显示比例 |
| `--tray` | 核对 Windows 应用标识传参，拦截并检查中英文首次后台提示。在真实 Electron 窗口上触发通知点击、托盘事件和菜单命令，检查主窗及退出确认窗的可见性、焦点和进程退出 |

Windows 的原生选择器、剪贴板、维护中断、单功能和工作流恢复另有[成包验收](../tools/release/README.md#验收)。可为窗口测试进程设置 `PF_TEST_SCALE` 为 `1`、`1.25`、`1.5`、`1.75` 或 `2`。预览测试额外设置 `PF_TEST_COMPACT=1`，可核对小屏适配后 1:1 显示。测试使用专用目录，完成后清除测试变量。

[请求定义](./requests.json)同时驱动 Python 校验和[请求类型](./requests.mts)生成。改变字段时运行 `node contracts/generate.mjs`，同步核对[响应类型](./responses.mts)、Node 测试和 Python 测试。

### 按改动选择回归

| 改动 | 检查范围 |
| --- | --- |
| 入口与参数 | [工具目录](../desktop/test/tools.cjs)、[选图](../desktop/test/selection.cjs)、[功能面板](../desktop/test/features.cjs)核对快捷入口、草稿保留、组合校验、无效输入和选中范围。待开发入口与[清单编号](../docs/功能开发清单.md)一致，不能启动任务 |
| 图像与预览 | [预览](../desktop/test/preview.cjs)核对缩放、连续切换与过期应答。[试压](../desktop/test/encoding.cjs)核对实际编码字节数及外部改图后的重新规划。透明图测试覆盖无 Alpha、多主体、边缘噪点和半透明细节 |
| 预设与恢复 | [迁移](../tests/test_engine_migration.py)覆盖主动导入、备份和撤销。[恢复](../desktop/test/recovery.cjs)检查重启前后的参数、序号、目标及已提交文件，注入取消、重试和源文件变化 |
| 工作流 | [模板](../desktop/test/templates.cjs)核对桌面重定向和模板复用。[工作流](../tests/test_engine_workflow.py)覆盖目录隔离、目标冲突、分支失败、覆盖后中断、日志回放与恢复。[真实 BEN2 专项](../tools/acceptance/workflow_ben2.py)用 8 张图验证串联的 2 页 PDF 和并行的 8 张 PNG、8 张 JPG、1 份 PDF |

## 大批量复测

按上方步骤构建后，在同一 PowerShell 会话的仓库根目录运行。快速检查可只跑上方的 100 张用例。以下命令会在隔离目录生成样本。

```powershell
& $env:PF_PYTHON -B -X utf8 tools/acceptance/basic_throughput.py
$previous = $env:PF_SCALE_RESUME
Push-Location -LiteralPath desktop
try {
    $env:PF_SCALE_RESUME = '1'
    node test/scale.cjs 100 500 1000 5000 10000
} finally {
    $env:PF_SCALE_RESUME = $previous
    Pop-Location
}
```

- [基础处理对照](../tools/acceptance/basic_throughput.py)用 16 张 1920 × 1080 JPEG，串行与默认调度交替各跑五批。比较中位耗时、工作集、提交次序、日志、回放和成片。原件摘要必须保持不变，跨进程比较成片时仅排除 ICC 头的创建时间。
- [窗口规模测试](../desktop/test/scale.cjs)在 1366 × 740 窗口将小尺寸 RGBA PNG 压成 JPG。核对首屏挂载数量、缩放锚点、清空筛选、事件顺序和逐图写出。5,000 张及以上会中途取消，设置 `PF_SCALE_RESUME=1` 后重启续跑，检查已提交文件的修改时间、最终数量、格式和尺寸，再重启回读。
- 记录平台、构建、输入规模、导入到首项出现的时间、取消到终态的时间、重启恢复和完整处理耗时。渲染进程工作集不含主进程、引擎和模型，界面脚本耗时也不等于屏幕呈现时间。大图、实拍 RAW、真实推理和成包冷启动须分别测量。另见[调度与性能边界](../TECHNICAL.md#批量调度与性能边界)、[调度测试](../tests/test_image_schedule.py)、[分页测试](../tests/test_engine_service.py)。

## 消息与调用顺序

源码模式下，宿主以 `python -X utf8 -m engine --data-dir <工作区目录>` 启动单一常驻服务。成包版本使用独立引擎。标准输入输出每行一个 UTF-8 JSON 对象，单行最多 4 MiB，诊断走 stderr。标准输入关闭时停止接收请求，取消尚未完成的工作并等待收尾。调用方应在收到终态后再正常关闭连接。

```json
{"protocol_version":1,"request_id":"r1","method":"hello","params":{}}
```

```json
{"protocol_version":1,"request_id":"r1","result":{"protocol_version":1,"max_bytes":4194304}}
```

响应通过 `request_id` 关联请求，包含 `result` 或 `error`。错误含 `code` 和 `message`。格式无法解析时请求编号为 null。事件用 `job.event` 或 `workflow.event`，正文在 `params`。预览通过资源编号传递，消息中不嵌入图像字节。

| 调用 | 约定 |
| --- | --- |
| `hello`、`feature.list` | 启动时核对版本与长度。返回六项功能及默认参数。模型与放大后端的可用性在预览、规划和运行时另行检查 |
| `files.analyze` | 传工具名、功能参数和 `entry_ids` 或 `all_entries`。导表、归档和改名副本另传与 `output.plan` 共用的 `policy`，禁止覆盖和混入独立路径。导表仅接受桌面或自定义目录。原地改名仅传 `options.in_place=true`，无输出策略。质检和查重只供核对 |
| `files.execute / undo` | 确认后仅传最近预览的 `plan_id` 或本次会话最近一批原地改名的 `undo_id`。已成功的行更新素材版本，部分撤销可处理冲突后重试 |
| `files.status / cancel` | 传 `job_id` 查询进度或请求取消。完成后按 `offset` 分页读取行，取消不会回滚已提交文件 |
| `import.add / references / remove / clear / refresh` | 添加已授权的绝对路径，递归目录并保留相对路径，支持 HTML、DOCX、PDF 抽图。外部引用另行确认。刷新返回条目版本并使旧计划失效，需同步重算清单及关联页面预览 |
| `single.apply` | 按 entry_id、source_version 和可选 edit_id 核对输入，应用单图工具，返回全尺寸副本的 edit_id、尺寸、格式和提示。独立于批次续跑记录 |
| `single.info / single.save` | 宿主核对原件、覆盖能力与目标版本，由用户选择路径并确认替换。写入前再次校验原图和目标，提交后返回路径与版本 |
| `single.discard` | 回收已被替换的历史步骤。只移除清单、来源、文件版本均匹配的指定缓存副本 |
| `preview.request` | 指定条目及源版本、原图或草稿、选项、视口和 revision。单图与 `metadata.read` 可传 edit_id 读取已应用的步骤。排版同时传 entry_ids 或 all_entries。基础处理启用压缩时，单张按实际编码试压，宫格和列表传 `viewport.encoding_preview: false` 跳过试压。相同 slot 的新版本会取消旧预览 |
| `preview.cancel` | 按 slot 和 revision 取消排队或计算中的预览。返回 cancelling，原请求单独返回 cancelled。ImageSR 会终止该次推理，其他位置的预览和正式批处理不受影响 |
| `result.open`、`workflow.open` | 用成功记录和文件版本回读实际产物。单功能区分 main、matting 和 source，工作流按 run_id 和已提交路径定位。文档页码从 0 开始 |
| `preset.list / load / save / delete` | 传 feature_id 与 schema_version。文件工具使用 `check`、`info`、`archive`、`rename`、`dedupe` 与版本 1，规则不含输出策略或原地操作。default 为只读出厂值。重名保存需 overwrite。显式导入旧字段时传 legacy，未知键报错。内容与选中项一起原子更新至 `presets/<feature_id>/library.json` |
| `preset.peek / validate / rename`、`migration.import / latest / undo` | 预读、校验和改名按功能分区。迁移显式指定目录，撤销使用 migration_id。保留旧文件与备份 |
| `metadata.read`、`font.list`、`asset.info` | 按条目和源版本读取元数据，查询本机字体及获授权图片的尺寸等信息 |
| `output.plan` | 传有序 entry_ids 或 all_entries、选项和策略。返回 plan_id、confirm_required 以及 targets。桌面和自定义模式均由宿主提供已解析 root_dir。原图目录按每个输入的父目录决定。客户端在编辑后应立即丢弃旧计划，服务在重规划、导入变更或载入预设时使旧计划失效 |
| `batch.start` | 仅消费当前有效 plan_id。需要覆盖时显式传 confirm_overwrite，替换未完成批次时传 replace_unfinished。返回 session_id 与 job_id，第一条任务事件在应答之后 |
| `batch.cancel / resume` | 指定当前 session_id 和最新 job_id。取消请求等待 finished 才算结算。resume 的 mode 取 resume 或 retry，分别处理未完成或失败项，返回同批新轮次 |
| `job.replay` | 传 job_id，after 为上次已收序号，默认 0。每页最多 100 条，more 为真时继续读。同一 job_id 内按 seq 去重。跨进程可回看已落盘事件 |
| `session.list / snapshot`、`history.list / query` | 先列出批次，再分段恢复计划和状态。历史日志按区域查询，可用批次、节点、级别、关键词和游标缩小范围 |
| `workflow.plan / start / cancel / retry` | 先预检输入、节点依赖、目标冲突和目录权限，再按 plan_id 开始。start 可附最终显示名称 name。重试传原 run_id、attempt 和 execution_key，覆盖需要重新确认 |
| `workflow.list / snapshot / replay` | 从运行历史恢复流程、计划、节点状态和按序号追加的事件。重放用 after_seq 翻页 |
| `workflow.agentPlan / workflow.agentStart` | 仅主进程使用。输入路径经确认后隔离导入，`output_dir` 限定非覆盖成品范围。使用独立的预检计划，不修改桌面素材或画布计划。执行、历史与取消复用工作流。外部协议见 [Agent 接入](../docs/agent.md) |
| `runtime.get / update / start / cancel` | 探测、校验和维护本机环境。用 `runtime.update` 的 `patch.batchAcceleration` 修改本机档位。`off` 逐项执行，`standard`（默认）按步骤分批处理，`high` 在相同的抠图资源上限内并行执行下一批推理和上一批后处理，其他批量任务可使用更多 CPU 和内存。旧配置 `autoBatch=false` 沿用关闭。运行中禁止修改。单独切换不重载模型，不改变预设与任务指纹。维护期间由服务限制冲突操作 |
| `runtime.matting` | 传 model 与 action（load 或 release），在预览队列中加载或释放常驻模型。返回实际会话 session（无则为 null）及 error。客户端等加载成功后发起抠图预览或普通处理。用 `runtime.update` 的 `patch.mattingIdle` 保存释放策略，字符串 10、30 代表空闲分钟数，hidden 代表隐藏且任务结束后释放，off 关闭自动释放 |
| `runtime.monitor` | 工作台显示时低频查询系统 CPU 百分比、内存及首张 NVIDIA 显卡显存（已用与总字节数），未知为 null。显存由后台线程读取，返回最近一次完成的采样。附带当前常驻抠图会话 `session`，不重复探测静态设备信息 |
| `runtime.visibility` | 启动和窗口可见性变化时传 `hidden`，隐藏期间停止资源轮询。即使首次启动时隐藏，也返回当前抠图会话 `session` 和静态设备信息 `hardware`。每个引擎首次查询后缓存 [HardwareSnapshot](responses.mts)，包含系统版本、处理器名称、物理核心数和逻辑线程数、总内存及 Windows 当前显示适配器的名称、驱动版本和显存。容量以 MiB 计。无法读取的字段为 null，未识别到适配器时为 []，整体探测失败时 `hardware` 为 null。设备列表不代表本次推理使用的设备 |

### 素材范围

`import.add`、`import.references` 和 `import.remove` 返回当前有序集合的 `collection.id` 和 `collection.count`。当界面持有完整集合并按导入顺序处理全部素材时，用 `all_entries` 传这个编号，部分处理或重排序时传 `entry_ids`，两者互斥。增删或清空会使原编号失效。引擎仍逐个检查文件可访问性和输出冲突。

普通批次在规划时核对导入时的文件版本。外部应用修改原图后，先用 `import.refresh` 显式刷新该项，检查新预览后再执行。程序成功写回原图时沿用提交事件中的成片版本。未勾选的工作区原图仍受保护，主图与透明副本都不得覆盖其他素材。续跑和重试也检查新导入的素材。

`workflow.plan` 也可用 `all_entries` 引用当前集合。勾选覆盖整个输入集合时传 `selected_all: true`，只勾选部分时传 `selected_ids`。工作流里不使用工作台素材的路径节点仍可独立运行。

### 导入、计划和批次快照分页

[宿主](../desktop/main/pages.mts)向本机引擎请求每页 1,024 项。每页可指定 1–2,048 项，[引擎](../engine/interfaces/paging.py)按 4 MiB 消息上限进一步缩小页长。省略分页参数时沿用单帧模式，超限时返回错误。分页只影响响应，原请求仍须符合单行长度限制。

- `import.add`、`import.references` 和 `output.plan` 传 `page_size`。结果带 `cursor` 时，导入调用 `import.page`，清单调用 `output.page`，参数仅含本次返回的 `cursor`。按顺序拼接各页数组，直到响应不带游标。导入的外部引用在拼接后逐组确认。所有页都通过大小检查后才登记新素材。
- 游标只能使用一次。新导入或集合变更使旧导入游标失效，重新规划或清单失效后不能继续读取旧清单。清单未读完时拒绝 `batch.start`。单项超限时须缩小分组或精简参数。
- `session.snapshot` 传 `session_id`、`job_id`、`limit` 和从 0 开始的 `offset`。每页包含同一计划的参数、策略、分页目标和对应状态。用 `next_offset` 读取下一页，缺省时结束。不能按固定页长推算偏移。恢复失败时界面记录问题，继续读取其他批次。

### 预览资源

桌面[缩略图缓存](../desktop/renderer/preview/thumbnails.ts)只在当前窗口保留已解码的宫格和列表图片，按最近使用顺序淘汰，上限为 256 张或 25,165,824 像素。来源、文件版本和尺寸参与匹配，成片还需匹配批次、轮次和输出路径。过期前 5 秒停止复用，重进效果预览、手动刷新或恢复移出项时重新核对。清空和移出预览仅在本机记录本轮隐藏的序号，不改变引擎批次或文件。

预览返回 `resource_id`、`expires_at`、当前请求的 `revision`、原始和预览尺寸等。主进程登记后可通过 `pf-preview://image/<resource_id>` 读取。相同内容的新请求可以复用同一 PNG，界面按 revision 丢弃迟到应答。文件缺失或版本变化时重新生成缓存，原图或实际成片版本不匹配时要求核对文件。

图片叠加、PDF 和 PPTX 的单张草稿可在非图块请求中传 `viewport.interactive: true`。主资源仍为完整合成图。存在可见元素时，响应可另带 `motion.background` 和以图层下标为键的 `motion.layers`，值为同一有效期的临时 PNG 资源 ID。底图最长边 1536 像素，图层最长边 1024 像素并共享 4194304 像素预算。拖动时按 `details.layer_boxes` 顺序和原始尺寸投影，松手再请求完整预览。若无分层资源，选框仍可移动。宫格、列表、原图、DOCX、图块与正式输出不依赖这些资源。

[服务入口](../engine/interfaces/stdio.py)为预览、单功能结果和工作流结果共用一个工作线程，同时最多接纳 32 个尚未完成的请求。队列满时返回 `busy`，调用方只需重试当前视口仍需要的请求。[预览服务](../engine/adapters/previews.py)限制 `viewport.max_size` 为 1–4096 像素，局部图块的宽高也不能超过 4096 像素。

引擎的解码及中间图常规预算为 192 MiB。超过此预算的 ImageSR 结果可以单独占用整图缓存，最多为成品像素保护上限乘每像素 4 字节，切换缓存条目时释放。PNG 文件预算为 256 MiB，空闲过期时间均为 300 秒。资源可能因容量限制提前淘汰。导出与结果回读不依赖预览缓存的存活时间。

效果预览绑定源版本和草稿，处理结果绑定成功记录和产物版本。回读失败时返回实际原因，不能用当前草稿重绘替代。覆盖后若原图不可用，应明确标注。文档按文件和页码回读，保留对应的输入集合。

### 工作流文件

[工作流文件](../desktop/renderer/domain/workflow.ts)的版本独立于本机服务协议。v2 包含 `version`、`name`、`nodes`、`edges`。节点的 `params` 只存功能参数，`output` 保存独立输出开关、路径、名称和策略。`output.options.routing` 可选 `auto`、`local`、`replace`，分别表示自动沿用、本节点指定、覆盖上游。未指定时保留旧路径规则。边的 `port` 区分 `result` 主结果和 `saved` 保存目录及其本批清单。

[桌面导入](../desktop/renderer/workflow/document.ts)限制为 8 MiB、128 个节点和 256 条边。导入 v1 时关闭旧功能节点的独立输出，补齐边的 `result` 端口，保留已有参数、位置和保存节点。拒绝未知版本、重复节点 ID、非法端口及环路。文件能载入只代表结构有效，运行前仍需校验输入、路径授权、冲突和资源，且单次协议请求须符合 4 MiB 限制。

### 透明图规划示例

以下示例中的 entry_ids 使用 `import.add` 实际返回的条目 ID。策略为原图目录另存副本。

```json
{
  "protocol_version": 1,
  "request_id": "r3",
  "method": "output.plan",
  "params": {
    "feature_id": "transparent_image",
    "schema_version": 1,
    "entry_ids": ["替换为真实条目ID"],
    "options": {"enable_layout": false, "enable_trim": true, "output_format": "png"},
    "policy": {"mode": "copy"}
  }
}
```

新工作区使用 CSS 色值。JPG 在透明画布或关闭布局时必须提供不透明的 `jpg_background`。画布开启时检查 Pillow 像素预算，另需按实测评估大图并发和缓存。

### 事件与恢复

- 每轮依次出现 started、各条目的 processing 与 succeeded / failed / interrupted、唯一的 finished。终态包含 round 与 batch 汇总。实际产物路径取自 succeeded，规划路径仅用于核对。
- [主进程](../desktop/main/event-batch.mts)按 40 ms 或 100 条合并普通批次通知，开始和结束立即发送。按批次和轮次归属事件，发现序号缺口用回放补齐。旧轮次事件只补记录，不覆盖当前轮次。取消在安全点生效，已提交文件保留。收到唯一的 finished 后再结算。
- 同一进程保留最近 1,024 次成功的 `batch.*` 和 `workflow.start / cancel / retry` 控制回执。相同请求编号和内容返回原回执，同号不同内容会被拒绝。续跑与重试使用新请求编号，保留原参数、序号、目标和文件指纹。
- 事件按功能写入 `logs/<feature_id>/current.log`、`history/YYYY-MM-DD.log` 和 `jobs/<job_id>.jsonl`。启动时读取 `sessions/<feature_id>.json` 和各轮日志，通过 `session.list`、`session.snapshot` 查询。写入状态不明且目标已变化时标为 `uncertain`，跳过自动续跑。
- 工作流执行记录在 `workflows/runs/<run_id>/`。覆盖原件前先冻结共享输入，保存 `stage/originals.json` 的 SHA-256 清单。旧记录没有摘要时只能从版本匹配的未覆盖原件重新创建快照。已覆盖且无法验证的原图禁止自动恢复。
