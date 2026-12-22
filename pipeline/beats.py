"""Beat times of the song in a video (numpy + ffmpeg only). Used to put hidden legs on the beat."""
from __future__ import annotations
import subprocess
from pathlib import Path
import numpy as np

SR = 22050
HOP = 512


def _audio(video: Path) -> np.ndarray:
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", str(video), "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "-"],
                           capture_output=True, timeout=120)
        return np.frombuffer(r.stdout, np.float32)
    except Exception:
        return np.zeros(0, np.float32)


def beat_times(video: Path) -> tuple[np.ndarray, float, float]:
    """(beat times in s, bpm, strength 0..1). Empty when there is no usable rhythm.
    Onset envelope = spectral flux with the low band (kick / bass) counted double; tempo from its
    autocorrelation (weighted towards 110 bpm); beats by dynamic programming (Ellis 2007)."""
    x = _audio(video)
    if len(x) < SR * 3 or np.abs(x).max() < 1e-3:
        return np.zeros(0), 0.0, 0.0
    n = 2048
    fr = np.lib.stride_tricks.sliding_window_view(x, n)[::HOP] * np.hanning(n).astype(np.float32)
    S = np.log1p(100 * np.abs(np.fft.rfft(fr, axis=1)))
    f = np.fft.rfftfreq(n, 1 / SR)
    D = np.maximum(np.diff(S, axis=0, prepend=S[:1]), 0)
    env = D[:, f < 8000].mean(1) + 2 * D[:, (f > 30) & (f < 160)].mean(1)
    k = int(0.4 * SR / HOP)
    env = np.maximum(env - np.convolve(np.pad(env, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), "valid"), 0)
    env /= env.std() + 1e-9
    fps = SR / HOP
    ac = np.correlate(env, env, "full")[len(env) - 1:]
    ac = ac / (ac[0] + 1e-9)
    lags = np.arange(int(fps * 60 / 180), int(fps * 60 / 70) + 1)
    w = np.exp(-0.5 * (np.log2(60 * fps / lags / 110) / 0.7) ** 2)
    sc = (ac[lags] + 0.5 * ac[np.minimum(2 * lags, len(ac) - 1)]) * w
    P = int(lags[sc.argmax()]); strength = float(np.clip(ac[P], 0, 1))
    C = env.copy(); prev = -np.ones(len(env), int)
    rng = np.arange(-int(round(2 * P)), -int(round(P / 2)) + 1)
    pen = -100 * np.log(-rng / P) ** 2
    for t in range(len(env)):
        c = t + rng; ok = c >= 0
        if ok.any():
            v = C[c[ok]] + pen[ok]; j = v.argmax(); C[t] = env[t] + v[j]; prev[t] = c[ok][j]
    t = int(len(env) - P + C[-P:].argmax()); b = []
    while t >= 0:
        b.append(t); t = prev[t]
    b = (np.array(b[::-1]) * HOP + n / 2) / SR
    return b, float(60 / np.median(np.diff(b))) if len(b) > 2 else 0.0, strength
