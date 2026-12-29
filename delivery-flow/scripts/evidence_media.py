"""检查截图和录屏容器。页面验收另读实际像素，视频只核对样本。"""
import mmap
import struct
import zlib
from pathlib import Path

PIXEL_LIMIT = 16_777_216


def _uint(data):
    if not 1 <= len(data) <= 8:
        raise ValueError
    return int.from_bytes(data, "big")


def _png(data, pixel_limit=None):
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        return False
    stream = zlib.decompressobj()
    pos, pixels = 8, 0
    while pos < len(data):
        size, key = struct.unpack_from(">I4s", data, pos)
        end = pos + 8 + size
        if end + 4 > len(data) or zlib.crc32(data[pos+4:end]) != _uint(data[end:end+4]):
            return False
        chunk = data[pos+8:end]
        if pos == 8:
            if key != b"IHDR" or size != 13:
                return False
            w, h, depth, color, compression, filtering, interlace = struct.unpack(">IIBBBBB", chunk)
            if pixel_limit and w * h > pixel_limit:
                return False
            channels = {0: 1, 2: 3, 3: 1, 4: 2, 6: 4}[color]
            depths = {0: (1, 2, 4, 8, 16), 3: (1, 2, 4, 8)}.get(color, (8, 16))
            if not w or not h or compression or filtering or interlace > 1 or depth not in depths:
                return False
            # Adam7 交错图像分七遍编码，每遍各自按行补齐字节并带一个过滤字节。
            passes = ((0, 0, 8, 8), (4, 0, 8, 8), (0, 4, 4, 8), (2, 0, 4, 4), (0, 2, 2, 4),
                      (1, 0, 2, 2), (0, 1, 1, 2)) if interlace else ((0, 0, 1, 1),)
            rows = [(1 + (len(range(x, w, dx)) * channels * depth + 7) // 8, len(range(y, h, dy)))
                    for x, y, dx, dy in passes if x < w and y < h]
            expected = sum(length * count for length, count in rows)
            strides = (length for length, count in rows for _ in range(count))
            row_start = 0
        elif key == b"IDAT":
            while chunk:
                block = stream.decompress(chunk, 1024 * 1024)
                while row_start < pixels + len(block):
                    if row_start >= expected or block[row_start - pixels] > 4:
                        return False
                    row_start += next(strides)
                pixels += len(block)
                if pixels > expected or stream.unused_data:
                    return False
                chunk = stream.unconsumed_tail
        elif key == b"IEND":
            if not size and end + 4 == len(data) and stream.eof and pixels == expected:
                return w, h
            return False
        pos = end + 4
    return False


def _unfilter(row, prior, stride, method):
    """按 PNG 行过滤器复原通道，兼容没有 Pillow 的宿主。"""
    if not method:
        return
    for i, value in enumerate(row):
        left = row[i-stride] if i >= stride else 0
        up = prior[i]
        if method == 1:
            predict = left
        elif method == 2:
            predict = up
        elif method == 3:
            predict = (left + up) // 2
        else:
            corner = prior[i-stride] if i >= stride else 0
            a, b, c = abs(up-corner), abs(left-corner), abs(left+up-2*corner)
            predict = left if a <= b and a <= c else up if b <= c else corner
        row[i] = (value + predict) & 255


def _png_rgb(data, width, height):
    depth, color, interlace = data[24], data[25], data[28]
    if depth != 8 or interlace or color not in (2, 6):
        raise ValueError("请导出非交错 8 位 RGB/RGBA PNG，或使用有 Pillow 的 Python 环境")
    pos, stream = 8, bytearray()
    while pos < len(data):
        size, kind = struct.unpack_from(">I4s", data, pos)
        if kind == b"IDAT":
            stream.extend(data[pos+8:pos+8+size])
        if kind == b"tRNS":
            raise ValueError("带透明色表的截图请转为 RGBA PNG")
        if kind == b"acTL":
            raise ValueError("须提供单帧截图")
        pos += 12 + size
    channels = 3 if color == 2 else 4
    stride = width * channels
    raw = zlib.decompress(stream)
    prior, pixels = bytearray(stride), bytearray()
    for i in range(0, len(raw), stride + 1):
        row = bytearray(raw[i+1:i+1+stride])
        _unfilter(row, prior, channels, raw[i])
        prior = row
        if channels == 3:
            pixels.extend(row)
        else:
            rgb = bytearray(width * 3)
            for c in range(3):
                rgb[c::3] = row[c::4]
            for x, alpha in enumerate(row[3::4]):
                if alpha < 255:
                    for c in range(3*x, 3*x+3):
                        rgb[c] = 255 - ((255 - rgb[c]) * alpha + 127) // 255
            pixels.extend(rgb)
    return bytes(pixels)


def read_rgb(path, *, min_image_side=32):
    """返回 (宽, 高, 可见 RGB 字节)。只接受已核对结构和解压尺寸的单帧画面。"""
    width, height = check_media(path, min_image_side=min_image_side, pixel_limit=PIXEL_LIMIT)
    try:
        from PIL import Image
    except ImportError:
        if path.suffix.lower() != ".png":
            raise ValueError(f"{path.name} 需要 Pillow 解码，请改用非交错 8 位 RGB/RGBA PNG")
        return width, height, _png_rgb(path.read_bytes(), width, height)
    try:
        with Image.open(path) as image:
            if image.size != (width, height) or getattr(image, "is_animated", False):
                raise ValueError(f"{path.name} 须为尺寸确定的单帧画面")
            if "A" in image.getbands() or "transparency" in image.info:
                rgba = image.convert("RGBA")
                rgb = Image.new("RGB", image.size, "white")
                rgb.paste(rgba, mask=rgba.getchannel("A"))
            else:
                rgb = image.convert("RGB")
            return width, height, rgb.tobytes()
    except (OSError, Image.DecompressionBombError) as exc:
        raise ValueError(f"{path.name} 无法解码画面") from exc


def _jpeg(data):
    if data[:2] != b"\xff\xd8" or data[-2:] != b"\xff\xd9":
        return False
    pos, frame = 2, False
    while pos < len(data) - 2 and data[pos] == 255:
        pos += 1
        if data[pos] == 255:
            continue
        marker, length = struct.unpack_from(">BH", data, pos)
        end = pos + 1 + length
        if length < 2 or end > len(data) - 2:
            return False
        if marker in (0xC0, 0xC1, 0xC2):
            h, w, channels = struct.unpack_from(">HHB", data, pos + 4)
            frame = w and h and channels and length == 8 + 3 * channels
        if marker == 0xDA:
            channels = data[pos + 3]
            if frame and channels and length == 6 + 2 * channels and end < len(data) - 2:
                return w, h
            return False
        pos = end
    return False


def _box_ranges(data):
    pos = 0
    while pos < len(data):
        size, key = struct.unpack_from(">I4s", data, pos)
        start = pos + 8
        if size == 1:
            size, = struct.unpack_from(">Q", data, start)
            start += 8
        end = pos + size if size else len(data)
        if not start <= end <= len(data):
            raise ValueError
        yield key, pos, start, end
        pos = end


def _boxes(data):
    for key, _, start, end in _box_ranges(data):
        yield key, data[start:end]


def _fragment_sample(header, run, base):
    """按 trun 标志计算连续样本的偏移与总长度。"""
    options, flags = _uint(header[1:4]), _uint(run[1:4])
    count = _uint(run[4:8])
    stride = 4 * (flags & 0xF00).bit_count()
    start = 16 if flags & 4 else 12
    if not flags & 1 or not count or len(run) < start + stride * count:
        return 0, 0
    if options & 1:
        base, = struct.unpack_from(">Q", header, 8)
    offset, = struct.unpack_from(">i", run, 8)
    if flags & 0x200:
        pos = 12 + 4 * (flags & 0x104).bit_count()
        size = sum(_uint(run[i:i+4]) for i in range(pos, pos + stride * count, stride))
    elif options & 0x10:
        pos = 8 + 8 * (options & 1) + 4 * (options & 0x0A).bit_count()
        size, = struct.unpack_from(">I", header, pos)
        size *= count
    else:
        return 0, 0
    return base + offset, size


def _mp4_duration(media, table, count):
    header, timing = media.get(b"mdhd"), table.get(b"stts")
    if not header or not timing:
        return None
    scale, = struct.unpack_from(">I", header, 20 if header[0] else 12)
    entries, = struct.unpack_from(">I", timing, 4)
    if not scale or len(timing) != 8 + entries * 8:
        return None
    frames = ticks = 0
    for n, delta in struct.iter_unpack(">II", timing[8:]):
        frames += n
        ticks += n * delta
    return ticks * 1000 // scale if frames == count else None


def _mp4(data):
    top = dict(_boxes(data))
    media_ranges = [(a, b) for key, _, a, b in _box_ranges(data) if key == b"mdat"]
    if len(top[b"ftyp"]) < 8 or not media_ranges:
        return False

    def present(offset, size):
        if size <= 0 or not any(a <= offset and offset + size <= b for a, b in media_ranges):
            return False
        # AVC/HEVC 样本可能以四字节 NAL 长度开头，长度字段本身不能证明有画面数据。
        sample = data[offset:offset+min(size, 64)]
        if size > 4 and _uint(sample[:4]) == size - 4:
            sample = sample[4:]
        return any(sample)

    tracks = {}
    for key, track in _boxes(top[b"moov"]):
        if key != b"trak":
            continue
        info = dict(_boxes(track))
        media = dict(_boxes(info[b"mdia"]))
        if media[b"hdlr"][8:12] != b"vide":
            continue
        table = dict(_boxes(dict(_boxes(media[b"minf"]))[b"stbl"]))
        desc = table[b"stsd"]
        width, height = struct.unpack_from(">HH", desc, 40)
        if not (_uint(desc[4:8]) and width and height):
            continue
        sizes = table[b"stsz"]
        fixed, count = struct.unpack_from(">II", sizes, 4)
        if count:
            offsets, width = (table[b"stco"], 4) if b"stco" in table else (table[b"co64"], 8)
            chunks = _uint(offsets[4:8])
            if not 1 <= chunks <= count or len(offsets) < 8 + width * chunks:
                return False
            if not fixed and len(sizes) < 12 + 4 * count:
                return False
            total = fixed * count if fixed else sum(n for n, in struct.iter_unpack(">I", sizes[12:12+4*count]))
            if total > sum(end - start for start, end in media_ranges):
                return False
            if present(_uint(offsets[8:8+width]), fixed or _uint(sizes[12:16])):
                return count, _mp4_duration(media, table, count)
            return False
        # 浏览器分片录屏的样本表为空，用 tkhd 与 tfhd 的轨道编号关联 trun。
        header = info[b"tkhd"]
        tracks[_uint(header[20:24] if header[0] else header[12:16])] = 0
    for key, base, start, end in _box_ranges(data):
        if key != b"moof":
            continue
        for name, fragment in _boxes(data[start:end]):
            if name == b"traf":
                boxes = dict(_boxes(fragment))
                header = boxes[b"tfhd"]
                track = _uint(header[4:8])
                if track in tracks and present(*_fragment_sample(header, boxes[b"trun"], base)):
                    tracks[track] += _uint(boxes[b"trun"][4:8])
    return (max(tracks.values()), None) if any(tracks.values()) else False


def _vint(data, pos, *, identifier=False):
    """EBML 变长整数。元素编号保留长度标志位。"""
    width = 9 - data[pos].bit_length()
    end = pos + width
    if width > 8 or end > len(data):
        raise ValueError
    value = _uint(data[pos:end])
    return (value if identifier else value ^ (1 << (7 * width))), end


def _elements(data):
    pos = 0
    while pos < len(data):
        key, pos = _vint(data, pos, identifier=True)
        size, start = _vint(data, pos)
        end = start + size
        if key in (0x18538067, 0x1F43B675) and size == (1 << (7 * (start - pos))) - 1:
            end = len(data)  # 流式 Segment 或 Cluster 可以没有预先写定的长度。
        if end > len(data):
            raise ValueError
        yield key, data[start:end]
        pos = end


def _webm(data):
    top = dict(_elements(data))
    if dict(_elements(top[0x1A45DFA3]))[0x4282] != b"webm":
        return False
    tracks = {}
    scale = 1_000_000
    for key, node in _elements(top[0x18538067]):
        if key == 0x1549A966:  # Info / TimestampScale
            scale = _uint(dict(_elements(node)).get(0x2AD7B1, b"\x0f\x42\x40"))
        if key == 0x1654AE6B:  # Tracks
            for kind, entry in _elements(node):
                if kind != 0xAE:
                    continue
                info = dict(_elements(entry))
                if _uint(info[0x83]) == 1 and info[0x86][:2] == b"V_":
                    video = dict(_elements(info[0xE0]))
                    if _uint(video[0xB0]) and _uint(video[0xBA]):
                        tracks[_uint(info[0xD7])] = []
        elif key == 0x1F43B675:  # Cluster 中的 SimpleBlock 或 BlockGroup/Block
            start_time = 0
            for kind, block in _elements(node):
                if kind == 0xE7:
                    start_time = _uint(block)
                    continue
                if kind == 0xA0:
                    block = dict(_elements(block))[0xA1]
                elif kind != 0xA3:
                    continue
                track, start = _vint(block, 0)
                if track in tracks and any(block[start+3:start+67]):
                    offset, = struct.unpack_from(">h", block, start)
                    tracks[track].append(start_time + offset)
    times = max(tracks.values(), key=len, default=[])
    return (len(times), (max(times) - min(times)) * scale // 1_000_000) if times else False


def check_media(path: Path, *, min_frames=1, min_ms=0, min_image_side=0, pixel_limit=None):
    """按扩展名检查结构，大文件只映射只读视图。"""
    validators = {".png": _png, ".jpg": _jpeg, ".jpeg": _jpeg, ".mp4": _mp4, ".webm": _webm}
    suffix = path.suffix.lower()
    if suffix in validators and path.stat().st_size:
        with path.open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as data:
            try:
                info = (_png(memoryview(data), pixel_limit) if suffix == ".png"
                        else validators[suffix](memoryview(data)))
            except (IndexError, KeyError, ValueError, struct.error, zlib.error):
                info = False
            if info:
                if suffix in (".png", ".jpg", ".jpeg"):
                    if min_frames > 1 or min_ms:
                        raise ValueError(f"{path.name} 不是录屏")
                    if min(info) < min_image_side:
                        raise ValueError(f"{path.name} 仅有 {info[0]}×{info[1]} 像素，"
                                         f"页面截图的宽和高均须至少 {min_image_side} 像素")
                    if pixel_limit:
                        if info[0] * info[1] > pixel_limit:
                            raise ValueError(f"{path.name} 截图超过 {pixel_limit} 像素")
                        return info
                else:
                    if min_image_side:
                        raise ValueError(f"{path.name} 须为 PNG 或 JPEG 截图")
                    frames, duration = info
                    if frames < min_frames:
                        raise ValueError(f"{path.name} 仅有 {frames} 帧，至少需要 {min_frames} 帧")
                    if min_ms and (duration is None or duration < min_ms):
                        raise ValueError(f"{path.name} 无法证明时长达到 {min_ms} 毫秒")
                return
    raise ValueError(f"{path.name} {suffix[1:].upper()} 文件损坏或不完整")
