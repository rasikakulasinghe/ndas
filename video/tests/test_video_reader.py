"""
video/tests/test_video_reader.py -- extract_video_metadata() on real files

The other video tests replace this function. These make small videos with the
ffmpeg program from imageio-ffmpeg and read them back, with no system ffprobe.
"""
import subprocess
import tempfile
from pathlib import Path
from unittest import mock

from django.test import SimpleTestCase
from imageio_ffmpeg import get_ffmpeg_exe

from ndas.custom_codes.custom_methods import extract_video_metadata


class VideoReaderTest(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        folder = tempfile.TemporaryDirectory(prefix='ndas_video_')
        cls.addClassCleanup(folder.cleanup)
        cls.folder = Path(folder.name)
        cls.ffmpeg('-f', 'lavfi', '-i', 'testsrc=size=640x360:rate=25:duration=3.96',
                   '-c:v', 'libx264', '-preset', 'ultrafast', '-pix_fmt', 'yuv420p', 'plain.mp4')

    @classmethod
    def ffmpeg(cls, *arguments):
        *arguments, name = arguments
        subprocess.run([get_ffmpeg_exe(), '-y', '-v', 'error', *arguments, str(cls.folder / name)],
                       check=True, timeout=60)

    def read(self, name):
        real_run = subprocess.run

        def run(command, *args, **kwargs):
            if command[0] == 'ffprobe':
                raise FileNotFoundError('ffprobe')
            return real_run(command, *args, **kwargs)

        with mock.patch('subprocess.run', run):
            return extract_video_metadata(str(self.folder / name))

    def test_length_is_cut_to_whole_seconds(self):
        self.assertEqual(self.read('plain.mp4'), {
            'duration_seconds': 3, 'resolution': '640x360', 'width': 640, 'height': 360, 'fps': 25.0,
        })

    def test_size_of_a_rotated_video_is_as_shown(self):
        """Phones record upright videos sideways and add a rotation."""
        self.ffmpeg('-display_rotation', '90', '-i', str(self.folder / 'plain.mp4'), '-c', 'copy', 'turned.mp4')
        self.assertEqual(self.read('turned.mp4')['resolution'], '360x640')

    def test_unknown_length_is_empty_not_zero(self):
        self.ffmpeg('-f', 'lavfi', '-i', 'testsrc=size=320x240:rate=25:duration=1',
                    '-c:v', 'libvpx', '-live', '1', 'live.webm')
        metadata = self.read('live.webm')
        self.assertIsNone(metadata['duration_seconds'])
        self.assertEqual(metadata['resolution'], '320x240')

    def test_unreadable_files_give_nothing(self):
        (self.folder / 'text.mp4').write_bytes(b'not a video' * 50)
        (self.folder / 'cut.mp4').write_bytes((self.folder / 'plain.mp4').read_bytes()[:4000])
        self.ffmpeg('-f', 'lavfi', '-i', 'sine=d=1', '-c:a', 'aac', 'sound.mp4')
        for name in ('text.mp4', 'cut.mp4', 'sound.mp4', 'missing.mp4'):
            with self.subTest(file=name):
                self.assertIsNone(self.read(name))
