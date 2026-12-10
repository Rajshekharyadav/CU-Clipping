"""On-screen action cues from a low-resolution look at a candidate window.

motion  - optical flow (Farneback), 90th percentile magnitude: cars, people, camera moving fast
flash   - sudden brightness / fire-orange jumps: explosions, muzzle flashes, impacts
strobe  - red <-> blue alternation: police lights
cuts    - hard scene cuts per second (editing / camera swaps)
Everything is a heuristic, scaled 0..1, meant to RANK candidates, not to label them. Never claims 'police chase' on its own.
"""
import subprocess
import numpy as np
import cv2

W, H, FPS = 160, 90, 6


def analyze(path, start, dur):
    cmd = ['ffmpeg', '-v', 'error', '-ss', f'{max(0, start):.2f}', '-t', f'{dur:.2f}', '-i', str(path), '-an',
           '-vf', f'fps={FPS},scale={W}:{H}', '-pix_fmt', 'rgb24', '-f', 'rawvideo', 'pipe:1']
    size = W * H * 3
    process = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=size * 2)
    lum, orange, red, blue, flows = [], [], [], [], []
    previous = None; cuts = 0
    try:
        while True:
            raw = process.stdout.read(size)
            while raw and len(raw) < size:
                part = process.stdout.read(size - len(raw))
                if not part: break
                raw += part
            if len(raw) != size: break
            frame = np.frombuffer(raw, np.uint8).reshape(H, W, 3)
            gray = frame.mean(axis=2).astype(np.uint8)
            if previous is not None:
                if float(np.mean(cv2.absdiff(gray, previous))) > 38:
                    cuts += 1
                else:
                    f = cv2.calcOpticalFlowFarneback(previous, gray, None, .5, 2, 9, 2, 5, 1.1, 0)
                    flows.append(float(np.percentile(np.hypot(f[..., 0], f[..., 1]), 90)))
            previous = gray; lum.append(float(gray.mean()))
            r, g, b = frame[..., 0], frame[..., 1], frame[..., 2]
            orange.append(float(((r > 200) & (g > 90) & (g < 190) & (b < 90)).mean()))
            red.append(float(((r > 170) & (g < 90) & (b < 90)).mean()))
            blue.append(float(((b > 170) & (r < 90) & (g < 140)).mean()))
        process.wait()
    finally:
        if process.poll() is None: process.kill(); process.wait()
        process.stdout.close()
    n = len(lum)
    if n < 4:
        return {'motion': 0.0, 'flash': 0.0, 'strobe': 0.0, 'cuts': 0.0}
    motion = float(np.mean(flows)) if flows else 0.0
    # flash: luminance jump up (>= 18 levels in one step) followed by a drop = a short bright burst, not a cut
    d = np.diff(lum)
    flash_events = int(np.sum((d[:-1] > 28) & (d[1:] < -10)))
    flash_events += int(np.sum(np.diff(orange) > 0.08))
    diff = np.asarray(red) - np.asarray(blue)
    sign = np.where(diff > 0.004, 1, np.where(diff < -0.004, -1, 0))
    nz = sign[sign != 0]
    alternations = int(np.sum(nz[1:] != nz[:-1])) if len(nz) > 1 else 0
    secs = n / FPS
    return {
        'motion': float(min(1.0, motion / 8.0)),                 # ~8 px/frame at 160x90 = very fast action
        'flash': float(min(1.0, flash_events / max(secs / 6.0, 1.0) / 3.0)),
        'strobe': float(min(1.0, alternations / max(secs, 1.0) / 1.5)),
        'cuts': float(min(1.0, cuts / max(secs / 4.0, 1.0))),
    }
