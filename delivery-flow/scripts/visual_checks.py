"""用相同窗口尺寸的实际像素核对设计、主控件和操作结果。"""
import evidence_media
from quality_gates import meaningful


CHANNEL_DELTA = 24
MIN_PIXELS = 8
PAGE_LIMIT = 0.10
CONTROL_LIMIT = 0.20


def picture(path):
    width, height, pixels = evidence_media.read_rgb(path)
    # 采样点数保证不足 MIN_PIXELS 个坏点无法改变纯色画面的基准值。
    for channel in range(3):
        values = pixels[channel::3]
        span = 2 * MIN_PIXELS
        base = sorted(values[i * (len(values) - 1) // span] for i in range(span + 1))[MIN_PIXELS]
        table = bytes(abs(n - base) >= CHANNEL_DELTA for n in range(256))
        if values.translate(table).count(1) >= MIN_PIXELS:
            return width, height, pixels
    raise ValueError(f"{path.name} 为纯色或近乎纯色，须留存可辨认的应用窗口")


def _rect(box, width, height, label):
    if (not isinstance(box, list) or len(box) != 4 or not all(type(n) is int for n in box)
            or min(box[:2]) < 0 or min(box[2:]) <= 0
            or box[0] + box[2] > width or box[1] + box[3] > height):
        raise ValueError(f"{label} 须在窗口内，按像素填写 [左, 上, 宽, 高]")
    return box


def _bounds(row, controls, width, height, key):
    bounds = row.get("bounds")
    if not isinstance(bounds, dict) or bounds.keys() != set(controls):
        raise ValueError(f"{key} 须在 bounds 逐项填写主控件位置和尺寸")
    for name, box in bounds.items():
        _rect(box, width, height, f"{key} bounds {name}")
    return bounds


def _overlap(a, b):
    return all(a[i] < b[i]+b[i+2] and b[i] < a[i]+a[i+2] for i in (0, 1))


def design(key, spec, size):
    if "after_size" in spec:
        after = spec["after_size"]
        if (not isinstance(after, list) or len(after) != 2 or not all(type(n) is int and n >= 32 for n in after)
                or after[0] * after[1] > evidence_media.PIXEL_LIMIT):
            raise ValueError(f"{key} after_size 须为可取证的末图像素尺寸 [宽, 高]")
    profile = spec.get("profile")
    if not isinstance(profile, dict) or not all(meaningful(profile.get(k)) for k in ("theme", "font", "sample")):
        raise ValueError(f"{key} profile 须固定 theme、font、sample")
    bounds = _bounds(spec, spec["controls"], *size, key)
    masks = spec.get("masks", [])
    if not isinstance(masks, list) or len(masks) > 32:
        raise ValueError(f"{key} masks 须为至多 32 个动态区域")
    area = 0
    for i, box in enumerate(masks):
        x, y, w, h = _rect(box, *size, f"{key} masks")
        if any(_overlap(box, other) for other in (*bounds.values(), *masks[:i])):
            raise ValueError(f"{key} 动态区域不得相互重叠或遮挡主控件")
        area += w * h
    if area * 2 > size[0] * size[1]:
        raise ValueError(f"{key} 遮挡超过窗口一半，请使用固定样本")


def _diff(width, height, a, b, masks):
    """每个像素只计一次。跳过完全一致的块，限制大图运算的临时内存。"""
    try:
        from PIL import Image, ImageChops
    except ImportError:
        Image = None
    changed = bytearray(width * height)
    stride = 262144 if Image else 1024
    for start in range(0, len(changed), stride):
        left = a[start*3:(start+stride)*3]
        right = b[start*3:(start+stride)*3]
        if left == right:
            continue
        if Image is None:
            for i, (u, v) in enumerate(zip(left, right)):
                if abs(u-v) >= CHANNEL_DELTA:
                    changed[start + i//3] = 1
        else:
            shape = len(left)//3, 1
            layers = ImageChops.difference(Image.frombytes("RGB", shape, left), Image.frombytes("RGB", shape, right))
            red, green, blue = layers.split()
            maximum = ImageChops.lighter(red, ImageChops.lighter(green, blue))
            changed[start:start+stride] = maximum.point(lambda v: int(v >= CHANNEL_DELTA)).tobytes()
    for x, y, w, h in masks:
        for offset in range(width*y+x, width*(y+h)+x, width):
            changed[offset:offset+w] = bytes(w)
    return changed


def measure(key, row, spec, actual, reference, after):
    width, height, pixels = actual
    size = (width, height)
    capture = row.get("capture")
    if (not isinstance(capture, dict) or not meaningful(capture.get("window"))
            or capture.get("method") not in ("accessibility", "dom", "window", "manual")
            or not isinstance(capture.get("landmarks"), list)
            or len(capture["landmarks"]) != len(row["journey"])
            or not all(meaningful(item) for item in capture["landmarks"])):
        raise ValueError(f"{key} capture 须记录实际窗口、测量方式和入口路径每一步的定位依据")
    bounds = _bounds(row, row["controls"], width, height, key)
    result = {"size": [width, height]}
    masks = []
    if reference:
        if reference[:2] != size:
            raise ValueError(f"{key} 窗口尺寸与设计对照图不一致")
        design(key, spec, size)
        if row.get("profile") != spec["profile"]:
            raise ValueError(f"{key} 实测 profile 与设计环境或样本不符")
        masks = spec.get("masks", [])
        changes = _diff(*size, pixels, reference[2], masks)
        area = width * height - sum(w*h for _, _, w, h in masks)
        ratio = changes.count(1) / area
        if ratio > PAGE_LIMIT:
            raise ValueError(f"{key} 窗口像素差异 {ratio:.2%} 超过 {PAGE_LIMIT:.0%}，请复核原图")
        result.update(diff_ratio=ratio, controls={})
        for name, box in spec["bounds"].items():
            x, y, w, h = box
            offset = max(abs(a-b) for a, b in zip(box, bounds[name]))
            if offset > 2 or any(_overlap(mask, bounds[name]) for mask in masks):
                raise ValueError(f"{key} {name} 位置或尺寸偏差超过 2 像素，或落入动态区域")
            count = sum(changes.count(1, start, start+w) for start in range(width*y+x, width*(y+h)+x, width))
            ratio = count / (w*h)
            if ratio > CONTROL_LIMIT:
                raise ValueError(f"{key} {name} 区域像素差异 {ratio:.2%} 超过 {CONTROL_LIMIT:.0%}")
            result["controls"][name] = {"offset_px": offset, "diff_ratio": ratio}
    if after:
        if list(after[:2]) != (spec or {}).get("after_size", list(size)):
            raise ValueError(f"{key} 末图尺寸与约定不符，屏幕旋转等情况请在设计中声明 after_size")
        if after[:2] != size:
            result["after_size"] = list(after[:2])
        elif row["steps"][-1]["after"] != row["initial"]:
            count = _diff(*size, pixels, after[2], masks).count(1)
            if count < MIN_PIXELS:
                raise ValueError(f"{key} 操作前后仅 {count} 个像素有可见变化，须补充有效画面")
            result["changed_pixels"] = count
    return result
