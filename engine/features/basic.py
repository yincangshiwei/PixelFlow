"""把基础处理的批量规则展开为可独立提交和恢复的规格。"""
from engine.adapters.state import version


def size_count(options):
    return 1 + len(options.get("sizes", ())) if options.get("geometry", {}).get("enable_resize") else 1


def size_suffix(options, index):
    if size_count(options) == 1:
        return ""
    size = options["sizes"][index - 1] if index else options["geometry"]
    mode = size["resize_mode"]
    w, h = size["resize_w"], size["resize_h"]
    value = f"{w}x{h}" if mode == "fit" else str(h if mode == "height" else w)
    return f"_{index + 1:02d}_{mode}{value}"


def for_size(options, index, crop_box=()):
    """只改当前目标的局部副本，不改变冻结的批次、节点或预设。"""
    if not index and not crop_box:
        return options
    geometry = options["geometry"].copy()
    if index:
        geometry.update(options["sizes"][index - 1])
    if crop_box:
        x, y, w, h = crop_box
        geometry.update(crop_mode="manual", crop_x=x, crop_y=y, crop_w=w, crop_h=h)
    return {**options, "geometry": geometry}


def checked_boxes(raw, entries):
    """逐图修正只在 output.plan 中接收，必须和当前选择、源版本对应。"""
    if not isinstance(raw, dict) or len(raw) > len(entries):
        raise ValueError("逐图裁框与所选素材不匹配")
    boxes = {}
    for entry in entries:
        if entry.entry_id not in raw:
            continue
        value = raw[entry.entry_id]
        if (not isinstance(value, dict) or set(value) != {"version", "x", "y", "w", "h"}
                or not entry.source_stamp or value["version"] != version(entry.source_stamp)):
            raise ValueError("裁框对应的原图已变化，请重新确认")
        box = tuple(value[k] for k in ("x", "y", "w", "h"))
        if any(type(n) is not int or not (0 if i < 2 else 1) <= n <= 99999 for i, n in enumerate(box)):
            raise ValueError("裁框坐标或尺寸无效")
        boxes[entry.entry_id] = box
    if len(boxes) != len(raw):
        raise ValueError("逐图裁框与所选素材不匹配")
    return boxes
