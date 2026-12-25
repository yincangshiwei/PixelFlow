"""用本机 BEN3 CUDA 环境导出固定单图的 ONNX Runtime FP16 试验模型。

运行 python -B -X utf8 tools/acceptance/ben3_fp16.py。依赖与 ben3_export.py
共用 build/acceptance/ben3-ort/deps。验证失败时保留上次成功的模型。
"""
from collections import Counter, defaultdict
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
OUT = ROOT / "build/acceptance/ben3-ort"
VENV = ROOT / "runtime/envs/ben3/.venv"
WEIGHTS = ROOT / "models/matting/ben3/ben3.safetensors"
TARGET = OUT / "ben3-fp16-mha-gap.onnx"
IMAGE = (1, 3, 1024, 1024)
TOKENS, HEADS, WIDTH = 4101, 12, 64  # 一个分类标记、四个寄存器标记和 64×64 个图像块
HIDDEN = (1, TOKENS, HEADS * WIDTH)
SPLIT = (1, HEADS, TOKENS, WIDTH)

if __name__ == "__main__" and Path(sys.prefix).resolve() != VENV.resolve():
    python = VENV / "Scripts/python.exe"
    if not python.is_file():
        raise SystemExit(f"缺少本机 BEN3 环境 {python}")
    sys.exit(subprocess.call([str(python), "-B", "-X", "utf8", str(Path(__file__).resolve())]))

sys.path.insert(0, str(OUT / "deps"))
import numpy as np
import onnx
from onnx import TensorProto, helper, numpy_helper


def require(condition, message):
    if not condition:
        raise ValueError(f"BEN3 导出检查失败，{message}")


def export_cuda(path):
    os.environ["HF_HUB_OFFLINE"] = "1"
    import torch
    from ben3 import BEN3

    class SingleImage(torch.nn.Module):
        def __init__(self, model):
            super().__init__()
            self.net = model.model
            self.fp = model.fp

        def forward(self, normalized):
            # 输入已完成 FP32 归一化。按官方 predict_hypotheses 顺序转换精度和执行 sigmoid。
            with torch.autocast(device_type="cuda", dtype=self.fp):
                logits, scores = self.net(normalized.to(dtype=self.fp))
                return logits.sigmoid().float(), scores.float()

    require(torch.cuda.is_available(), "CUDA 不可用")
    model = BEN3(str(WEIGHTS), device="cuda").eval()
    require(model.use_fp16 and model.fp == torch.float16, "模型未启用 FP16")
    require(model.model.encoder.rope_embeddings.inv_freq.dtype == torch.float32, "RoPE 频率必须保留 FP32")
    require(model.model.encoder.config._attn_implementation == "sdpa", "注意力实现不匹配")
    torch.onnx.export(
        SingleImage(model).eval(), (torch.zeros(IMAGE, device="cuda", dtype=torch.float32),), str(path),
        input_names=["input"], output_names=["masks", "scores"],
        opset_version=18, dynamo=True, external_data=False,
    )


def attribute(node, key):
    return next((helper.get_attribute_value(a) for a in node.attribute if a.name == key), None)


