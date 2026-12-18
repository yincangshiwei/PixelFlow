# PixelFlow Rust 原生加速

[项目首页](../README.md) · [架构与评估](../TECHNICAL.md#rust-加速评估) · [加速候选](../docs/功能开发清单.md#rust-加速候选) · [Windows 构建](../tools/release/README.md)

## 透明像素缩放

当前 Rust 实现仅覆盖[透明图处理](../docs/features/transparent.md)中的两步计算。[图像处理器](../core/image_processor.py)调用[像素库](pixels.rs)的 `premultiply` 将 RGB 乘以透明度，Pillow 分别缩放颜色和 Alpha，再由 `unpremultiply` 还原 RGBA。裁剪框、主体放置、JPG 铺底和透明副本沿用 Python 逻辑。同尺寸直接复制，完全不透明时走普通缩放，两者都跳过 Rust。

[Python 调用层](../core/rust_pixels.py)使用 `ctypes` 加载库。源码运行默认使用 NumPy。Windows x64 冻结版首次需要透明缩放时，检查引擎内的 `_internal/pixelflow_native/pixels.dll`，进程内缓存选择结果。

- 加载时遍历 256 个通道值和 256 个 Alpha 值的组合，核对预乘、反预乘、全透明像素和饱和截断。缺库、路径检查不通过、缺少导出函数或加载自检失败时采用 NumPy。
- 已加载的原生函数返回失败时，调用层抛出异常交由任务处理。排查时先区分加载阶段的回退与执行阶段的失败。更换库后需重启引擎再验证。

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
