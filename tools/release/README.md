# 构建和验收 Windows x64 桌面版

[项目首页](../../README.md) · [版本更新配置](../../README.md#版本更新配置) · [作者签名与交付](#作者签名与交付) · [离线核验](#离线核验) · [密钥管理](密钥管理.md) · [多企业发行](#多企业发行) · [运行目录](#运行目录) · [技术文档](../../TECHNICAL.md) · [Python 依赖](../../requirements.txt)

在仓库根目录打开 PowerShell，使用已激活的 x64 Python 3.12 虚拟环境。另需 Node.js 22.12 或更高版本、npm、.NET Framework 4.8 的 x64 编译器和 WPF 程序集。构建时 Electron 版本须与 [package.json](../../desktop/package.json) 中的版本一致。使用独立虚拟环境可以避免意外打入本机开发依赖。

## 构建

```powershell
python -m pip install -r requirements.txt
npm.cmd --prefix desktop ci
$env:PF_PYTHON = (Get-Command python.exe).Source
python -B tools/release/build_desktop.py
```

[构建脚本](build_desktop.py)在首次直接打包时检查 Electron 运行文件，缺少时由已安装的 Electron 包获取并校验。随后核对协议、运行类型检查、构建界面，用 PyInstaller 冻结本机引擎，最后生成未签名的 Setup、免安装 ZIP、SHA-256 摘要和可直接启动的完整程序目录。默认位置为 `dist/desktop/PixelFlow-2.0.0-rc.1-win-x64/`。重复执行会[覆盖同名构建](#同名构建覆盖)。

- 默认使用 NumPy 和 Pillow。要加速透明缩放、抠图内部保护、弱边裁切及 DLSS 透明度还原，使用 `python -B tools/release/build_desktop.py --rustc rustc.exe`，也可给出编译器的绝对路径。Windows x64 可使用带标准库和配套链接器的 [Rust 官方独立工具链](https://forge.rust-lang.org/infra/other-installation-methods.html)。[源码模式](../../native/README.md#源码模式启用)可以单独构建像素库。BEN3 独立验证程序及其运行库和模型不随安装包分发。
- `--engine <目录>` 可复用同平台、相同源码版本的独立引擎。传入包含 `pixelflow-engine.exe` 的目录。构建脚本校验协议摘要，不检查其余源码版本。引擎改动后须重新冻结。`--engine` 和 `--rustc` 二选一。
- 默认使用 `--edition standard`，只读取 [config.py](../../config.py) 的公开产品信息。所有发行版共用 `APP_VERSION`。修改版本后直接打包即可，桌面构建会同步 `desktop/package.json` 和 `desktop/package-lock.json` 的项目版本，已一致时不写文件。打包器在构建后重读并核对项目版本和产品版本。更新内容仍需手动写入[版本日志](../../resources/CHANGELOG.md)。
- 安装包内的 `resources/app/LICENSE` 和「关于 → 版本信息 → 软件许可协议」均来自[根目录许可](../../LICENSE)。程序根目录的 `LICENSE` 属于 Electron。前端依赖声明位于 `resources/licenses`，冻结依赖的版本和许可位于 `resources/engine/licenses`。模型权重、推理环境、DLSS 运行时及本地配置不随包分发。
- [Windows 打包脚本](windows.py)将 WPF 窗口、[「光圈」主图](../../resources/installer/aperture.jpg)、图标和许可协议嵌入安装包与 `Launch.exe`，可离线使用。安装空间按解压后文件大小和额外余量估算，不含后续按需下载的模型与推理环境。[三套网页原型](../../docs/installer/README.md#离线原型)仅用于设计评审，不参与打包。

## 同名构建覆盖

产品名、版本、平台、架构和标记相同时，重复执行原命令即可更新整套成品。要并排保留多个构建，可换用 `--tag local2` 或指定其他 `--dest`。不同标记和相邻目录互不影响。

构建脚本在目标目录旁暂存新包，用现有平台打包器生成程序目录、归档、摘要及可选签名，全部成功后再替换。请预留新旧两套成品同时占用的空间。打包或签名失败时原成品仍在，替换失败时尝试恢复原目录。密钥备份和独立发行记录沿用原保护规则。

成品目录只用于打包。若其顶层有额外文件，或展开程序旁已有 `workspace/`、`models/`、`runtime/`，脚本会把旧目录保留在日志给出的 `.pf-build-…/previous/`，避免将本地数据混入新包。需要继续使用这些数据时，可在新程序首次启动前将对应目录移回。

Windows 可能允许读取刚生成的 EXE，同时禁止重命名其所在目录。遇到 `WinError 5/32/33` 时，脚本先重试。若新目录仍无法重命名，脚本会自动把成品复制到新建的空目录，逐文件比对 SHA-256，最后写入 `SHA256SUMS.txt`。这个过程沿用原签名和收据，需额外预留一份新包的空间。请等终端显示“构建完成”后再分发。

- 构建完成后，若提示部分临时文件未清理，正式成品可直接使用。关闭占用文件的程序后可清理日志指定的残留副本。
- 若旧程序仍在运行导致旧目录无法移动，或复制、校验失败，脚本会保留完整新包并打印 `.pf-build-…/new/` 的实际位置。先关闭占用程序并检查目录权限。可直接核验这份新包，无需重新签名。若原目录恢复失败，日志会单独列出旧包的 `previous/` 位置。

此改动仅涉及构建时的文件系统操作。摘要校验复用标准库的 SHA-256 实现，无逐图计算、工具入口或工作流节点，无需引入 Rust 加速。

2.0.0-rc.1 在 Windows x64 上使用同一中文输出路径和默认构建标记连续打包两次，均核对了 Setup、ZIP 摘要和 ZIP 内文件清单。在隔离目录锁定已有签名包副本的 Setup 后，重现了 `WinError 5` 并成功覆盖。Setup 和 ZIP 通过收据核验，ZIP 及展开目录的 285 个文件与签名清单一致。未签发新版本或执行 macOS、Linux 原生打包。

## 作者签名与交付

个人非商业二开和企业按原标识内部使用，可以直接构建标准版。标准版构建时核对许可、作者、名称和图标，启动成包程序时核对随包许可、产品信息、预加载脚本和界面文件。未使用作者密钥的版本会在「关于 → 版本信息」显示「本地构建（无作者签名）」。

作者在可信 Windows 账户中按[密钥管理](密钥管理.md)保管密钥。正式发行时运行以下命令。第二行示范按交付批次生成独立版本，`ORDER-001` 请换成不含个人信息的内部编号。

```powershell
python -B tools/release/build_desktop.py --author-sign --tag public
python -B tools/release/build_desktop.py --author-sign --recipient ORDER-001 --tag delivery1
```

- 每次签发产生独立的随机发行编号。作者若向不同客户交付同一个文件，无法据此区分接收者。需要逐份核查时，为每次交付单独构建，使用互不重复的内部编号。
- `--recipient` 与私有发行配置标识只记录在作者账户的 `%LOCALAPPDATA%\PixelFlow\Signing\releases\<发行编号>\record.json`。该目录还保存本次清单、收据及其签名。请将这些记录和书面授权一同保管。产品名、署名、发行编号和文件名中的 `--tag` 会公开。
- 交付安装包或 ZIP 时附上同目录的 `artifacts.origin`、`artifacts.origin.sig` 和 `SHA256SUMS.txt`。签名收据覆盖两个成品的完整字节。包内的 `release.origin` 与 `release.origin.sig` 覆盖发行文件。启动带签名的版本时，主进程在连接引擎前核对签名、产品、版本、发行编号和清单内的文件。校验失败时停止启动，保留用户数据。
- 上述机制在本机完成，不采集设备身份，不向作者发送使用记录。作者签名用于项目的离线核验。需要 Windows 系统显示已验证的发布者时，另行使用有效的 Authenticode 证书和 `--windows-certificate`。

## 离线核验

从已确认可信的仓库根目录运行，使用 Python 3.12 与 Node.js。先通过独立渠道核对[公钥指纹](密钥管理.md#核对公钥)。不要运行可疑程序或使用对方提供的校验脚本、公钥。将示例路径替换为实际路径。

```powershell
# 安装器需有收据及同名 .sig。未指定 --receipt 时从安装器同目录读取。
python -B tools/release/verify_release.py 'D:\待核验\Setup.exe' --receipt 'D:\可信交付记录\artifacts.origin'
# ZIP 加上 --receipt 同时校验压缩包和包内文件，省略时只核对包内文件。
python -B tools/release/verify_release.py 'D:\待核验\PixelFlow.zip' --receipt 'D:\可信交付记录\artifacts.origin'
# 展开目录指包含程序 EXE 的目录。安装版指 versions 下对应版本的子目录。
python -B tools/release/verify_release.py 'D:\待核验\PixelFlow'
```

查到发行编号后，在本机核对交付对象和授权范围。若 ZIP 或目录中的发行凭据被移除，指定你保存的 `release.origin` 及其相邻签名作参照。

```powershell
$record = Join-Path $env:LOCALAPPDATA 'PixelFlow\Signing\releases\<发行编号>'
Get-Content -LiteralPath (Join-Path $record 'record.json')
python -B tools/release/verify_release.py 'D:\待核验\PixelFlow' --reference (Join-Path $record 'release.origin')
```

返回码 0 表示被检查内容一致，1 表示发现文件差异，2 表示无法验证。展开目录检查跳过用户的 `workspace`、`models` 和 `runtime`。编号和签名只能核对具体发行文件。第三方可以改源码重新构建，界面显示的编号也可以被仿造。拿不到副本时无法远程识别使用者。存在差异、没有签名或与某次发行文件相似，都不能单独证明违规。

## 多企业发行

**以下流程仅供取得作者书面品牌定制授权的发行项目使用。** 企业保留名称、图标、作者署名和版权等信息时，内部使用全部功能直接选标准版。企业改标、对外分发和商业集成的授权范围见[许可协议](../../LICENSE)。示例配置与构建参数本身不授予这些权利。

每家企业在一份本地 JSON 中占一个条目，打包时由作者用 `--edition` 选择并签名。仓库根目录的 [editions.example.json](../../editions.example.json) 只存放虚构示例。**真实企业信息请写入 Git 忽略的 `editions.local.json`，不要修改公开示例。**

首次从源码启动桌面端、构建或直接打包时，脚本会在仓库根目录把示例复制为 `editions.local.json`。已有文件即使为空或格式有误也会保留。换电脑后，新生成的文件只含示例，已有企业配置需通过私有渠道迁移。安装版和免安装版启动时均不生成该文件。

如果想在第一次构建前就填写企业信息，可在仓库根目录提前运行同一初始化脚本。

```powershell
node desktop/scripts/init-editions.mjs
```

用编辑器打开 `editions.local.json`。顶层键是发行标识，例如示例中的 `studio` 和 `print`。标识区分大小写，首位为英文字母或数字，其余可含英文字母、数字、下划线和短横线，最长 40 位。`standard` 留给公开版。

| 每个条目的字段 | 用途与限制 |
| --- | --- |
| `APP_NAME` | 必填。程序文件名、安装登记名和工作区名的依据。用英文字母开头，限 1–39 位英文字母或数字，避开 Windows 保留名 |
| `APP_COPYRIGHT` | 必填。向使用者展示的版权署名 |
| `APP_COPYRIGHT_URL` | 必填。不含用户名、密码或空白的 HTTPS 网址 |
| `APP_TITLE` | 可选。窗口标题。省略时使用 `APP_NAME` 加上公开配置的 `APP_DESCRIPTION` |

只支持上述字段。需要并行安装的产品请使用不同的 `APP_NAME`。同名产品即使使用不同的发行标识，安装器仍会复用同一安装位置。已有产品升级时保持名称不变。

示例配置可以分别构建两套程序。打包脚本依次重建共用的 `desktop/dist/`，请串行执行。产物目录按产品名、版本、平台、架构和可选标记命名。

```powershell
python -B tools/release/build_desktop.py --edition studio --author-sign --recipient ORDER-002 --tag local1
python -B tools/release/build_desktop.py --edition print --author-sign --recipient ORDER-003 --tag local1
```

也可以把配置存放在仓库外，或让多个本地检出目录共用一份文件。将 `PF_EDITIONS_FILE` 设为已有配置文件的绝对路径。指定后会跳过自动创建，构建企业版时只读取该文件。以下示例仅影响当前 PowerShell 会话。

```powershell
$previousFile = $env:PF_EDITIONS_FILE
try {
    $env:PF_EDITIONS_FILE = (Resolve-Path -LiteralPath 'D:\本机配置\editions.local.json' -ErrorAction Stop).Path
    python -B tools/release/build_desktop.py --edition studio --author-sign --tag local2
} finally {
    $env:PF_EDITIONS_FILE = $previousFile
}
```

仓库根的 `editions.local.json` 已被 Git 忽略。若另选位置，建议放在仓库外。[品牌读取逻辑](../../desktop/scripts/branding.mjs)只将当前条目的名称、标题、署名、链接和共用版本交给桌面构建。所选信息会出现在应用或文件属性中，不能存放密钥。交付前核对目标包的 `resources/app/dist/product.json` 和 **关于** 页面。按[交付说明](#作者签名与交付)附上当前包的签名收据和摘要，避免随包附上本地配置、开发目录或其他客户的产物。

## 运行目录

Windows 桌面端按[启动位置](../../desktop/main/storage.mts)确定资源根目录。模型和运行环境不随安装包分发，测试源码与项目内构建时可以复用。详细内容见[文件位置](../../docs/settings.md#文件位置)。

| 启动位置 | 资源根目录 |
| --- | --- |
| 源码启动，或保留默认层级的 `dist/desktop/<构建名>/<APP_NAME>/<APP_NAME>.exe` | 项目根目录。项目内构建要求仍存在 `desktop/package.json` 和 `tools/release/build_desktop.py` |
| 自定义 `--dest` 输出到项目外、复制出的程序目录或独立解压的 ZIP | 主程序 EXE 所在目录。ZIP 直接包含程序文件，建议解压到独立的可写文件夹 |
| 安装版的 `versions/<清单摘要前16位>/<APP_NAME>.exe` | 包含 `Launch.exe` 和 `.pixelflow-desktop-v1` 的安装根目录。首次安装默认使用 `%LOCALAPPDATA%\Programs\<APP_NAME> Desktop`。手动输入完整路径须保留末级目录名 `<APP_NAME> Desktop`，浏览时选择父目录 |

根目录下的 `runtime/` 保存 Python、uv、各模型的虚拟环境、DLSS 运行时及缓存，`models/` 保存抠图和 ImageSR 权重。处在同一资源根的多套产品共用模型和环境，按产品名分开保存设置。

每套产品的工作区为 `workspace/<APP_NAME>/`。其中 `profile/` 保存 Electron 数据，`runtime/desktop.json` 保存设备、模型、镜像和路径选择。引擎还会在工作区内同步 `runtime/runtime_settings.json`、`runtime/upscale_settings.json` 和 `models/matting/matting_settings.json`，保留项目根目录下旧版的配置文件。

[安装器](WindowsHost.cs)按产品名查找当前用户登记的安装位置。首次安装默认勾选首页的桌面快捷方式和「自定义安装」中的开始菜单快捷方式，均指向根目录的 `Launch.exe`。同名升级沿用安装位置和[快捷方式偏好](WindowsIntegration.cs)。从未记录偏好的旧版升级时，默认只勾选开始菜单快捷方式。升级或重新运行同一安装包时，可直接调整这两项。

Setup 和 `Launch.exe` 的维护窗口均内置中文与 English。每次打开时根据 Windows 显示语言选择，英语以外默认中文。右上角可即时切换，本次选择不修改[桌面语言设置](../../docs/i18n.md)。原始许可正文与系统诊断保留原文。

升级先校验新版本，再更新 `active.txt`。回退切换到上一个可用版本。卸载保留工作区、环境和模型。免安装包没有安装登记，换目录启动会改用新目录中的资源。

要做独立验收，直接启动产品 EXE 并传入 `--user-data-dir=<绝对路径>`。此时 Electron 使用指定目录，工作区位于该目录的 `workspace/`，其下的 `runtime/` 和 `models/` 供本次验收独立使用。常规 Windows 启动使用上表路径，需保证资源根和工作区可写。

## 验收

先做[源码与桌面回归](../../contracts/README.md#复测)。涉及调度、缓存、分页或恢复时，加跑[大批量复测](../../contracts/README.md#大批量复测)。下列检查直接运行打包产物，测试输入与用户工作区隔离。将 `$release` 换成本次实际构建目录。升级检查另需一份构建清单不同、产品名相同的旧包。

```powershell
$release = (Resolve-Path 'dist/desktop/PixelFlow-2.0.0-rc.1-win-x64').Path
$app = Join-Path $release 'PixelFlow/PixelFlow.exe'
$engine = Join-Path $release 'PixelFlow/resources/engine/pixelflow-engine.exe'
python -B tools/acceptance/frozen.py $engine
python -B tools/acceptance/batch_recovery.py $engine
python -B tools/acceptance/workflow_recovery.py $engine
python -B tools/acceptance/maintenance_recovery.py $engine
python -B tools/acceptance/performance.py $engine
Push-Location -LiteralPath desktop
try {
    node test/packaged.cjs $app standard
} finally {
    Pop-Location
}
```

| 专项 | 运行方法及范围 |
| --- | --- |
| Windows 同名构建 | `python -B tools/acceptance/release_overwrite.py` 在临时目录用 Windows 文件句柄验证首次生成、同名覆盖和旧程序被占用时的新旧包保护。无需私钥 |
| 签名版拒绝启动 | `python -B tools/acceptance/release_integrity.py $app` 仅对当前项目打包且已通过作者验签的 Windows 程序操作。用临时副本检查删除签名、删除协议和更改产品信息后的启动行为 |
| 安装窗口 | `powershell.exe -NoProfile -STA -File tools/acceptance/installer_window.ps1 -Setup <Setup.exe>`，将 `<Setup.exe>` 换成本次构建的安装程序路径。可加 `-Output <目录>` 保存截图。只检查 WPF 离屏渲染和按钮交互，不执行安装登记 |
| 安装与取消 | `python -B tools/acceptance/installer_flow.py <Setup.exe>`，与上一项一样只传入本机可信构建。离屏点按按钮，验证真实解压过程中取消、再次安装和启用版本，隔离目录位于项目的 `build/` 下 |
| 安装升级 | `python -B tools/acceptance/installer.py <上一个构建的目录> $release`。在临时位置检查校验、解包中断、重复安装、升级、回退、卸载、保留文件与冲突解除后重装 |
| Windows 集成 | `python -B tools/acceptance/windows_integration.py` 用临时快捷方式和独立的易失注册表项核对归属。隔离安装演练不写入日常桌面、开始菜单或系统卸载项 |
| 无安装目录写权限 | `python -B tools/acceptance/readonly_install.py $app` 只调整临时副本的访问权限，使用独立的可写用户目录，启动前后逐文件校验 |
| 写出和长路径 | `python -B tools/acceptance/output_paths.py $engine --check-permissions`。本机已有可用回环共享时可附加 `--local-unc`。此项不创建共享 |
| 选择器与剪贴板 | `python -B tools/acceptance/windows_input.py` 使用临时窗口站的剪贴板和打开对话框 |
| 可选加速 | `python -B tools/acceptance/kernels.py` 按[固定摘要](../../tests/fixtures/pixel_kernels.json)检查裁剪框与 RGBA，可加 `--rust <动态库路径>` 对照耗时。带 Rust 库的构建另跑 `python -B tools/acceptance/native_pixels.py $engine`，比较启用和移除库后的图像 |
| BEN2 | 依次运行 `device.py`、`checkpoints.py`、`workflow_ben2.py`，均位于 `tools/acceptance/`，接受 `$engine`。依赖本地独立环境、匹配的 Python 3.12、权重和支持 CUDA 的显卡 |
| 实拍 RAW 与透明边缘 | 将[两份 NEF 样本](https://github.com/letmaik/rawpy/tree/main/test)放在同一目录，执行 `python -B tools/acceptance/camera_raw.py $engine --samples <样本目录>`，具体文件名和摘要见[脚本](../acceptance/camera_raw.py)。运行 `python -B tools/acceptance/color.py $engine --photo <毛发细节样本.jpg>` 核对透明边缘和底色 |
| 大图和缓存 | [performance.py](../acceptance/performance.py)混合 8 张 4K、4 张 2K 和 1 张合成 DNG，检查首次和重复预览、完整批次、取消续跑、像素摘要与重启恢复。可用 `python -B tools/acceptance/preview_cache.py $engine --cases jpg` 单测重复预览 |
| 原生放大 | `python -B tools/acceptance/dlss.py $engine` 检测 GPU、离线包和运行证据。必须有与脚本记录摘要相符的原始离线包。独立运行 [preview_cache.py](../acceptance/preview_cache.py) 可测近次预览复用 |
| ImageSR | [imagesr.py](../acceptance/imagesr.py) 接受样图、`--engine $engine` 和可选的 `--root <已校验环境和模型的根目录>`。用 `--device auto --factor 2 --preview --expect cuda` 检查预览、批处理、透明通道和回读。大图回归用 `--size 3000 3000 --factor 2` 核对 6000 × 6000 方图。纯 CPU 环境改为 `--expect cpu`。在显存受限的测试进程中使用 `--expect offload` 断言仍由 GPU 计算且使用系统内存分层加载。CPU 推理耗时较长，可省略 `--preview` 只跑一次批处理。 |

有相应本机资源时，下列命令会从标准版真实窗口操作模型或放大设置，随后导入、预览、处理并重开验收。测试用例仅为自己的用户目录初始化离线依赖和运行时，路径授权限定为本轮目标。BEN3 和 BEN2 依赖 `runtime/envs/<模型名>/.venv/Lib/site-packages` 和 `models/matting/<模型名>/` 下的 `ben3.safetensors` 或 `model.safetensors`，模型名用小写。这两个目录的共同根目录默认为项目根目录，可用 `PF_BEN_ROOT` 指定。DLSS 离线包默认为 `dist/dlss5_bundle/source.zip`，可传 `--source` 指定同一版本的其他路径。

```powershell
Push-Location -LiteralPath desktop
try {
    node test/packaged.cjs $app standard --ben3
    node test/packaged.cjs $app standard --ben2
} finally {
    Pop-Location
}
python -B tools/acceptance/dlss.py $app --desktop
```

### 发布前核对

手动复核安装体验时，建议用独立的 Windows 测试账户运行安装包。先看「光圈」主图和许可全文，再试默认位置、含中文的完整路径、浏览父目录和无效路径。检查快捷方式的四种组合、解包时取消后重试、完成页启动、升级后偏好和版本回退。

1. 按[版本更新配置](../../README.md#版本更新配置)核对版本和[更新记录](../../resources/CHANGELOG.md)。检查主程序、安装器、引擎的图标和文件属性，以及工作台、工作流底栏和「关于」中的品牌、署名、链接、许可全文及发行标识。
2. 校验安装包与 ZIP 摘要，逐项核对展开目录和 ZIP 内的文件。作者签名版另按[离线核验](#离线核验)验证安装包、ZIP 和展开目录。使用独立用户目录检查启动、模板另存、实际输出、退出、重开和成片回读。验证安装中断、升级、回退和卸载后工作区及模型保留。
3. 记录本次构建标识、引擎来源、系统和设备、样本、运行命令、报告位置、失败与未测项。区分模拟下载、开发占位和真实推理。DLSS 原生路径须有 `native(feature-18)` 日志证据，抠图及 ImageSR 核对实际设备、权重、成片尺寸、Alpha 和回读。首开、重开与单独引擎耗时分开记录。
4. 交付前检查许可与分发范围，排除私钥、备份、密码、私有发行配置、客户资料及交付记录。保留[许可协议](../../LICENSE)及其要求的署名和来源信息，随包提供摘要。作者签名版另附同次构建的收据和签名。

## 验收范围与限制

### 2.0.0-rc.5 标准版

2026-12-25 在 Windows 11 x64 构建 `PixelFlow-2.0.0-rc.5-win-x64`。Python 3.12.16、PyInstaller 6.19.0、Electron 45.7.0，使用 `build_desktop.py --rustc` 从当前源码重建引擎与 Rust 1.100.1 像素库。无作者签名或 Windows 代码签名，未对外发布。摘要位于构建目录的 `SHA256SUMS.txt`。

- **源码与诊断**　契约检查、类型检查、154 项桌面单测和开启本地像素库的 834 项 Python 单测通过。[诊断与日志](../../docs/settings.md#诊断与日志)覆盖真实失败请求关联、前端错误、模拟崩溃、真实引擎中止、开关重启、ZIP 内容与备份清理。原生模型故障使用受控进程与模拟错误输出。
- **发行文件**　安装器与 ZIP 的 SHA-256、ZIP 的 CRC 以及全部 311 个文件与展开目录逐份比对通过。安装窗口中英双语和 WPF 解压中途取消、重试、启用版本均在独立目录离屏验证。未在日常账户安装，未测此版本的跨版本升级和回退。
- **工作台与引擎**　`packaged.cjs` 验证版本、许可、诊断包、常用分组、真实 PNG 写出、重开回读、工作流模板。成功复测首开 1.73 秒，重开 1.70 秒。首次运行曾用 31.86 秒，环境负载不同，未确认耗时差异原因。`frozen.py` 独立引擎首次握手 12.86 秒，六项功能、八份输出、并行工作流和重启通过。`native_pixels.py` 三张样本的 Rust 与 NumPy 预览和成片 RGBA 一致。
- **中断恢复**　`batch_recovery.py` 核对关闭加速和标准加速下的冲突保护、保留首张和续跑回读。强制终止并行编码时，本次在目标目录留有三份 `.pixelflow-*` 暂存文件。重启后原件、冲突文件和中断时已有的暂存文件均未改写。工作流覆盖中断恢复通过。维护任务取消、崩溃、空文件和成功恢复用替代下载接口验证。
- **本地推理**　RTX 4060 Laptop 8 GB，`packaged.cjs` 分别加 `--ben3` 和 `--ben2`，在隔离用户目录使用现有离线权重。两种模型均通过 CUDA 抠图、500 × 400 成片和重启回读，Alpha 范围均为 0–255。`imagesr.py --device auto --factor 2 --preview --expect cuda` 真实 ImageSR W4A8 推理通过，256 × 192 放大至 512 × 384，核对设备、预览、Alpha、批处理和成片回读。未复测 RMBG 2.0 实际权重、原生 DLSS、其他系统或低配设备。

### 2.0.0-rc.1 历史记录

下表说明 Windows x64 2.0.0-rc.1 的本机验证范围。每次重新构建都应单独记录验收结果。

| 范围 | 验证结果与限制 |
| --- | --- |
| 成包与签名 | 标准版已核对作者签名、安装包、ZIP、展开目录、窗口启动及 PNG 写出回读。临时副本修改或移除签名、许可、清单、产品信息或图标时拒绝启动。另测无作者签名的标准版。受测包未用 Windows Authenticode 证书，未对外发布 |
| 安装与系统 | Windows 11 x64 隔离目录已测安装中断、升级、回退、卸载和重装。系统集成使用临时快捷方式和易失注册表项，未在日常桌面安装。共享路径只测本机 SMB 回环，触控板用连续滚轮事件模拟。独立 NAS、实体触控板及其他机器需另测 |
| 图像与模型 | 专项测试覆盖合成 DNG、两份实拍 NEF、BEN3、BEN2、ImageSR 和原生 DLSS。签名验收未重跑真实模型，交付前按目标设备复测。RMBG 2.0 仅覆盖配置、能力联动和未就绪处理，真实推理待验。离线维护中断测试使用替代下载接口 |
| 平台与性能 | 新程序路径首次启动耗时有波动，原因未确认。小尺寸合成图的万张窗口测试不能代表实拍大图、推理耗时或低配机器的表现。macOS、Linux 安装包和 Apple MPS 推理均未验收 |
