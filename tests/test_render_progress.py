import io
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import render_progress


class FakeEncoder:
    def __init__(self):
        self.stdout = io.StringIO('out_time_us=1000000\nout_time_us=bad\nout_time_us=4000000\nprogress=end\n')

    def wait(self):
        return 0

    def poll(self):
        return 0


class RenderProgress(unittest.TestCase):
    def test_progress_uses_rendered_time_and_caps_before_completion(self):
        updates = []
        with tempfile.TemporaryDirectory() as directory, patch('render_progress.subprocess.Popen', return_value=FakeEncoder()) as start:
            result = render_progress.render(['ffmpeg', '-i', 'input', 'output.mp4'], 4, directory, updates.append)
        self.assertEqual(updates, [.25, .99])
        self.assertEqual(result.returncode, 0)
        self.assertIn('-progress', start.call_args.args[0])

    def test_real_ffmpeg_reports_intermediate_progress(self):
        root = Path(__file__).resolve().parents[1]
        candidates = list((root / '.tools' / 'ffmpeg').glob('*/bin/ffmpeg.exe'))
        if not candidates:
            self.skipTest('Project-local FFmpeg is unavailable')
        updates = []
        with tempfile.TemporaryDirectory() as directory:
            output = Path(directory) / 'progress-test.mp4'
            result = render_progress.render([str(candidates[0]), '-y', '-v', 'error', '-re', '-i',
                str(root / 'docs' / 'demo.mp4'), '-t', '3', '-an', '-c:v', 'mpeg4', str(output)],
                3, directory, updates.append)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertTrue(output.is_file())
        self.assertTrue(any(0 < value < .99 for value in updates), updates)


if __name__ == '__main__':
    unittest.main()
