# PixelFlow Rust 原生加速

[项目首页](../README.md) · [架构与评估](../TECHNICAL.md#rust-加速评估) · [加速候选](../docs/功能开发清单.md#rust-加速候选) · [Windows 构建](../tools/release/README.md)

## 透明像素缩放

[图像处理器](../core/image_processor.py)调用[像素库](pixels.rs)的 `premultiply` 将 RGB 乘以透明度，Pillow 分别缩放颜色和 Alpha，再由 `unpremultiply` 还原 RGBA。同尺寸直接复制，完全不透明时走普通缩放，两者都跳过预乘和反预乘。

[Python 调用层](../core/rust_pixels.py)使用 `ctypes` 加载库。源码运行默认使用 NumPy 和 Pillow。Windows x64 冻结版首次需要原生像素计算时，检查引擎内的 `_internal/pixelflow_native/pixels.dll`，进程内缓存选择结果。

- 加载时遍历 256 个通道值和 256 个 Alpha 值的组合，核对预乘、反预乘、全透明像素和饱和截断，另查封闭孔、斜向开口、弱边和放大图透明度。缺库、路径检查不通过、缺少入口或自检失败时使用 NumPy 和 Pillow。
- 已加载的原生函数返回失败时，蒙版和缩放操作报错。DLSS 的透明度还原可以利用独立的原始 Alpha 完整重算，改用 Pillow。更换库后需重启引擎。

## 公共图像计算

- [内部保护与裁边](matting_pixels.rs)复用八连通扫描。内部保护从外部背景开始标记，按原半径向内收缩，保留模型软边。贴边弱像素需要判断连通性时才扫描，普通图继续用行列投影。
- [高清放大](upscale_pixels.rs)在 DLSS 输出帧尺寸相符时原地还原 Alpha，仅在开启保护时清空全透明像素的隐藏颜色。需要调整尺寸时先按原顺序重采样。ImageSR 直接在现有 Pillow 路径减少 RGB 和 Alpha 复制，保留原始透明度和 Lanczos 算法。
- [BEN3 推理验证程序](inference/README.md)单独构建和测量，不属于像素库。

## 源码模式启用

Windows x64，在项目根目录执行以下 PowerShell 命令。用开发环境的 Python，`--rustc` 可换成本机编译器绝对路径。构建脚本先在临时目录编译和自检，再替换项目的 `build/native/pixels.dll`。替换前关闭正在使用该库的引擎。

```powershell
python -B tools/release/build_pixels.py --rustc rustc.exe
$env:PF_DEV_PIXELS = '1'
python -B -c "from core.rust_pixels import bundled_pixels; assert bundled_pixels() is not None"
npm.cmd --prefix desktop start
```

该开关只对当前终端新启动的源码进程生效。改为 `0` 并重启即可恢复基准实现。开发模式不接受任意 DLL 路径，冻结版始终忽略此开关。

以下命令分别对照内部保护和裁边、高清放大像素处理，结果写入 `build/acceptance/matting-pixels.json` 和 `upscale-pixels.json`。放大测试使用合成帧，不包含模型推理。

```powershell
python -B tools/acceptance/matting_pixels.py --rust build/native/pixels.dll
python -B tools/acceptance/upscale_pixels.py --rust
```

### 2.0.0-rc.4 定版后实测

Windows x64，使用固定合成图，各路径分进程测量。表中列出代表用例的中位耗时和进程峰值工作集。8 组蒙版和裁边、2 组 DLSS 帧和 4 组 ImageSR 读写的像素摘要及适用的裁框一致。

| 处理环节 | 原耗时 → 优化后（毫秒） | 峰值工作集（MiB） |
| --- | ---: | ---: |
| 4K 抠图内部保护，含合成 | 242.95 → 49.75 | 165.9 → 165.4 |
| 贴边弱像素裁切 | 63.49 → 15.51 | 123.2 → 105.5 |
| DLSS 输出帧还原 Alpha 并保护全透明区 | 50.55 → 7.99 | 211.7 → 93.4 |
| ImageSR RGBA 2× 输入输出，成品 4K | 85.41 → 76.13 | 116.3 → 84.9 |

无像素库时，DLSS 同一合成帧的 Pillow 路径为 16.50 毫秒、116.6 MiB。ImageSR 的改动只涉及传递图片，装不装像素库都能生效。另用 256 × 192 输入在 CUDA 上对照 ImageSR 2× 结果，输出一致。DLSS 未进行真实显卡推理。

## 接入新的计算内核

1. **保留基准。** 先用现有实现固定样本、目标结果和性能数据。明确输入布局、数据类型、颜色空间、透明度、舍入和溢出规则。检测类计算也要固定阈值边界、分组和顺序。
2. **限制调用范围。** 由 Python 管理输入输出缓冲区、生命周期和任务取消。Rust 通过明确的 C 接口处理一张图或一批数据，避免逐像素跨语言调用。两端约定长度、连续性、内存是否可重叠及错误返回方式。检查维度、容量和长度乘法溢出，禁止写出越界的结果。
3. **复用与回退。** 在公共处理器中选择后端，让单功能、工作流、预览和成片共用。保留无库实现并验证缺库、缺少入口和自检失败的行为。运行失败应明确报错，不能提交只写入了一部分的结果。
4. **按结果取舍。** 对照同一素材的耗时、峰值内存和最终输出。整数像素变换应逐值一致。若新算法确需数值容差，先在功能验收中约定误差范围并检查阈值附近的结果。透明缩放继续要求 RGBA 字节完全一致。
5. **同步构建与验证。** 更新[构建脚本](../tools/release/build_desktop.py)、调用层、样本与成包对照。按[项目许可](../LICENSE)核对新增依赖的许可与分发条件，检查引擎内 `licenses/rust/` 中的编译器版本和许可文件。

## 构建和对照

现有像素库仅使用 Rust 标准库。构建 Windows x64 版时准备目标平台的标准库和链接器，运行应用无需安装 Rust。构建程序先在临时目录加载并校验 DLL，再复制到独立引擎。`--rustc` 与复用引擎的 `--engine` 互斥。

在项目根目录使用[开发环境](../README.md#开发环境)运行。已有带库的引擎时可跳过首行，将 `$engine` 指向实际目录。若构建输出目录已存在，用新的 `--tag` 并同步调整路径。

```powershell
python -B tools/release/build_desktop.py --rustc rustc.exe
$engine = 'dist/desktop/PixelFlow-2.0.0-rc.1-win-x64/PixelFlow/resources/engine'
python -B tools/acceptance/kernels.py --rust "$engine/_internal/pixelflow_native/pixels.dll"
python -B tools/acceptance/native_pixels.py "$engine/pixelflow-engine.exe"
```

**算法对照**　[kernels.py](../tools/acceptance/kernels.py) 指定 `--rust` 后，NumPy 与 Rust 两条路径分别在独立进程中运行五轮，核对[基准样本](../tests/fixtures/pixel_kernels.json)的裁剪框与 RGBA 摘要。结果写入 `build/acceptance/kernels-rust.json`。分别查看裁边和缩放的中位耗时（毫秒）及进程峰值内存（MiB）。评估透明缩放时看 `subjects`、`hair`、`edge` 的 `resize`，用 `opaque` 检查不透明图的开销。附加 `--camera` 前需准备脚本指定的 NEF 样本。

**成包对照**　[native_pixels.py](../tools/acceptance/native_pixels.py) 用三张 4K 合成图对照带库的原引擎和去掉库的临时副本。检查 1250 × 950 的预览与成片、Alpha 范围、RGBA 摘要及启用日志。脚本打印的批处理时间是单次观测，评估稳定收益还需在相同条件下重复运行，另测实际业务批次。
