"""Offline tests with generated video and audio. No account or media assets required."""

from array import array
from math import pi, sin
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

import dy_media


class InputTests(unittest.TestCase):
    def test_prefers_ffmpeg_from_path(self):
        with patch("dy_media.shutil.which", return_value="my-ffmpeg"):
            self.assertEqual(dy_media.get_ffmpeg(), "my-ffmpeg")

    def test_rejects_remote_paths_filters_and_invalid_gain_before_processing(self):
        with tempfile.TemporaryDirectory() as directory, patch("dy_media._run") as run:
            dest = Path(directory) / "result.mp4"
            src = Path(directory) / "clip.mp4"
            src.touch()
            for path in ("https://example.com/clip.mp4", "//server/share/file", "concat:foo|bar"):
                with self.subTest(path=path), self.assertRaises(ValueError):
                    dy_media.render(Path(path), dest, "portrait", "original")
                with self.subTest(music=path), self.assertRaises(ValueError):
                    dy_media.render(src, dest, "fit", "warm", Path(path))
            for args in (("fit", "hue=s=0"), ("fit;null", "mono"), ("fit", [])):
                with self.subTest(args=args), self.assertRaises(ValueError):
                    dy_media.render(src, dest, *args)
            for value in (-1, 1.1, True, None, "1", float("nan"), float("inf")):
                with self.subTest(value=value), self.assertRaises(ValueError):
                    dy_media.render(src, dest, "fit", "mono", volume=value)
            self.assertFalse(dest.exists())
            run.assert_not_called()

    def test_never_overwrites(self):
        with tempfile.TemporaryDirectory() as directory, patch("dy_media._run") as run:
            folder = Path(directory)
            existing = folder / "old.mp4"
            existing.write_bytes(b"keep me")
            with self.assertRaises(ValueError):
                dy_media.make_demo(folder)
            with self.assertRaises(ValueError):
                dy_media.render(existing, existing, "fit", "warm")
            self.assertEqual(existing.read_bytes(), b"keep me")
            run.assert_not_called()


class RenderTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.exe = dy_media.get_ffmpeg()
        except ValueError as exc:
            raise unittest.SkipTest(str(exc)) from exc
        temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(temp.cleanup)
        cls.folder = Path(temp.name)
        cls.source, cls.music = dy_media.make_demo(cls.folder / "素材 demo")

    def _ff(self, *args):
        return subprocess.run([self.exe, "-hide_banner", "-nostdin", "-n", *map(str, args)],
                              capture_output=True, check=True, timeout=30)

    def _check_video(self, path, *, audio):
        log = self._ff("-i", path, "-map", "0:v:0", "-c", "copy", "-f", "null", "-").stderr
        self.assertIn(b"Video: h264", log)
        self.assertIn(b"720x1280", log)
        self.assertIn(b"yuv420p", log)
        self.assertIn(b"Duration: 00:00:03.00", log)
        self.assertIn(b"dy_media synthetic demo", log)
        self.assertEqual(b"Audio: aac" in log, audio)

    def _audio_peak(self, path, hz):
        # Check the last second, after the original 1.5-second music bed has looped.
        raw = self._ff("-i", path, "-ss", "2", "-t", "0.5", "-map", "0:a:0",
                       "-ac", "1", "-ar", "8000", "-f", "s16le", "-").stdout
        samples = array("h", raw)
        if sys.byteorder == "big":
            samples.byteswap()
        self.assertEqual(len(samples), 4000)
        return abs(sum(x * sin(2*pi*i*hz/8000) for i, x in enumerate(samples))) / len(samples)

    def test_unmixed_keeps_aac_packets(self):
        result = self.folder / "new" / "full.mp4"
        dy_media.render(self.source, result, "portrait", "original")
        self._check_video(result, audio=True)
        def packets(path):
            return self._ff("-i", path, "-map", "0:a:0", "-c", "copy", "-f", "adts", "-").stdout
        self.assertEqual(packets(result), packets(self.source))

    def test_mix_keeps_voice_and_music(self):
        result = self.folder / "合成 测试.mp4"
        dy_media.render(self.source, result, "fit", "warm", self.music)
        self._check_video(result, audio=True)
        self.assertGreater(self._audio_peak(result, 220), 1000)
        self.assertGreater(self._audio_peak(result, 440), 150)

    def test_silent_source_with_and_without_music(self):
        silent = self.folder / "silent.mp4"
        self._ff("-i", self.source, "-map", "0:v:0", "-c", "copy", silent)
        for look, music in (("mono", None), ("cool", self.music)):
            with self.subTest(look=look):
                output = self.folder / (look + ".mp4")
                dy_media.render(silent, output, "magazine", look, music)
                self._check_video(output, audio=music is not None)
                if music:
                    self.assertGreater(self._audio_peak(output, 440), 150)

    def test_bad_source_leaves_no_output(self):
        dest = self.folder / "bad.mp4"
        with self.assertRaises(ValueError):
            dy_media.render(self.music, dest, "portrait", "cool")
        self.assertFalse(dest.exists())


if __name__ == "__main__":
    unittest.main()
