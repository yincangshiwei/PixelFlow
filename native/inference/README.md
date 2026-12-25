# BEN3 独立推理验证

[像素库](../README.md) · [功能清单](../../docs/功能开发清单.md#公共算法与模型能力) · [项目许可](../../LICENSE)

3B 验证从启动进程到获得第一张蒙版能节省多少时间。Rust 程序直接加载本地 ONNX Runtime 动态库，读 PNG、缩放、归一化、运行网络，按三张候选的评分选图并还原到原图尺寸。一次加载可接收多次单图请求。Python 用于离线导出和对照，独立进程内无需 Python 解释器。

桌面工作台继续使用现有模型进程。试验未覆盖智能抠图增强、批处理、原图方向和色彩管理，未接入预设或工作流。导出的模型、运行库和验证程序只放在本机开发目录。分发前需另行核对模型、运行库及依赖的许可。

本页记录 3B 初测。工作台后续加入了按需生成蒙版的优化。要评估反复处理单张图片的速度，请看[连续推理对照](../../docs/design/steady-inference.md)，其中包含同一份单精度模型在不同 CPU 线程设置和 OpenVINO 上的逐像素误差。

## 实测

2026-12-25，2.0.0-rc.4 定版后的工作区，Windows x64，RTX 4060 Laptop 8 GB，ONNX Runtime 1.24.4。对照组调用当前 [BEN3 工作进程](../../core/matting/workers/ben3_worker.py)的加载与单图蒙版函数。各配置分别启动三个新进程，每轮依次处理「两件商品」1280 × 853 和「真实镂空」769 × 1153 两张合成图。

| 设备与实现 | 就绪（秒） | 首图请求（秒） | 启动至首张蒙版（秒） | 第二张请求（秒） | 峰值工作集（MiB） | 第二张后专用显存（MiB） |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| CPU 原版 FP32 | 2.781 | 3.851 | 6.669 | 3.930 | 2863 | — |
| CPU Rust FP32 | 0.593 | 4.496 | 5.228 | 4.392 | 2708 | — |
| CUDA 原版 FP16 | 3.105 | 0.584 | 3.693 | 0.196 | 1575 | 1959 |
| CUDA Rust FP16 | 0.484 | 0.566 | 1.052 | 0.309 | 1223 | 1033 |
| CUDA Rust FP16，允许 TF32 | 0.468 | 0.488 | 0.956 | 0.191 | 1219 | 1535 |
| CUDA Rust FP32 | 0.645 | 0.839 | 1.484 | 0.562 | 943 | 2881 |

各列取三轮中位数。就绪从创建进程计至模型会话应答，未清空系统文件缓存，不含下载、安装、导出或桌面界面。单图请求包含解码、模型推理和蒙版写盘。启动至首张蒙版先按轮求和，再取中位数，排除采样间隔。工作集为该进程处理完两图时记录的历史峰值。显存由 Windows PDH 按进程采样，是应答后常驻值，不能代替峰值。CUDA 原版和 Rust FP16 在就绪时分别占 339 和 387 MiB。

**取舍**　CPU、CUDA 同精度就绪分别缩短 78.7% 和 84.4%，超过 50% 的试验目标。首次启动会波动，本轮 CPU 独立进程第一次就绪为 1.718 秒，另一轮 CUDA FP16 也曾达到 1.644 秒。CPU 推理和默认 CUDA 第二张仍慢于原版。关闭 TF32 时，本机 cuDNN 前端报告 `No execution plans support the graph`，全部请求仍成功返回并通过样本对照。允许 TF32 的对照未见该日志，第二张接近原版，但两图后多用约 502 MiB 显存。该选项默认关闭。

### 逐图核对

每种配置另外启动进程，保存输入张量、三张候选、三个评分和最终单通道 PNG。两图预处理均与基准逐值一致，各配置自动首选均为候选 0。两图共 1,978,497 个成品像素。下表是相对同一设备原版的最大绝对误差和变化像素数，CUDA 原版使用 FP16。

| Rust 实现 | 候选概率最大误差 | 评分最大误差 | 最终 Alpha 最大差值（0–255） | 两张图变化像素数 |
| --- | ---: | ---: | ---: | ---: |
| CPU FP32 | 0.0000284 | 0.00000489 | 1 | 0、5 |
| CUDA FP16 | 0.013184 | 0.001954 | 2 | 547、2346 |
| CUDA FP16，允许 TF32 | 0.013184 | 0.001954 | 2 | 559、2342 |
| CUDA FP32 | 0.025898 | 0.000916 | 3 | 1265、3383 |

两张图不足以判断发丝、半透明材质、不同主体及评分接近时的选图稳定性。固定样本的预处理和首选不一致时脚本报错，CPU 另检查评分误差和每张候选的误差。CUDA 记录实际差值，暂未设通用画质阈值。

## 复现

先在 PixelFlow 中备好 BEN3 环境和 `models/matting/ben3/ben3.safetensors`。在项目根目录使用开发环境的 PowerShell，准备好项目 Python、uv、Rust 和 Windows x64 MSVC 链接环境。下列命令把导出依赖与 GPU 库分开安装到开发目录，避免覆盖项目环境。验收用 Rust 1.100.1，目标 x86_64-pc-windows-msvc。

```powershell
$d = 'build/acceptance/ben3-ort'
$py = 'runtime/envs/ben3/.venv/Scripts/python.exe'
uv pip install --python $py --target "$d/deps" --no-deps onnx==1.20.1 onnxruntime==1.24.4 onnxscript==0.6.2 onnx-ir==0.2.1 protobuf==6.33.5 ml-dtypes==0.5.4 flatbuffers==25.12.19
uv pip install --python $py --target "$d/gpu" --no-deps onnxruntime-gpu==1.24.4
& $py -B -X utf8 tools/acceptance/ben3_export.py
& $py -B -X utf8 tools/acceptance/ben3_fp16.py
cargo build --manifest-path native/inference/Cargo.toml --release --locked --target-dir "$d/target" --target x86_64-pc-windows-msvc
Copy-Item -LiteralPath "$d/target/x86_64-pc-windows-msvc/release/pixelflow-inference.exe" -Destination "$d/pixelflow-inference.exe"
python -B -X utf8 tools/acceptance/ben3_baseline.py
python -B -X utf8 tools/acceptance/ben3_native.py
python -B -X utf8 tools/acceptance/ben3_native.py --device cuda --graph "$d/ben3-fp16-mha-gap.onnx"
python -B -X utf8 tools/acceptance/ben3_native.py --device cuda --graph "$d/ben3-fp16-mha-gap.onnx" --allow-tf32
```

仅有 CPU 时跳过 GPU 安装、半精度导出和最后两行。运行 `ben3_baseline.py` 和 `ben3_native.py` 时均加 `--device cpu`。先完成基准再测独立进程。各次运行覆盖对应报告，换模型或样本后要从导出开始重新生成。

- [单精度导出](../../tools/acceptance/ben3_export.py)使用 Dynamo 和 opset 18，导出约 433 MB 的单张网络，同时生成基准样本并检查 CPU 候选结果。旧导出器生成的图在候选对照中偏差过大。
- [CUDA 半精度导出](../../tools/acceptance/ben3_fp16.py)复用本机 BEN3 的自动混合精度。直接导出的注意力和分类头曾产生非有限值。脚本核对结构后替换 11 处注意力和 1 处全局平均池化，检查通过才保留约 217 MB 的模型。它依赖 ONNX Runtime 的 `com.microsoft.MultiHeadAttention`，不能假定其他推理库也能直接运行。
- [基准脚本](../../tools/acceptance/ben3_baseline.py)写入 `baseline.json`。[独立对照](../../tools/acceptance/ben3_native.py)写入 `native-results.json`、`ben3-fp16-mha-gap-results.json` 和 `ben3-fp16-mha-gap-tf32-results.json`。原始轮次、各项中位数和逐图误差分别见 `runs`、`summary`、`checks`。系统计数器不可用时显存记录为空。

## 独立调用

用上述目录的 CPU 库和模型启动，收到 `ready` 后逐行发送 UTF-8 JSON。GPU 调用将 `deps` 改为 `gpu`，使用半精度模型和 `cuda`。GPU 验证脚本只在子进程搜索路径中加入该运行库目录及 BEN3 环境的 `Lib/site-packages/torch/lib`，复用本机 CUDA 和 cuDNN DLL。CUDA 提供程序初始化失败时启动报错。

```powershell
& "$d/pixelflow-inference.exe" (Resolve-Path "$d/deps/onnxruntime/capi/onnxruntime.dll").Path (Resolve-Path "$d/ben3.onnx").Path cpu
```

```jsonl
{"cmd":"ping"}
{"cmd":"infer","input":"build/acceptance/ben3-ort/sample1.png","output":"build/acceptance/ben3-ort/example-mask.png"}
{"cmd":"shutdown"}
```

输入限 3200 万像素以内、不带透明度的 RGB8 静态 PNG。网络输入为 1 × 3 × 1024 × 1024，输出恢复为原尺寸的 8 位灰度蒙版。输出文件需为新路径。可在请求中加 `"hypothesis":1` 指定候选 0、1 或 2。加 `"dump":true` 另存小端单精度输入、三张候选和评分。开发对照时也可用 `tensor` 指定已归一化的输入文件。
