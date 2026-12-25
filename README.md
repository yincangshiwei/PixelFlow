# PixelFlow · 图像处理工作台

**[使用指南](docs/README.md) · [工作流教程](docs/workflow.md) · [设置与迁移](docs/settings.md) · [技术文档](TECHNICAL.md) · [版本日志](resources/CHANGELOG.md) · [许可协议](LICENSE) · [GitHub Releases](https://github.com/yincangshiwei/PixelFlow/releases)**

PixelFlow 是一款在本机批量处理图片的桌面工具。把一组商品图拖进工作台，就能裁去四周透明留白、统一画布、加水印、压缩或排成 PDF。单个功能的参数可以保存为预设。多道工序可以连成工作流，保存为模板并按用途分组。

![PixelFlow 工作台显示同一批相机产品图的预览、画布参数、输出设置和处理日志](docs/images/workbench.png)

## 功能与演示

默认在 **批量模式** 统一处理图片。也可以切到[单图模式](docs/单图编辑.md)，单击[独立看图和钉图](docs/独立看图.md)，双击逐张编辑。两种模式都支持[按目录浏览和管理文件](docs/文件管理.md)。关闭主窗口默认保留在[系统托盘](docs/settings.md#关闭窗口与后台运行)。

从 **工具箱** 或 `Ctrl+K` 搜索功能，点击星标固定到顶栏。在[我的常用](docs/settings.md#常用工具与工作流模板)中拖动排序或自行分组，顶栏同步显示下拉菜单。标有「待开发」的入口只展示布局和示例。查看[功能开发清单](docs/功能开发清单.md#功能完成情况总览)，可按类别查找已实现的操作和后续计划。

**工作流** 首次打开是空白画布。可以直接添加节点，也可以从[模板库](docs/workflow.md#模板库)选择六个官方模板之一，或加载自己保存的模板。官方模板读取当前素材，使用本机桌面作为默认输出位置。核对清单并点击 **运行流程** 后才开始处理。

**[AI Agent 接入](docs/agent.md)** 在设置中按需开启。复制接入指令交给本机 AI 助手，通过 MCP、命令行或 HTTP 创建工作流、保存带说明的分组模板、预检和执行。桌面端与 Agent 共用模板库，单步任务也按工作流运行。

| 想完成的任务 | 操作说明与截图 |
| --- | --- |
| 检查规格、筛出坏图、按列导出 Excel | [图片质检与信息导出](docs/features/inspection.md) |
| 按日期或方向分目录、按文件名前缀分组编号或按表格改名、撤销原地改名 | [分类归档与高级批量重命名](docs/features/organize.md) |
| 对比重复和近似图片、勾选要保留的素材 | [图片查重](docs/features/dedupe.md) |
| 去背景、裁透明边、统一尺寸和留白 | [透明图处理](docs/features/transparent.md) · [抠图模型配置](docs/settings.md#抠图模型配置) |
| 旋转翻转、裁剪、一次生成多种尺寸、精准压缩、转格式、改 DPI、批量编号 | [基础处理](docs/features/basic.md) |
| 按倍率放大图片，保留透明通道 | [高清放大](docs/features/upscale.md) |
| 把多张图按页排成 PDF、PPTX 或 DOCX | [排版导出](docs/features/layout.md) |
| 添加水印、标识或按文件名匹配表格文字 | [图片叠加](docs/features/overlay.md) |
| 读取、批量修改或清除图片信息 | [元数据编辑](docs/features/metadata.md) |
| 一次生成多套成片，或把多步操作保存为模板 | [工作流、模板与可导入示例](docs/workflow.md) |

## 使用 Windows x64 版

当前维护的 Electron 桌面版为 **2.0.0-rc.5**。下载时请核对 [Releases](https://github.com/yincangshiwei/PixelFlow/releases) 上的版本号。若所需版本尚未发布，可以[从源码启动](#开发环境)或[自行打包](#打包与分发)。

处理失败时，可在 **设置 → [诊断与日志](docs/settings.md#诊断与日志)** 打开后台日志目录，按请求编号追踪错误，或导出本地诊断包。

运行下载的程序前，可用可信仓库中的[离线核验工具](tools/release/README.md#离线核验)检查 Windows 安装包或 ZIP。作者签名版启动时也会核对发行文件。进入 **关于 → 版本信息** 可查看发行标识及完整许可协议。自行构建标准版无需作者私钥。

- **安装版**　运行 `*-win-x64-Setup.exe`，安装器按 Windows 显示语言选择中文或 English，可在右上角切换。阅读并同意许可协议后即可为当前用户安装。首次安装默认使用 `%LOCALAPPDATA%\Programs\PixelFlow Desktop`，同时创建桌面和开始菜单快捷方式。首页可直接取消桌面快捷方式，展开 **自定义安装** 可更改位置和开始菜单选项。安装完成可直接启动，以后也可运行安装目录中的 `Launch.exe`。
- **免安装版**　完整解压 `*-win-x64.zip` 到独立目录，运行其中的 `PixelFlow.exe`。保留与程序同级的资源和依赖文件。

**更换安装位置**　输入完整目录时保留末尾的 `PixelFlow Desktop`，例如 `H:\Software\PixelFlow Desktop`。点击 **浏览** 时选父目录 `H:\Software`。模型和运行环境会按需保存在安装目录下，请选择可写且空间充足的位置。升级沿用原安装位置。需要补建桌面快捷方式时，在升级或重新运行同一安装包时勾选对应选项。[安装界面](docs/installer/README.md) · [升级、回退与卸载](docs/settings.md#升级与回退)

首次使用可先[导入图片并导出副本](docs/README.md#第一次处理图片)。导入旧预设时，打开 **设置 → 工作区 → 旧版预设 → 备份并导入**，选择包含 `presets` 的旧版根目录。[查看迁移与撤销方法](docs/settings.md#导入旧版预设)

界面支持中文和 English，首次按电脑语言匹配，没有匹配时默认中文。可在 **设置 → 工作区 → 界面语言** 切换，也可[修改或增加 JSON 语言包](docs/i18n.md)。

## 项目技术架构

[Vue 3 + TypeScript 界面](desktop/renderer/)通过 [preload](desktop/preload/index.mts) 调用 [Electron 主进程](desktop/main/index.mts)。主进程负责文件选择、路径授权和覆盖确认，通过标准输入输出与 [Python 引擎](engine/)交换 JSON 消息。引擎负责预览、规划输出、调度批次与工作流、写入成片和恢复任务。

图像处理复用 Pillow 和 NumPy，RAW 由 rawpy 解码。AI 抠图在独立 Python 环境中运行。透明缩放、内部保护、透明裁边和 DLSS 透明通道还原可选用 [Rust 像素库](native/README.md)加速。详见[技术文档](TECHNICAL.md)和[消息协议](contracts/README.md)。

## 项目结构

| 路径 | 职责 |
| --- | --- |
| [desktop/](desktop/) | Electron 主进程、预加载脚本、工作台和工作流界面 |
| [engine/](engine/) · [contracts/](contracts/) | 本机服务、处理流程、消息定义与类型生成 |
| [services/](services/) | 引擎使用的功能目录、素材集合、导入与参数规则 |
| [core/](core/) · [native/](native/) | 图像算法、模型与放大引擎、可选原生加速 |
| [resources/](resources/) · [config.py](config.py) | 图标、安装器主图、版本日志、应用名称和版本配置 |
| [editions.example.json](editions.example.json) | 经作者授权的定制发行配置示例。真实信息只写入本机的 `editions.local.json` |
| [requirements.txt](requirements.txt) · [desktop/package.json](desktop/package.json) | Python 引擎和 Electron 桌面端的依赖清单 |
| [tests/](tests/) · [desktop/test/](desktop/test/) | Python 回归、桌面交互与成包测试 |
| [tools/release/](tools/release/) · [tools/acceptance/](tools/acceptance/) | 桌面构建、安装器和验收脚本 |
| [docs/](docs/README.md) | 使用说明、[工作流示例](docs/examples/)和[全项目功能清单](docs/功能开发清单.md) |
| [LICENSE](LICENSE) | 个人非商业使用与二次开发、免费分享、企业内部使用与品牌授权条件 |

## 环境要求

| 用途 | 需要准备 |
| --- | --- |
| 使用发行包 | Windows x64，已在 Windows 11 验证。常规处理无需另装 Python 或 Node.js |
| AI 抠图 | 为 BEN3、BEN2、RMBG 2.0 中要用的模型分别[配置环境与权重](docs/settings.md#抠图模型配置)。仅就绪的模型可选 |
| DLSS 高清放大 | 当前程序要求 NVIDIA RTX 40 系或更新架构，另需适用的驱动和[独立运行时](docs/settings.md#高清放大引擎) |
| ImageSR 高清放大 | Windows x64、独立 Python 3.12 环境和约 2.45 GB 权重。优先使用支持原生 BF16 的 NVIDIA 显卡，显存紧张时分层加载，也可仅用 CPU 和系统内存。[查看设备实测与使用说明](docs/features/upscale.md#imagesr-放大) |
| 源码开发 | x64 Python 3.12、Node.js 22.12 或更高版本及 npm。依赖见 [Python 清单](requirements.txt)和 [desktop/package.json](desktop/package.json) |
| 构建 Windows 安装包 | 另需 .NET Framework 4.8 的 x64 编译器和 WPF 程序集。Rust 仅在启用可选加速时需要 |

## 开发环境

新增或扩展功能时，先查[功能开发清单](docs/功能开发清单.md)，按[设计与评审要求](docs/功能开发清单.md#新功能设计与评审)记录场景和验收样本。实现路径见[技术文档](TECHNICAL.md#新功能的扩展流程)。

开发、测试与打包共用根目录的 [requirements.txt](requirements.txt)。在仓库根目录打开 PowerShell，确认 `python --version` 显示 3.12 后，创建虚拟环境并安装依赖。若同时安装了多个版本，可将首行的 `python` 换成 Python 3.12 解释器的完整路径。

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
npm.cmd --prefix desktop ci
```

构建并启动桌面版。首次启动或首次直接打包时，会按锁定版本准备 Electron 运行文件。缓存中没有对应版本时需要联网。修改界面、主进程或版本信息后重新构建。

```powershell
$env:PF_PYTHON = (Resolve-Path .\.venv\Scripts\python.exe).Path
npm.cmd --prefix desktop run build
npm.cmd --prefix desktop start
```

首次从源码构建、启动或打包时，项目会把根目录的 [editions.example.json](editions.example.json) 复制为 `editions.local.json`，已有文件会保留。个人和企业内部使用标准版均无需填写。取得作者书面定制授权后，可修改 Git 忽略的本地文件，或[指定仓库外的配置](tools/release/README.md#多企业发行)。安装版和免安装版运行时均不生成此文件。

在 Windows 上，源码和项目内默认位置的构建产物使用项目根目录。环境在 `runtime/envs/<模型>`，权重在 `models/`，设置和历史在 `workspace/<产品名>/`。移出项目的免安装版使用自己的解压目录，安装版使用稳定的安装根目录。测试请使用[隔离回归命令](contracts/README.md#复测)。

## 打包与分发

完成上述依赖安装后，在仓库根目录按需选择一条命令。

**标准版**默认使用公开配置，无需填写 `editions.local.json`。

```powershell
.\.venv\Scripts\python.exe -B tools/release/build_desktop.py
```

**企业定制版**须取得作者书面授权，由作者使用 `--author-sign` 签发。用 `--edition` 选择仓库根目录 `editions.local.json` 中的配置。将示例中的 `studio` 换成实际的顶层键名，注意大小写。

```powershell
.\.venv\Scripts\python.exe -B tools/release/build_desktop.py --edition studio --author-sign
```

如需读取其他位置的配置文件，先将环境变量 `PF_EDITIONS_FILE` 设为该文件的绝对路径，再用 `--edition` 选择其中的条目。详见[多企业发行](tools/release/README.md#多企业发行)。

Windows 产物位于 `dist/desktop/<产品名>-<版本>-win-x64/`，标准版的产品名为 `PixelFlow`。目录中包含安装包、免安装 ZIP、可直接运行的目录和 `SHA256SUMS.txt`。再次执行同一命令会在构建成功后[自动覆盖同名产物](tools/release/README.md#同名构建覆盖)。想保留上一份时，可加 `--tag local2`。

Windows 默认生成本地构建。按[许可协议](LICENSE)分享时请附上校验摘要。带[作者签名](tools/release/README.md#作者签名与交付)的发行版还须保留配套的 `artifacts.origin` 和 `artifacts.origin.sig`，方便接收者核验。模型权重、模型环境及 DLSS 运行时由用户另行配置。参阅 [Windows 构建与验收](tools/release/README.md)和[升级与回退](docs/settings.md#升级与回退)。

## 版本更新配置

1. 应用版本号只需修改 [config.py](config.py) 的 `APP_VERSION`，例如 `APP_VERSION = "2.0.0-rc.5"`。界面、工作流引擎与发行包共用该版本号。
2. 在 [resources/CHANGELOG.md](resources/CHANGELOG.md) 手动填写更新内容。沿用二级标题写日期、三级标题写版本的结构。
3. 正常[打包](#打包与分发)即可。仅构建桌面端时运行 `npm.cmd --prefix desktop run build`。两种方式都会自动同步 [package.json](desktop/package.json) 和 [package-lock.json](desktop/package-lock.json) 的项目版本，无需运行 `npm version`。提交版本变更时一并提交同步后的两个文件。
4. 构建后在 **关于 → 版本信息** 和 **版本日志** 核对版本、署名及更新内容。完成[回归测试](contracts/README.md#复测)与[安装包验收](tools/release/README.md#验收)后再分发。

## 许可证

本版本采用自定义的 [PixelFlow 软件许可协议 1.0](LICENSE)。版权所有 © 2026 [SEQL](https://github.com/yincangshiwei)。

| 使用场景 | 许可条件 |
| --- | --- |
| 个人使用和二次开发 | 允许免费用于非商业目的。商用须事先取得作者书面授权 |
| 个人免费分享源码或成品 | 保留原署名、版权、作者主页和项目来源，附上相同协议。修改版须标明非官方、修改者及主要改动 |
| 企业内部使用 | 可免费使用全部功能，包括处理自家商品图、制作宣传资料并用于经营。须保留 PixelFlow 名称、图标、作者署名、版权和链接等原有信息 |
| 企业改名、换图标、更改署名或对外分发 | 须事先取得作者针对相应用途的书面授权。企业内部使用许可不包含这些权限 |
| 转售、商业集成或对外提供收费处理服务 | 个人和企业均须事先取得作者书面授权 |

完整条款见 [LICENSE](LICENSE)，授权请联系[作者](https://github.com/yincangshiwei)。此前版本已授予的许可不变。第三方依赖、模型权重和外部运行时分别适用各自的许可，使用前请核对其商用与分发条件。
