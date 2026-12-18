# 透明像素缩放

[项目首页](../README.md) · [技术文档](../TECHNICAL.md) · [透明图处理](../docs/features/transparent.md) · [Windows 构建](../tools/release/README.md)

[像素库](pixels.rs)只做 RGBA 预乘和缩放后的反预乘。颜色和 Alpha 使用原有的 Pillow 采样器，裁剪框、主体放置、JPG 铺底和透明副本沿用 Python 逻辑。Alpha 全为 255 时走不透明图的快速路径。

Windows x64 冻结版在首次需要透明缩放时查找自己的 `_internal/pixelflow_native/pixels.dll`。加载前检查固定目录，加载后遍历 256 个通道值和 256 个 Alpha 值的全部组合，比较预乘、反预乘、全透明像素和饱和截断。库缺失、接口不匹配或校验失败时使用 NumPy。源码开发环境默认使用 NumPy。

## 构建和对照

依赖见 [Windows 构建说明](../tools/release/README.md)。编译只用 Rust 标准库，编译器需配备目标平台的标准库和链接器。构建程序先在临时目录加载并校验 DLL，再复制到独立引擎。运行应用无需安装 Rust。

```powershell
python -B tools/release/build_desktop.py --rustc rustc.exe
$engine = 'dist/desktop/PixelFlow-2.0.0-rc.1-win-x64/PixelFlow/resources/engine'
python -B tools/acceptance/kernels.py --rust "$engine/_internal/pixelflow_native/pixels.dll"
python -B tools/acceptance/native_pixels.py "$engine/pixelflow-engine.exe"
```

[算法对照](../tools/acceptance/kernels.py)在独立进程运行 NumPy 和可选 Rust 库，逐组核对[基准样本](../tests/fixtures/pixel_kernels.json)中的裁剪框与 RGBA 摘要。使用 Rust 库时记录五轮中位数和进程峰值。准备好实拍 NEF 后可附加 `--camera`。[成包验证](../tools/acceptance/native_pixels.py)比较带库的独立引擎和去掉库的临时副本，核对实际预览、成片和启用记录。
