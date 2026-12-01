import contextlib
import io
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src")))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import container_format as cf
import decompression
import sbwt_compress
from kdf_support import LightScryptMixin

KEY = "chiave-test"


def quiet(function, *args, **options):
    with contextlib.redirect_stdout(io.StringIO()) as output:
        result = function(*args, **options)
    return result, output.getvalue()


class TestFileWrappers(LightScryptMixin, unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.path = lambda name: os.path.join(self.directory.name, name)

    def test_binary_file_round_trip_writes_only_one_file(self):
        data = bytes(range(256)) * 40 + b"\x00\xff\xfe" * 1000  # not valid UTF-8
        with open(self.path("input.bin"), "wb") as handle:
            handle.write(data)

        size, log = quiet(sbwt_compress.compress_file, self.path("input.bin"),
                          self.path("out.sbwt"), KEY)
        self.assertEqual(size, os.path.getsize(self.path("out.sbwt")))
        self.assertEqual(sorted(os.listdir(self.directory.name)), ["input.bin", "out.sbwt"])
        for stage in ("KDF", "sBWT", "bMTF", "RLE", "PC", "MAC", "compression"):
            self.assertIn(f"-> elapsed time of {stage}", log)

        restored, log = quiet(decompression.decompress_file, self.path("out.sbwt"),
                              self.path("restored.bin"), KEY)
        self.assertEqual(restored, len(data))
        with open(self.path("restored.bin"), "rb") as handle:
            self.assertEqual(handle.read(), data)
        for stage in ("I-KDF", "I-MAC", "I-PC", "I-RLE", "I-BMTF", "I-BWT", "decompression"):
            self.assertIn(f"-> elapsed time of {stage}", log)

    def test_malformed_file_is_rejected_and_no_output_is_left(self):
        with open(self.path("bad.sbwt"), "wb") as handle:
            handle.write(b"SBWT" + bytes(100))
        with self.assertRaises(cf.ContainerFormatError):
            quiet(decompression.decompress_file, self.path("bad.sbwt"), self.path("out.bin"), KEY)
        self.assertFalse(os.path.exists(self.path("out.bin")))
        self.assertFalse(os.path.exists(self.path("out.bin.tmp")))

    def write(self, name, data):
        with open(self.path(name), "wb") as handle:
            handle.write(data)

    def compressed(self, data=b"contenuto " * 100):
        self.write("input.bin", data)
        quiet(sbwt_compress.compress_file, self.path("input.bin"), self.path("ok.sbwt"), KEY)
        with open(self.path("ok.sbwt"), "rb") as handle:
            return handle.read()

    def assert_fails_and_keeps_previous_output(self, error, name, password, **options):
        self.write("out.bin", b"precedente")
        before = sorted(os.listdir(self.directory.name))
        with self.assertRaises(error):
            quiet(decompression.decompress_file, self.path(name), self.path("out.bin"),
                  password, **options)
        with open(self.path("out.bin"), "rb") as handle:
            self.assertEqual(handle.read(), b"precedente")
        self.assertEqual(sorted(os.listdir(self.directory.name)), before)

    def test_wrong_password_keeps_previous_output(self):
        self.compressed()
        self.assert_fails_and_keeps_previous_output(cf.AuthenticationError, "ok.sbwt", "altra")

    def test_tampered_file_keeps_previous_output(self):
        blob = bytearray(self.compressed())
        blob[80] ^= 1
        self.write("bad.sbwt", blob)
        self.assert_fails_and_keeps_previous_output(cf.AuthenticationError, "bad.sbwt", KEY)

    def test_wrong_password_creates_no_output(self):
        self.compressed()
        with self.assertRaises(cf.AuthenticationError):
            quiet(decompression.decompress_file, self.path("ok.sbwt"), self.path("new.bin"), "altra")
        self.assertEqual(sorted(os.listdir(self.directory.name)), ["input.bin", "ok.sbwt"])

    def test_output_limit(self):
        self.compressed(b"x" * 1000)
        self.assert_fails_and_keeps_previous_output(cf.ContainerFormatError, "ok.sbwt", KEY,
                                                    max_output_size=999)
        for limit in (1000, None):
            with self.subTest(limit=limit):
                size, _ = quiet(decompression.decompress_file, self.path("ok.sbwt"),
                                self.path("out.bin"), KEY, max_output_size=limit)
                self.assertEqual(size, 1000)

    def test_default_output_limit_is_one_gib(self):
        self.compressed()
        with mock.patch("pipeline.decompress_bytes", return_value=b"") as decompress:
            quiet(decompression.decompress_file, self.path("ok.sbwt"), self.path("out.bin"), KEY)
        self.assertEqual(decompress.call_args.kwargs["max_output_size"], 2**30)

    def test_failed_write_leaves_no_temporary_file(self):
        self.write("out.bin", b"precedente")
        for target in ("os.replace", "builtins.open"):
            with self.subTest(target=target):
                if target == "os.replace":
                    patcher = mock.patch(target, side_effect=OSError("disk full"))
                else:
                    original = open

                    def failing_open(path, mode):
                        handle = original(path, mode)
                        handle.write(b"partial")
                        wrapper = mock.MagicMock()
                        wrapper.__enter__.return_value.write.side_effect = OSError("disk full")
                        wrapper.__exit__.side_effect = lambda *exc: handle.close()
                        return wrapper

                    patcher = mock.patch(target, failing_open)
                with patcher, self.assertRaises(OSError):
                    sbwt_compress.write_atomically(self.path("out.bin"), b"nuovo")
                self.assertEqual(os.listdir(self.directory.name), ["out.bin"])
                with open(self.path("out.bin"), "rb") as handle:
                    self.assertEqual(handle.read(), b"precedente")

    def test_only_huffman_mode_is_supported(self):
        sbwt_compress.check_mode(0)
        for mode in (1, 2):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                sbwt_compress.check_mode(mode)


if __name__ == "__main__":
    unittest.main()
