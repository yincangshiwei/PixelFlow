"""公开版 BEN3 的单图推理。复用四层编码特征，引导模式保留全部候选。"""
from __future__ import annotations

import sys

if __package__:
    from .pixelflow_device import stage
else:
    from pixelflow_device import stage


def supported(model):
    """仅适配核对过的模型和特征层编号，其他组合仍由上游推理。"""
    package = sys.modules.get("ben3")
    if (getattr(package, "__version__", None) != "0.1.0"
            or type(model) is not getattr(package, "BEN3", None)
            or getattr(sys.modules.get("transformers"), "__version__", None) != "4.57.6"):
        return False
    try:
        net = model.model
        head = net.seg_head
        return (not net.training and not model._compiled and model.image_size == 1024
                and isinstance(net, package.model.DPTSegmentation)
                and type(net.encoder) is package.model.DINOv3ViTModel
                and net.intermediate_layer_idx[net.encoder_name] == [2, 5, 8, 11]
                and len(net.encoder.layer) == 12 and net.n_register_tokens == 4
                and net.patch_size == head.patch_size == 16 and not head.use_clstoken
                and type(head) is package.model.DPTSegmentationHead
                and type(head.mask_head) is package.model.MultiMaskHead
                and len(head.mask_head.mask_heads) == 3)
    except (AttributeError, KeyError, TypeError):
        return False


def track_cpu_decoder(model):
    """随模型注册一次。普通、手选和三候选解码均在相同模块返回后报告进度。"""
    if not supported(model):
        return
    head = model.model.seg_head
    for module, phase in (
        (head.scratch.layer4_rn, "ben3_fusion"),
        (head.scratch.refinenet2, "ben3_fusion_high"),
        (head.scratch.refinenet1, "ben3_mask"),
        (head.mask_head.output_conv1, "ben3_upsample"),
        (head.mask_head.upsample_2x, "ben3_candidates"),
    ):
        module.register_forward_hook(lambda _module, _inputs, _output, name=phase: stage(name))


def _features(net, pixels):
    # 与 DINOv3 的 hidden_states 下标一致，0 是嵌入，11 是第 11 层输出。
    # 只保留解码器读取的四层，尾部归一化及第 12 层均不参与这些特征。
    stage("ben3_encoder")
    encoder = net.encoder
    hidden = encoder.embeddings(pixels, bool_masked_pos=None)
    positions = encoder.rope_embeddings(pixels)
    indices = net.intermediate_layer_idx[net.encoder_name]
    result = []
    for index, layer in enumerate(encoder.layer, 1):
        hidden = layer(hidden, attention_mask=None, position_embeddings=positions)
        if index in indices:
            result.append((hidden[:, 1 + net.n_register_tokens:],))
        if index == indices[-1]:
            break
    stage("ben3_decoder")
    return result


def _decode(head, features, side, hypothesis):
    # 保持原有投影、融合及插值的先后顺序。评分来自共享特征，与三个输出分支无关。
    layers = head.process_encoder_features(features, side, side)
    scratch = head.scratch
    a = scratch.layer1_rn(layers[0])
    b = scratch.layer2_rn(layers[1])
    c = scratch.layer3_rn(layers[2])
    d = scratch.layer4_rn(layers[3])
    del layers
    path = scratch.refinenet4(d, size=c.shape[2:])
    path = scratch.refinenet3(path, c, size=b.shape[2:])
    path = scratch.refinenet2(path, b, size=a.shape[2:])
    shared = scratch.refinenet1(path, a)
    branch = head.mask_head
    scores = head.classifier_head(shared) if hypothesis is None else None
    high = branch.upsample_2x(branch.output_conv1(shared))
    if high.shape[-2:] != (side * head.patch_size, side * head.patch_size):
        raise ValueError("BEN3 输出分辨率与输入不匹配")
    # 公开版这里的双线性插值输入输出同尺寸。延后读取分数，减少 GPU 等待。
    choice = int(scores.argmax(dim=1).item()) if hypothesis is None else hypothesis
    return branch.mask_heads[choice](high).sigmoid()


def _normalize(model, batch):
    import torch

    pixels = batch.to(device=model.device, dtype=torch.float32, non_blocking=True)
    return (pixels - model._imagenet_mean) / model._imagenet_std


def predict_guided(model, batch):
    """单图智能引导仍需比较三个候选，沿用完整的原生解码器和评分。"""
    import torch

    with torch.inference_mode():
        normalized = _normalize(model, batch)
        net = model.model
        side = model.image_size // net.patch_size
        with model._autocast_context():
            features = _features(net, normalized.to(dtype=model.fp))
            logits, scores = net.seg_head(features, side, side)
            return logits.sigmoid(), scores


def predict_one(model, image, hypothesis):
    """单图无引导或手选候选，沿用官方的读图、精度、归一化和原图还原。"""
    import torch

    with torch.inference_mode():
        tensor, _, (width, height) = model._pil_to_tensor(image)
        normalized = _normalize(model, tensor.unsqueeze(0))
        net = model.model
        with model._autocast_context():
            features = _features(net, normalized.to(dtype=model.fp))
            mask = _decode(net.seg_head, features, model.image_size // net.patch_size, hypothesis)
        return model._postprocess_batch_same_size(mask, (height, width))[0]
