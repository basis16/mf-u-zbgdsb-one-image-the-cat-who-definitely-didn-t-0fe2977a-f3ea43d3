#!/usr/bin/env python3
"""Verify the entry image: PNG signature, 1024x1024, <=1 MiB, decodable,
and actually containing the sofa-teal and cat-orange of the scene."""

import os
import struct
import tempfile
import unittest
import zlib

import main


def parse_png(data):
    assert data[:8] == b"\x89PNG\r\n\x1a\n", "bad PNG signature"
    pos, idat, ihdr = 8, bytearray(), None
    while pos < len(data):
        (length,) = struct.unpack(">I", data[pos:pos + 4])
        tag = data[pos + 4:pos + 8]
        body = data[pos + 8:pos + 8 + length]
        (crc,) = struct.unpack(">I", data[pos + 8 + length:pos + 12 + length])
        assert crc == zlib.crc32(tag + body) & 0xFFFFFFFF, f"bad CRC {tag}"
        if tag == b"IHDR":
            ihdr = struct.unpack(">IIBBBBB", body)
        elif tag == b"IDAT":
            idat += body
        pos += 12 + length
    return ihdr, zlib.decompress(bytes(idat))


class EntryImageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.canvas = main.render()
        cls.data = main.encode_png(cls.canvas)

    def test_gate_dimensions_and_size(self):
        ihdr, raw = parse_png(self.data)
        width, height, depth, colour = ihdr[:4]
        self.assertEqual((width, height), (1024, 1024))
        self.assertEqual((depth, colour), (8, 2))          # 8-bit RGB
        self.assertLessEqual(len(self.data), 1024 * 1024)  # 1 MiB gate
        # every scanline: 1 filter byte + 1024 RGB pixels
        self.assertEqual(len(raw), 1024 * (1 + 1024 * 3))

    def test_scene_colours_present(self):
        px = self.canvas.px
        colours = {tuple(px[i:i + 3]) for i in range(0, len(px), 3 * 997)}
        # teal sofa and orange cat must both be in the picture
        self.assertTrue(any(g > 100 and g > r + 40 for r, g, b in colours))
        self.assertTrue(any(r > 200 and 100 < g < 200 and b < 110
                            for r, g, b in colours))
        self.assertGreater(len(colours), 40)               # not a blank fill

    def test_main_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = os.path.join(tmp, "nested", "entry.png")
            self.assertEqual(main.main([out]), 0)
            with open(out, "rb") as fh:
                data = fh.read()
            ihdr, _ = parse_png(data)
            self.assertEqual(ihdr[:2], (1024, 1024))


if __name__ == "__main__":
    unittest.main()
