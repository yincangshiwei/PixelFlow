# 本地模型连续推理

[功能清单](../功能开发清单.md#公共算法与模型能力) · [透明图处理](../features/transparent.md#连续推理) · [高清放大](../features/upscale.md) · [独立推理试验](../../native/inference/README.md)

## 使用和边界

在原工具中选择模型并加载，试调或运行时复用该进程。无需重下权重、修改预设或迁移工作流。模型在用时，重启引擎后加载新版代码。只在已匹配的版本和结构上省去无用计算。输出尺寸、推理分辨率、精度、选图规则、边缘精炼及放大重叠不变。多图分组策略沿用现有实现。

| 路径 | 已采用的改动 | 保护措施 |
| --- | --- | --- |
| [BEN3](../../core/matting/workers/pixelflow_ben3.py) | 普通单图只取 DINOv3 的第 2、5、8、11 层特征。自动模式保留三项评分，计算得分最高的蒙版。手动模式只计算指定蒙版。 | 仅匹配公开版 0.1.0、Transformers 4.57.6 和对应的 1024 输入结构。自动模式需要智能引导时保留三张候选。多图请求、不匹配版本和编译模型走上游入口。 |
| [BEN2](../../core/matting/workers/ben2_worker.py) | 解码器的 16 处单头注意力只取第一项输出，省去第二项跨头求平均。 | 仅匹配公开版 0.0.1 的对应结构与调用签名。保持原注意力计算及边缘精炼。 |
| [ImageSR](../../core/upscale/imagesr_worker.py) | 用 256 种 FP8 尺度和 256 种压缩字节建立查找表，每次取回两个原始 INT8 值，减少反复创建的 FP32 中间数组。 | 仅处理 comfy-kitchen 0.2.44 的三种已验证 W4A8 布局，沿用原码表和舍入方式。算子不支持时回退，显存不足仍由引擎处理。 |
| [抠图图像传递](../../core/matting/inference.py) | 临时 PNG 使用快速无损压缩，直接读取或写入 Alpha 通道，减少整图拆分。 | 保留源图、全透明区域颜色及最终导出参数。RMBG 2.0 只调整图像传递，模型计算没有变更。 |

## 工作区验收

2026-12-25，2.0.0-rc.4 定版后，Windows x64，i9-14900HX，RTX 4060 Laptop 8 GB。每个设备加载一次本地模型，预热两条路径，再以同一张图交替对照。表中是每条路径的单图请求中位耗时，包含子进程读图、推理、写出 PNG，不含启动、主程序备图、排队及最终导出。分别保留每轮时间，按秒计算比例后再对表中数值取整。

| 正式路径 | 每条路径轮数 | 优化前 → 优化后 | 耗时缩短 |
| --- | ---: | ---: | ---: |
| BEN3 CPU | 4 | 4.470 → 4.117 秒 | 7.9% |
| BEN3 CUDA | 4 | 207 → 173 毫秒 | 16.2% |
| BEN2 CPU | 2 | 6.599 → 6.250 秒 | 5.3% |
| BEN2 CUDA | 6 | 416 → 391 毫秒 | 5.9% |
| BEN2 CUDA 边缘精炼 | 4 | 726 → 690 毫秒 | 4.9% |
| ImageSR CUDA 2× | 3 | 6.713 → 5.646 秒 | 15.9% |

- **BEN3**　计时用 769 × 1153 的镂空样本，两侧的 PNG 压缩设置相同。CPU 核对两张图，CUDA 核对九张图，包含浅色、阴影、多主体、贴边和杂乱背景。自动候选评分、选择及 8 位 Alpha 逐值一致。另在镂空样本上核对手选 0、1、2。保留原卷积布局，试验中切换布局曾出现个别像素相差 1 个灰阶。
- **BEN2**　1024 × 1024 合成图的最终卷积浮点输出与 PNG 回读均逐值一致。CUDA 普通及精炼的峰值分配均约 2396 MiB。CPU 仅两轮，其中一轮只缩短 20 毫秒，收益仍有波动。
- **ImageSR**　256 × 192 输入、2×、创意强度 2。CPU 和 CUDA 分别对全部 65,536 种压缩字节与尺度组合核对解码值。CUDA 每次命中 300 处解码，含预热共 8 次输出 RGB 完全相同，PyTorch 峰值分配均为 3238 MiB。CPU 另用真实模型生成 512 × 384 成片，与改动前保留的基准图逐像素一致。该次运行中，PyTorch 提示混合类型的 RMSNorm 未使用融合实现，Diffusers 提示 VAE 的单精度保留列表为空。CPU 只复核成片，没有用这次运行推算连续提速。
- **范围**　上述数据只代表这台机器、固定样本和当前环境。未据此推算上千张图片的整批速度。RMBG 2.0 缺正式权重，仅在本地环境用小型测试模型和替身检查传递与兼容性。DLSS 使用外部运行时，本轮没有替换其模型。72 项 Python 定向测试、6 项桌面测试、类型检查和构建通过。未做批量、窄屏和发行安装验收。

## 独立后端试验

这些试验使用预先准备好的张量，只计网络计算，不能与上表的完整单图请求直接比较。使用同一张镂空图，CPU 采用 FP32，预热后各测三轮。选图均为候选 0。原版参考蒙版共 886,657 个像素，每种试验路径的差异像素均只相差 1 个灰阶。

| CPU 路径 | 纯推理中位数 | 进程峰值工作集 | 与原版不同的 Alpha 像素数 |
| --- | ---: | ---: | ---: |
| ONNX Runtime 1.24.4，原图 8 线程 | 4.006 秒 | 2750 MiB | 6 |
| ONNX Runtime，融合图 8 线程 | 4.010 秒 | 2607 MiB | 5 |
| ONNX Runtime，融合图自动线程 | 3.242 秒 | 2610 MiB | 6 |
| OpenVINO 2025.4.0，FP32 单流 24 线程 | 2.875 秒 | 1810 MiB | 3 |

相同 8 线程下融合图没有稳定收益。自动线程和 OpenVINO 缩短了耗时，均未通过逐值一致性要求，保留在独立工具内。CUDA Graph 对两张图交替回放，六轮中位数从 170.7 降至 168.7 毫秒，候选及评分相同，首次捕获与首次回放合计约 210 毫秒，收益有限。正式工作台继续使用现有本地推理环境。

## 复现

项目根目录执行，需已安装对应本地模型和依赖。各对照工具在发现正式优化路径的结果不一致时会报错。CPU 的 ImageSR 整图对照耗时较长，`--quick` 只核对各一次的像素。报告写入 `build/acceptance/` 及其 `steady/` 子目录。

```powershell
$ben3 = 'runtime/envs/ben3/.venv/Scripts/python.exe'
$ben2 = 'runtime/envs/ben2/.venv/Scripts/python.exe'
$sr = 'runtime/envs/imagesr/.venv/Scripts/python.exe'
& $ben3 -B -X utf8 tools/acceptance/ben3_steady.py --device cpu
& $ben3 -B -X utf8 tools/acceptance/ben3_steady.py --device cuda
& $ben2 -I -B -X utf8 tools/acceptance/ben2_steady.py --device cpu --rounds 2
& $ben2 -I -B -X utf8 tools/acceptance/ben2_steady.py --device cuda --rounds 6
& $ben2 -I -B -X utf8 tools/acceptance/ben2_steady.py --device cuda --refine
& $sr -B -X utf8 tools/acceptance/imagesr_steady.py --device cuda --render
& $sr -B -X utf8 tools/acceptance/imagesr_steady.py --device cpu --quick
& $ben3 -B -X utf8 tools/acceptance/ben3_cuda_graph.py
```

复现独立 CPU 后端时，先按[独立程序说明](../../native/inference/README.md#复现)准备 CPU 依赖、导出网络和基准蒙版。OpenVINO 仅在试验子进程中使用。没有 OpenVINO 时可跳过安装并去掉 `--openvino`。

```powershell
$d = 'build/acceptance/ben3-ort'
uv pip install --python $ben3 --target "$d/ov" --no-deps openvino==2025.4.0 numpy==2.2.6
& $ben3 -B -X utf8 tools/acceptance/ben3_cpu.py --openvino
```
