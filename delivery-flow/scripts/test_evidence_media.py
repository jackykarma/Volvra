"""用可逐字段改写的最小容器，验证证据检查能识别空壳和错误的轨道。"""
import tempfile
import unittest
import zlib
from pathlib import Path
from struct import pack

from evidence_media import check_media, _png_rgb, _unfilter


def png(pixels, width=1, height=1):
    def chunk(kind, payload):
        return pack(">I", len(payload)) + kind + payload + pack(">I", zlib.crc32(kind + payload))

    header = pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", pixels[:3])
            + chunk(b"IDAT", pixels[3:]) + chunk(b"IEND", b""))


def box(name, payload):
    return pack(">I4s", 8 + len(payload), name) + payload


def mp4(handler=b"vide", count=1, fragment=None, frames=1):
    head = box(b"ftyp", b"isom\0\0\0\0isom")
    media = box(b"mdat", b"\0\0\0\x04test" * frames)
    sample = box(b"avc1", bytes(24) + pack(">HH", 16, 12) + bytes(50))
    desc = box(b"stsd", pack(">II", 0, 1) + sample)
    sizes = box(b"stsz", pack(">III", 0, 8, count))
    offsets = box(b"stco", pack(">III", 0, 1, len(head) + 8))
    timing = box(b"stts", pack(">IIII", 0, 1, count, 100))
    table = box(b"minf", box(b"stbl", desc + sizes + offsets + timing))
    header = box(b"mdhd", bytes(12) + pack(">II", 1000, count * 100))
    mdia = box(b"mdia", box(b"hdlr", bytes(8) + handler) + header + table)
    track = box(b"trak", box(b"tkhd", bytes(12) + pack(">I", 1)) + mdia)
    movie = box(b"moov", track)
    if fragment is None:
        return head + media + movie
    tfhd = box(b"tfhd", pack(">II", 0x020000, fragment))
    trun = box(b"trun", pack(">IIII", 0x201, 1, 56 + 8, 8))
    return head + movie + box(b"moof", box(b"traf", tfhd + trun)) + media


def webm(track=1, block=1, payload=b"frame", grouped=False):
    def element(name, data):
        return bytes.fromhex(name) + bytes([128 + len(data)]) + data

    header = element("1a45dfa3", element("4282", b"webm"))
    video = element("e0", element("b0", b"\x10") + element("ba", b"\x0c"))
    entry = element("d7", b"\x01") + element("83", bytes([track])) + element("86", b"V_VP8") + video
    frame = bytes([128 + block, 0, 0, 128]) + payload
    data = element("a0", element("a1", frame)) if grouped else element("a3", frame)
    return (header + bytes.fromhex("18538067ff") + element("1654ae6b", element("ae", entry))
            + element("1f43b675", data))


class MediaTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)

    def check(self, ext, data):
        path = self.directory / ("test." + ext)
        path.write_bytes(data)
        self.assertIsNone(check_media(path))

    def reject(self, ext, *samples):
        for i, data in enumerate(samples):
            with self.subTest(ext=ext, sample=i), self.assertRaisesRegex(ValueError, "test." + ext):
                self.check(ext, data)

    def test_png_requires_crc_complete_zlib_stream_and_exact_row_size(self):
        compressed = zlib.compress(bytes(4))
        good = png(compressed)
        self.check("PNG", good)
        self.reject("png", good[:-1] + bytes([good[-1] ^ 1]), png(b"not deflated"),
                    png(compressed[:-1]), png(zlib.compress(bytes(3))), png(zlib.compress(b"\x05xxx")), good + b"junk")

    def test_standard_library_reconstructs_filters_and_wrapped_channels(self):
        prior = bytes([25, 30, 40, 50, 60, 70])
        actual = bytes([15, 50, 20, 31, 90, 98])
        for method, predictors in enumerate((
                [0]*6, [0, 0, 0, 15, 50, 20], list(prior), [12, 15, 20, 32, 55, 45],
                [25, 30, 40, 50, 60, 40])):
            row = bytearray((v-p) % 256 for v, p in zip(actual, predictors))
            _unfilter(row, prior, 3, method)
            self.assertEqual(row, actual, method)
        same = png(zlib.compress(bytes(1) + actual + bytes([2]) + bytes(6)), 2, 2)
        self.assertEqual(_png_rgb(same, 2, 2), actual * 2)

    def test_jpeg_needs_frame_dimensions_before_scan(self):
        head = b"\xff\xd8\xff\xdb\0C\0" + b"\x01" * 64
        frame = b"\xff\xc0\0\x0b\x08\0\x10\0\x10\x01\x01\x11\0"
        scan = b"\xff\xda\0\x08\x01\x01\0\0\x3f\0sample\xff\xd9"
        self.check("jpeg", head + frame + scan)
        path = self.directory / "test.jpeg"
        check_media(path, min_image_side=16)
        with self.assertRaisesRegex(ValueError, "16×16"):
            check_media(path, min_image_side=32)
        self.reject("jpg", head + scan, head + frame[:7] + bytes(2) + frame[9:] + scan,
                    head + frame + scan[:-2], b"\xff\xd8\xff\xda" + bytes(128) + b"\xff\xd9")

    def test_mp4_needs_video_samples_in_regular_or_matching_fragmented_track(self):
        self.check("mp4", mp4())
        self.check("mp4", mp4(count=0, fragment=1))
        self.reject("mp4", b"".join(box(k, bytes(96)) for k in (b"ftyp", b"moov", b"mdat")),
                    mp4(b"soun"), mp4(count=0), mp4(count=0, fragment=2), mp4()[:-1])

    def test_recording_requires_multiple_samples_and_declared_duration(self):
        for suffix, data in (("mp4", mp4()), ("mp4", mp4(count=0, fragment=1)), ("webm", webm())):
            path = self.directory / f"short.{suffix}"
            path.write_bytes(data)
            with self.assertRaisesRegex(ValueError, "帧"):
                check_media(path, min_frames=2)
        path = self.directory / "test.mp4"
        path.write_bytes(mp4(count=2, frames=2))
        check_media(path, min_frames=2, min_ms=200)
        with self.assertRaisesRegex(ValueError, "时长"):
            check_media(path, min_frames=2, min_ms=201)

    def test_mp4_sample_must_fit_inside_media_data(self):
        regular = mp4()
        fragmented = mp4(count=0, fragment=1)
        self.reject("mp4", regular.replace(b"stsz" + bytes(4) + pack(">I", 8), b"stsz" + bytes(4) + pack(">I", 99)),
                    mp4(count=2),
                    regular.replace(b"\0\0\0\x04test", b"\0\0\0\x04" + bytes(4)),
                    regular.replace(b"stco" + pack(">II", 0, 1), b"stco" + pack(">II", 0, 2)),
                    fragmented.replace(b"trun" + pack(">II", 0x201, 1), b"trun" + pack(">II", 0x201, 2)),
                    regular.replace(b"stco" + pack(">III", 0, 1, 28), b"stco" + pack(">III", 0, 1, 2)),
                    fragmented.replace(pack(">II", 64, 8), pack(">II", 64, 9)))

    def test_webm_requires_media_block_matching_video_track(self):
        self.check("webm", webm())
        self.check("webm", webm(grouped=True))
        self.reject("webm", b"\x1aE\xdf\xa3webm\x18\x53\x80\x67\x1f\x43\xb6\x75" + bytes(128),
                    webm(track=2), webm(block=2), webm(payload=b""), webm()[:-1])

    def test_truncated_headers_and_unknown_types(self):
        for ext in ("mp4", "webm", "png", "jpeg", "txt"):
            self.reject(ext, b"", b"\x01", b"\xff" * 8, bytes(40))