class Ben3Graph:
    """只识别已核对的 Dynamo 分解形式，保留原网络生成的 RoPE 和全部投影。"""

    def __init__(self, graph, *, dtype=TensorProto.FLOAT16):
        require(dtype in (TensorProto.FLOAT16, TensorProto.FLOAT), "仅支持 FP16 / FP32 图")
        self.dtype = dtype
        self.producers = {key: node for node in graph.node for key in node.output}
        self.consumers = defaultdict(list)
        for node in graph.node:
            for key in node.input:
                self.consumers[key].append(node)
        self.constants = {v.name: v for v in graph.initializer}
        self.types = {}
        for value in [*graph.input, *graph.output, *graph.value_info]:
            tensor = value.type.tensor_type
            self.types[value.name] = tensor.elem_type, tuple(d.dim_value for d in tensor.shape.dim)
        require([v.name for v in graph.input] == ["input"] and
                [v.name for v in graph.output] == ["masks", "scores"], "输入输出名称不匹配")
        for key, shape in (("input", IMAGE), ("masks", IMAGE), ("scores", (1, 3))):
            self.tensor(key, shape, TensorProto.FLOAT)

    def tensor(self, key, shape, dtype=None):
        if dtype is None:
            dtype = self.dtype
        require(self.types.get(key) == (dtype, shape), f"{key} 类型或尺寸不匹配")

    def constant(self, key):
        require(key in self.constants, f"缺少常量 {key}")
        return numpy_helper.to_array(self.constants[key])

    def parent(self, key, op):
        node = self.producers.get(key)
        require(node is not None and node.op_type == op, f"{key} 的来源应为 {op}")
        return node

    def following(self, node, op):
        key, = node.output
        users = self.consumers[key]
        require(len(users) == 1 and users[0].op_type == op and users[0].input[0] == key,
                f"{key} 应仅用作 {op} 的第一个输入")
        return users[0]

    def attention(self, softmax):
        # 拆开的 FP16 QK 矩阵乘法会溢出。只对没有掩码且缩放与官方 SDPA 一致的图进行融合。
        require(attribute(softmax, "axis") == -1, "Softmax 维度不匹配")
        qk = self.parent(softmax.input[0], "MatMul")
        self.tensor(qk.output[0], (1, HEADS, TOKENS, TOKENS))
        q, q_scale = self.parent(qk.input[0], "Mul").input
        kt, k_scale = self.parent(qk.input[1], "Mul").input
        scalar = np.float16 if self.dtype == TensorProto.FLOAT16 else np.float32
        for key in (q_scale, k_scale):
            scale = self.constant(key)
            require(scale.dtype == scalar and scale.shape == () and scale.item() == scalar(WIDTH**-0.25),
                    f"{key} 的 Q/K 缩放不匹配")

        # K 先合并批次与头，再转置末两轴并还原批次维度。沿实际输入向前找到旋转后的 K。
        self.tensor(kt, (1, HEADS, WIDTH, TOKENS))
        transpose = self.parent(self.parent(kt, "Reshape").input[0], "Transpose")
        require(attribute(transpose, "perm") == [0, 2, 1], "K 转置不匹配")
        self.tensor(transpose.input[0], (HEADS, TOKENS, WIDTH))
        k = self.parent(transpose.input[0], "Reshape").input[0]
        for key in (q, k):
            self.tensor(key, SPLIT)
            require(attribute(self.parent(key, "Concat"), "axis") == -2, f"{key} 的 RoPE 拼接维度不匹配")

        product = self.following(softmax, "MatMul")
        v_transpose = self.parent(product.input[1], "Transpose")
        merge = self.following(product, "Transpose")
        for node in (v_transpose, merge):
            require(attribute(node, "perm") == [0, 2, 1, 3], "拆头或合头的转置不匹配")
        self.tensor(product.input[1], SPLIT)
        v = self.parent(v_transpose.input[0], "Reshape").input[0]
        self.tensor(v, HIDDEN)
        output = self.following(merge, "Reshape")
        self.tensor(output.output[0], HIDDEN)
        require(self.constant(output.input[1]).tolist() == [1, TOKENS, -1], "合头尺寸不匹配")

        nodes = []
        for key in (q, k):
            nodes.append(helper.make_node("Transpose", [key], [key+"_bshd"], perm=[0, 2, 1, 3]))
            nodes.append(helper.make_node("Reshape", [key+"_bshd", output.input[1]], [key+"_bsh"]))
        nodes.append(helper.make_node("MultiHeadAttention", [q+"_bsh", k+"_bsh", v], list(output.output),
                                      domain="com.microsoft", num_heads=HEADS, scale=WIDTH**-0.5))
        return output.output[0], nodes

    def pool(self, node):
        # 官方分类头 AdaptiveAvgPool2d(1) 在该图中被拆成空间维度 ReduceMean，FP16 评分会出现 NaN。
        key, axes = node.input
        self.tensor(key, (1, 256, 512, 512))
        self.tensor(node.output[0], (1, 256, 1, 1))
        require(sorted(self.constant(axes).tolist()) == [-2, -1] and attribute(node, "keepdims") == 1,
                "分类头的全局平均池化维度不匹配")
        return node.output[0], [helper.make_node("GlobalAveragePool", [key], list(node.output))]


def fuse(model, *, dtype=TensorProto.FLOAT16):
    graph = model.graph
    require([(op.domain, op.version) for op in model.opset_import] == [("", 18)], "要求原始 opset 18 图")
    view = Ben3Graph(graph, dtype=dtype)
    replacements = {}
    for node in graph.node:
        if node.op_type == "Softmax":
            key, nodes = view.attention(node)
        elif node.op_type == "ReduceMean":
            key, nodes = view.pool(node)
        else:
            continue
        replacements[key] = nodes

    # 从两个输出回溯，仅保留替换后实际依赖的节点、权重和类型信息。
    used = {v.name for v in graph.output}
    live = []
    for node in reversed(graph.node):
        if not used.intersection(node.output):
            continue
        for item in reversed(replacements.get(node.output[0], [node])):
            live.append(item)
            used.update(item.input)
    counts = Counter(n.op_type for n in live)
    # BEN3 截取第 11 层特征，最后一层编码器不参与输出。
    require(len(replacements) == 12 and counts["MultiHeadAttention"] == 11 and counts["GlobalAveragePool"] == 1
            and not counts["Softmax"] and not counts["ReduceMean"], "应替换 11 处注意力和 1 处池化")
    del graph.node[:]
    graph.node.extend(reversed(live))
    for entries in (graph.value_info, graph.initializer):
        kept = [item for item in entries if item.name in used]
        del entries[:]
        entries.extend(kept)
    model.opset_import.append(helper.make_opsetid("com.microsoft", 1))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="ben3-export-", dir=OUT) as folder:
        source, candidate = Path(folder) / "raw.onnx", Path(folder) / TARGET.name
        export_cuda(source)
        onnx.checker.check_model(str(source), full_check=True)
        model = onnx.load(source)
        fuse(model)
        onnx.save(model, candidate)
        onnx.checker.check_model(str(candidate), full_check=True)
        candidate.replace(TARGET)
    print(f"已导出 {TARGET}，大小 {TARGET.stat().st_size:,} 字节")


if __name__ == "__main__":
    main()
