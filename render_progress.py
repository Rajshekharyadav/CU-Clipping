"""Read FFmpeg's machine-readable progress without blocking on stderr."""
import math
import subprocess
import tempfile


def render(command, duration, cwd, update):
    """Run an encoder and report rendered fraction; completion is confirmed by the caller."""
    with tempfile.TemporaryFile(mode='w+t', encoding='utf-8', errors='replace') as errors:
        process = subprocess.Popen(command[:-1] + ['-progress', 'pipe:1', '-nostats', command[-1]],
                                   stdout=subprocess.PIPE, stderr=errors, text=True,
                                   encoding='utf-8', errors='replace', cwd=str(cwd), bufsize=1)
        try:
            for line in process.stdout:
                key, separator, value = line.strip().partition('=')
                if separator and key == 'out_time_us':
                    try:
                        seconds = int(value) / 1_000_000
                        if math.isfinite(seconds) and duration > 0:
                            update(max(0.0, min(.99, seconds / duration)))
                    except ValueError:
                        pass
            code = process.wait()
        finally:
            process.stdout.close()
            if process.poll() is None:
                process.kill()
                process.wait()
        errors.seek(0)
        return subprocess.CompletedProcess(command, code, stderr=errors.read())
