"""Step 2: clean tracked pose and choose the emote segment.

- fills tracking gaps, fixes MediaPipe left/right swaps
- repairs fast turns/spins that the tracker cannot follow
- picks the segment (manual start or the most active window), max 9.9 s
- loop-blends the end back to the start, smooths, computes side-to-side root motion

Output (npz) holds only the chosen segment, already in Blender space
(character faces +Y, its left is -X, up is +Z).
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

import os

import numpy as np
from scipy.signal import savgol_filter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from config import RIGS, FPS, MAX_DURATION, load_settings, write_json  # noqa: E402

PAIRS = [(1, 4), (2, 5), (3, 6), (7, 8), (9, 10), (11, 12), (13, 14), (15, 16), (17, 18), (19, 20),
         (21, 22), (23, 24), (25, 26), (27, 28), (29, 30), (31, 32)]
SWAP = np.arange(33)
for a, b in PAIRS:
    SWAP[a], SWAP[b] = b, a

LIMBS = [13, 14, 15, 16, 25, 26, 27, 28]  # elbows, wrists, knees, ankles
TORSO_LEN_RIG = 1.76                        # hip joint -> shoulder height on the R15 rig (studs)


def wrap(a):
    return (a + np.pi) % (2 * np.pi) - np.pi


def fill_gaps(arr: np.ndarray, valid: np.ndarray) -> np.ndarray:
    out = arr.copy()
    t = np.arange(len(valid))
    if valid.all():
        return out
    flat = out.reshape(len(valid), -1)
    for j in range(flat.shape[1]):
        flat[~valid, j] = np.interp(t[~valid], t[valid], flat[valid, j])
    return flat.reshape(arr.shape)


def to_blender(world: np.ndarray) -> np.ndarray:
    # MediaPipe world: x right (image), y down, z away from camera
    return np.stack([-world[..., 0], -world[..., 2], -world[..., 1]], axis=-1)


LOOP_REFINE = os.environ.get("ORNA_LOOP_REFINE", "1") == "1"
SWAY_SPLIT = os.environ.get("ORNA_SWAY_SPLIT", "1") == "1"
ROOTX_MAX = float(os.environ.get("ORNA_ROOTX_MAX", "0.55"))
LEG_SIGN_PRIOR = os.environ.get("ORNA_LEG_SIGN", "1") == "1"
SYM_LEN = os.environ.get("ORNA_SYM_LEN", "1") == "1"
DEPTH_MIRROR = os.environ.get("ORNA_DEPTH_MIRROR", "1") == "1"
FLIP_ISLANDS = os.environ.get("ORNA_FLIP_ISLANDS", "1") == "1"
SPIN_MODE = os.environ.get("ORNA_SPIN_MODE", "1") == "1"
SPIN_UPRIGHT = float(os.environ.get("ORNA_SPIN_UPRIGHT", "0.5"))
BOUNCE_GAIN = float(os.environ.get("ORNA_BOUNCE_GAIN", "1.6"))
BOUNCE_CAP = float(os.environ.get("ORNA_BOUNCE_CAP", "0.3"))
LIFT_GAIN = float(os.environ.get("ORNA_LIFT_GAIN", "1.3"))
STEP_BOB = float(os.environ.get("ORNA_STEP_BOB", "0.05"))
MICRO_LIFT = float(os.environ.get("ORNA_MICRO_LIFT", "0.0"))
KEEP_BEND = os.environ.get("ORNA_KEEP_BEND", "1") == "1"
EDGE_Y = float(os.environ.get("ORNA_EDGE_Y", "1.01"))
GROUND_FEET = os.environ.get("ORNA_GROUND_FEET", "1") == "1"
GROUND_SPEED = float(os.environ.get("ORNA_GROUND_SPEED", "0.03"))   # torso lengths / frame
GROUND_PERSP = float(os.environ.get("ORNA_GROUND_PERSP", "1.5"))
ELBOW_FIX = os.environ.get("ORNA_ELBOW_FIX", "1") == "1"
ELBOW_TWIST_MAX = float(os.environ.get("ORNA_ELBOW_TWIST_MAX", "110"))
TORSO_PIC = float(os.environ.get("ORNA_TORSO_PIC", "0.4"))
SPIN_PIVOT_OFF = float(os.environ.get("ORNA_SPIN_PIVOT_OFF", "0.15"))
SPIN_HOLD = os.environ.get("ORNA_SPIN_HOLD", "1") == "1"
SPIN_VIS_KEEP = float(os.environ.get("ORNA_SPIN_VIS_KEEP", "1.0"))
SPIN_MIN_LIFT = float(os.environ.get("ORNA_SPIN_MIN_LIFT", "0.12"))
LEG_PIC_BOUND = os.environ.get("ORNA_LEG_PIC_BOUND", "1") == "1"
SPIN_MAX_DIP = float(os.environ.get("ORNA_SPIN_MAX_DIP", "0.02"))
SPIN_RISE = float(os.environ.get("ORNA_SPIN_RISE", "0.02"))
SPIN_PIVOT_FIX = os.environ.get("ORNA_SPIN_PIVOT_FIX", "1") == "1"
SPIN_LAND_STEP = float(os.environ.get("ORNA_SPIN_LAND_STEP", "0.12"))
SPIN_LEG_GAP = float(os.environ.get("ORNA_SPIN_LEG_GAP", "0.28"))
SPIN_CATCH_PER_M = float(os.environ.get("ORNA_SPIN_CATCH_PER_M", "0"))
SPIN_HOLD_MAX = float(os.environ.get("ORNA_SPIN_HOLD_MAX", "0.15"))
DEPTH_HYST = int(os.environ.get("ORNA_DEPTH_HYST", "5"))
SPIN_STYLE = os.environ.get("ORNA_SPIN_STYLE", "paddle")
SPIN_SMALL_STYLE = os.environ.get("ORNA_SPIN_SMALL_STYLE", "steps")   # turns up to SPIN_STEPS_MAX: small steps
SPIN_STEPS_MAX = float(os.environ.get("ORNA_SPIN_STEPS_MAX", "540"))
SPIN_STEPS_DEG = float(os.environ.get("ORNA_SPIN_STEPS_DEG", "45"))     # one step per ~45 deg of turn (each foot every ~90 deg)
SPIN_STEPS_LIFT = float(os.environ.get("ORNA_SPIN_STEPS_LIFT", "0.12"))  # step height, x leg length
SPIN_STEPS_WIDTH = float(os.environ.get("ORNA_SPIN_STEPS_WIDTH", "1.1"))  # stance width, x hip width
SPIN_READ_VIS = float(os.environ.get("ORNA_SPIN_READ_VIS", "0.5"))    # feet visible enough to read steps
SPIN_READ_MOVE = float(os.environ.get("ORNA_SPIN_READ_MOVE", "4.0"))  # % torso length per frame = a moving foot
SPIN_READ = os.environ.get("ORNA_SPIN_READ", "1") == "1"
SPIN_SWIVEL = os.environ.get("ORNA_SPIN_SWIVEL", "1") == "1"
SPIN_SHUFFLE_LIFT = float(os.environ.get("ORNA_SPIN_SHUFFLE_LIFT", "0.35"))   # swivel-on-the-spot: low shuffles
SPIN_STEP_MAXROT = float(os.environ.get("ORNA_SPIN_STEP_MAXROT", "100"))   # most a planted foot may turn under the body
_ASPECT = 0.5625
SPIN_PADDLE_GAP = float(os.environ.get("ORNA_SPIN_PADDLE_GAP", "0.30"))
SPIN_PADDLE_LIFT = float(os.environ.get("ORNA_SPIN_PADDLE_LIFT", "0.05"))
SPIN_FLOOR_FIX = os.environ.get("ORNA_SPIN_FLOOR_FIX", "1") == "1"
SPIN_KEEP_VIDEO = os.environ.get("ORNA_SPIN_KEEP_VIDEO", "1") == "1"
SPIN_KEEP_MIN_S = float(os.environ.get("ORNA_SPIN_KEEP_MIN_S", "1.5"))
SPIN_STEPIFY = os.environ.get("ORNA_SPIN_STEPIFY", "1") == "1"
SPIN_STEP_LIFT = float(os.environ.get("ORNA_SPIN_STEP_LIFT", "0.18"))
SPIN_CENTER = float(os.environ.get("ORNA_SPIN_CENTER", "1"))
SPIN_CENTER_MAX = float(os.environ.get("ORNA_SPIN_CENTER_MAX", "0.45"))
SPIN_CENTER_RAMP = int(os.environ.get("ORNA_SPIN_CENTER_RAMP", "12"))
SPIN_CENTER_STEP = float(os.environ.get("ORNA_SPIN_CENTER_STEP", "0.025"))
SPIN_CENTER_MID = os.environ.get("ORNA_SPIN_CENTER_MID", "1") == "1"
SPIN_CENTER_TRAVEL = float(os.environ.get("ORNA_SPIN_CENTER_TRAVEL", "1.2"))
SPIN_ARMS_DEG = float(os.environ.get("ORNA_SPIN_ARMS_DEG", "11"))
SPIN_ARMS_MIN = float(os.environ.get("ORNA_SPIN_ARMS_MIN", "0.7"))
SPIN_ARMS_MIN_TURN = float(os.environ.get("ORNA_SPIN_ARMS_MIN_TURN", "900"))   # only long multi-turns
SPIN_STEP_CLEAR = float(os.environ.get("ORNA_SPIN_STEP_CLEAR", "0.5"))
SPIN_KNEE_OUT = float(os.environ.get("ORNA_SPIN_KNEE_OUT", "0.35"))
SPIN_CENTER_FREE = os.environ.get("ORNA_SPIN_CENTER_FREE", "0") == "1"
SPIN_STEP_DEG = float(os.environ.get("ORNA_SPIN_STEP_DEG", "120"))
SPIN_EASE = float(os.environ.get("ORNA_SPIN_EASE", "0.15"))       # 0 = video turn timing, 1 = animator easing
SPIN_TURNOUT = float(os.environ.get("ORNA_SPIN_TURNOUT", "0.25"))  # passe knee opens sideways
SPIN_LEAN = float(os.environ.get("ORNA_SPIN_LEAN", "8"))         # deg, slight lean while turning
SPIN_PREP = float(os.environ.get("ORNA_SPIN_PREP", "0.06"))      # x leg, knee-bend before the turn
SPIN_SOFT = float(os.environ.get("ORNA_SPIN_SOFT", "0.0"))      # x leg, soft knees while turning
SPIN_PASSE = float(os.environ.get("ORNA_SPIN_PASSE", "0.28"))    # x leg, free foot height (passe)
SPIN_NARROW = float(os.environ.get("ORNA_SPIN_NARROW", "0.75"))   # feet this close under the hips (x hip width)
SPIN_LIFT = float(os.environ.get("ORNA_SPIN_LIFT", "0.10"))      # x leg length
TURN_MODE_MIN = float(os.environ.get("ORNA_TURN_MODE_MIN", "150"))
SPIN_MASK = None
SPIN_SUP = None      # pivot foot (27/28) per frame during turns, 0 elsewhere
SYM_SEEN = os.environ.get("ORNA_SYM_SEEN", "1") == "1"
SYM_SEEN_ARMS = os.environ.get("ORNA_SYM_SEEN_ARMS", "1") == "1"
SYM_ARMS = os.environ.get("ORNA_SYM_ARMS", "1") == "1"
SYM_CAP = float(os.environ.get("ORNA_SYM_CAP", "1.1"))
# typical limb / torso(shoulder-hip) length ratios for adults (generous upper bounds use SYM_CAP ~1.1)
CAP_RATIO = {(11, 13): 0.62, (13, 15): 0.56, (23, 25): 0.88, (25, 27): 0.88}
LIMB_CHAINS = [(11, 13), (13, 15), (12, 14), (14, 16), (23, 25), (25, 27), (24, 26), (26, 28)]


HEAD_PIC = float(os.environ.get("ORNA_HEAD_PIC", "0"))     # share of the picture's head tilt/lean to use


def anchor_head(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int) -> dict:
    """Head tilt and sideways lean as the camera sees them. MediaPipe's 3D head kept only 35-45 % of the
    tilt in some videos (measured against the picture), so the rig's head stood stiffly upright while the
    dancer's head swayed. Like the limbs, the on-screen (x, z) part comes from the picture: the head
    points turn about the neck so the neck->ears line leans as in the video, then about the head centre
    so the ear line tilts as in the video. Only where both ears are seen and the face is not in profile."""
    n = len(W)
    if HEAD_PIC <= 0 or n < 5:
        return {}
    px = np.stack([-I[..., 0] * Wd, -I[..., 1] * Hd], axis=-1)         # picture in blender's (x, z) frame
    neckP = (px[:, 11] + px[:, 12]) / 2; earP = (px[:, 7] + px[:, 8]) / 2
    neckW = (W[:, 11] + W[:, 12]) / 2; earW = (W[:, 7] + W[:, 8]) / 2
    def ang(v): return np.arctan2(v[..., 0], v[..., 1])
    lean_d = ang(earP - neckP) - ang((earW - neckW)[:, [0, 2]])
    eP = px[:, 8] - px[:, 7]; eW = (W[:, 8] - W[:, 7])[:, [0, 2]]
    roll_d = np.arctan2(eP[:, 1], np.abs(eP[:, 0]) + 1e-6) * np.sign(eP[:, 0] + 1e-9) - \
             np.arctan2(eW[:, 1], np.abs(eW[:, 0]) + 1e-6) * np.sign(eW[:, 0] + 1e-9)
    lean_d = (lean_d + np.pi) % (2 * np.pi) - np.pi; roll_d = (roll_d + np.pi) % (2 * np.pi) - np.pi
    ew = np.linalg.norm(eP, axis=1); sw = np.linalg.norm(px[:, 12] - px[:, 11], axis=1)
    ok = (np.minimum(I[:, 7, 3], I[:, 8, 3]) > 0.5) & (ew > 0.25 * np.maximum(sw, 1e-6))
    w = ok.astype(float)
    w = np.convolve(np.pad(w, 3, mode="edge"), np.ones(7) / 7, mode="valid")
    def sm(x):
        k = np.exp(-0.5 * (np.arange(-4, 5) / 1.5) ** 2); k /= k.sum()
        return np.convolve(np.pad(x, 4, mode="edge"), k, mode="valid")
    lim = math.radians(25)
    lean_d = sm(np.clip(np.where(ok, lean_d, 0.0), -lim, lim)) * w * HEAD_PIC
    roll_d = sm(np.clip(np.where(ok, roll_d, 0.0), -lim, lim)) * w * HEAD_PIC
    head = list(range(0, 11))
    def rot_y(pts, c, a):                    # turn in the camera plane (x, z) about point c
        x = pts[..., 0] - c[:, None, 0]; z = pts[..., 2] - c[:, None, 2]
        ca, sa = np.cos(a)[:, None], np.sin(a)[:, None]
        pts[..., 0] = c[:, None, 0] + ca * x + sa * z
        pts[..., 2] = c[:, None, 2] - sa * x + ca * z
    H = W[:, head].copy()
    rot_y(H, neckW, lean_d)
    rot_y(H, (H[:, 7] + H[:, 8]) / 2, roll_d)
    W[:, head] = H
    return {"kepala_dikoreksi_persen": round(float(100 * ok.mean()), 0),
            "kepala_koreksi_rata_deg": round(float(np.degrees(np.abs(lean_d) + np.abs(roll_d)).mean()), 1)}


def anchor_limbs(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int, depth_keep: float = 0.6) -> None:
    """Make arms/legs match the video silhouette: the front-view (x, z) direction of every limb bone
    comes from the 2D image landmarks, the bone keeps its length, and only the remaining length goes
    into depth (its sign from MediaPipe's 3D guess, damped by depth_keep)."""
    n = len(W)
    px = np.stack([I[..., 0] * Wd, I[..., 1] * Hd], axis=-1)            # pixels
    def L3(a, b): return np.linalg.norm(W[:, a] - W[:, b], axis=-1)
    def L2(a, b): return np.linalg.norm(px[:, a] - px[:, b], axis=-1)
    # metres per pixel: torso + shoulder span (least foreshortened parts), rolling median
    r = (L3(11, 23) + L3(12, 24) + L3(11, 12)) / np.maximum(L2(11, 23) + L2(12, 24) + L2(11, 12), 1.0)
    k = 15
    rp = np.pad(r, k, mode="edge")
    m_per_px = np.array([np.median(rp[i:i + 2 * k + 1]) for i in range(n)])
    # torso box in the picture (for the 'hand in front of the body' rule)
    shx = np.stack([px[:, 11, 0], px[:, 12, 0], px[:, 23, 0], px[:, 24, 0]], 1)
    tx0, tx1 = shx.min(1), shx.max(1)
    ty0 = np.minimum(px[:, 11, 1], px[:, 12, 1]); ty1 = np.maximum(px[:, 23, 1], px[:, 24, 1])
    # one length per bone pair (left = right): MediaPipe's 3D guess is lopsided (right thigh ~15 % short,
    # right upper arm long) while the picture shows equal limbs. Never shorter than what the picture shows
    # at its longest (a bone can look shorter than it is, never longer).
    def planar_len(a, b):
        return np.linalg.norm(px[:, b] - px[:, a], axis=-1) * m_per_px
    pair = {(11, 13): (12, 14), (13, 15): (14, 16), (23, 25): (24, 26), (25, 27): (26, 28)}
    pair.update({v: k for k, v in list(pair.items())})
    blen, Lmp = {}, {}
    for a, b in LIMB_CHAINS:
        a2, b2 = pair[(a, b)]
        L = np.median(L3(a, b))
        if SYM_LEN and (SYM_ARMS or a >= 23):
            L = 0.5 * (np.median(L3(a, b)) + np.median(L3(a2, b2)))
            seen = np.percentile(np.concatenate([planar_len(a, b), planar_len(a2, b2)]), 95)
            if SYM_SEEN and (SYM_SEEN_ARMS or a >= 23):
                L = max(L, float(seen))
            if SYM_CAP > 0:
                # anatomical ceiling vs. the torso (the picture can over-measure a limb that comes
                # closer to the camera or when the torso is leaning, which shrinks the scale)
                torso = 0.5 * (np.median(L3(11, 23)) + np.median(L3(12, 24)))
                L = min(L, SYM_CAP * CAP_RATIO[(min(a, a2), min(b, b2))] * torso)
        blen[(a, b)] = L
        Lmp[(a, b)] = np.median(L3(a, b))
    for a, b in LIMB_CHAINS:
        L = blen[(a, b)]                                                 # constant bone length
        d2 = px[:, b] - px[:, a]
        planar = np.stack([-d2[:, 0], -d2[:, 1]], axis=-1) * m_per_px[:, None]   # blender (x, z)
        pl = np.linalg.norm(planar, axis=-1)
        over = pl > L
        planar[over] *= (L / pl[over])[:, None]
        pl = np.minimum(pl, L)
        # depth = what the picture's shortening says (arm towards / away from the camera). Its sign comes
        # from MediaPipe's 3D guess; the amount is kept in full when that guess is clear, less when it is
        # a coin toss (+y = towards the camera = in front of a dancer who faces it)
        mp_dy = W[:, b, 1] - W[:, a, 1]
        conf = np.clip(np.abs(mp_dy) / max(Lmp[(a, b)], 1e-6), 0.0, 1.0)   # in MediaPipe's own scale
        sign = np.sign(mp_dy); sign[sign == 0] = 1
        if a in (11, 12, 13, 14):
            # a hand/elbow seen over the body must be in front of it (or clearly behind): front wins
            # unless MediaPipe is sure it is behind
            inside = (px[:, b, 0] > tx0 - 0.05 * (tx1 - tx0)) & (px[:, b, 0] < tx1 + 0.05 * (tx1 - tx0)) & \
                     (px[:, b, 1] > ty0) & (px[:, b, 1] < ty1)
            sign = np.where(inside & (sign < 0) & (conf < 0.5), 1.0, sign)
        if a in (23, 24) and LEG_SIGN_PRIOR:
            # a bending knee comes forward: unsure thigh depth -> knee in front of the hip
            sign = np.where(conf < 0.5, 1.0, sign)
        if a in (25, 26) and LEG_SIGN_PRIOR:
            # ...and the shin goes back down to the ankle
            sign = np.where(conf < 0.5, -1.0, sign)
        keep = np.minimum(1.0, 0.6 + 0.4 * conf / 0.25) * depth_keep
        if a in (23, 24, 25, 26) and LEG_SIGN_PRIOR:
            keep = np.maximum(keep, 0.9 * depth_keep)     # the sign is anatomical, so the amount can stay
        dep = np.sqrt(np.maximum(L * L - pl * pl, 0.0)) * keep
        if DEPTH_HYST > 1 and n > 2 * DEPTH_HYST:
            # front/back flips that last only a few frames are MediaPipe flicker (the picture didn't
            # change): the limb swung 15-35 deg toward/away from the camera and back
            sg = sign.copy(); i0 = 0
            while i0 < n:
                e0 = i0
                while e0 + 1 < n and sg[e0 + 1] == sg[i0]:
                    e0 += 1
                if e0 - i0 + 1 < DEPTH_HYST and i0 > 0 and dep[i0:e0 + 1].max() > 0.3 * L:
                    sign[i0:e0 + 1] = sign[i0 - 1]
                i0 = e0 + 1
            sd = sign * dep
            sd = np.convolve(np.pad(sd, 1, mode="edge"), np.ones(3) / 3, mode="valid")
            sign = np.where(sd >= 0, 1.0, -1.0); dep = np.abs(sd)
        vec = np.stack([planar[:, 0], sign * dep, planar[:, 1]], axis=-1)
        vec *= (L / np.maximum(np.linalg.norm(vec, axis=-1), 1e-9))[:, None]
        delta = W[:, a] + vec - W[:, b]
        # move the bone end and everything below it (wrist/hand, ankle/foot)
        below = {13: [13, 15, 17, 19, 21], 15: [15, 17, 19, 21], 14: [14, 16, 18, 20, 22], 16: [16, 18, 20, 22],
                 25: [25, 27, 29, 31], 27: [27, 29, 31], 26: [26, 28, 30, 32], 28: [28, 30, 32]}[b]
        W[:, below] += delta[:, None, :]


LEGS = {"L": (23, 25, 27, 29, 31), "R": (24, 26, 28, 30, 32)}


def _ik_knee(hip, foot, L1, L2, pole):
    """2-bone leg: knee position for hip->foot with thigh L1, shin L2, bending towards `pole`."""
    v = foot - hip; d = np.linalg.norm(v, axis=1, keepdims=True)
    d = np.clip(d, abs(L1 - L2) + 1e-3, L1 + L2 - 1e-3)
    u = v / (np.linalg.norm(v, axis=1, keepdims=True) + 1e-9)
    a = (L1 ** 2 - L2 ** 2 + d ** 2) / (2 * d)
    h = np.sqrt(np.maximum(L1 ** 2 - a ** 2, 0))
    p = pole - u * np.sum(pole * u, axis=1, keepdims=True)
    p /= np.linalg.norm(p, axis=1, keepdims=True) + 1e-9
    return hip + u * a + p * h, hip + u * d


def legs_from_view(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int, sway: float) -> dict:
    """Legs that are out of the video frame (video cut at the thighs) are only guessed by MediaPipe.
    Rebuild them so they still *move*: feet stay planted and step after the body (weight shifts),
    knees bend when the hips go down (bounce, from the hip height in the video), thighs follow the
    video while they are visible. Blended with the tracked legs by how clearly knee/ankle are seen."""
    n = len(W); up = np.array([0, 0, 1.0]); info = {}
    def seen(k):
        y, v = I[:, k, 1], I[:, k, 3]
        inside = np.clip((EDGE_Y - y) / 0.05, 0, 1)     # fades out only once the joint leaves the picture
        return inside * np.clip((v - 0.05) / 0.2, 0, 1)  # visibility only matters when very low (baggy pants!)
    def smooth(x, k):
        if len(x) < 3:
            return x
        k = max(1, min(k, (len(x) - 1) // 2))
        xp = np.pad(x, [(k, k)] + [(0, 0)] * (x.ndim - 1), mode="edge")
        ker = np.ones(2 * k + 1) / (2 * k + 1)
        return np.apply_along_axis(lambda c: np.convolve(c, ker, mode="valid"), 0, xp)
    # metres per pixel from the torso (as in anchor_limbs)
    px = np.stack([I[..., 0] * Wd, I[..., 1] * Hd], axis=-1)
    L3 = lambda a, b: np.linalg.norm(W[:, a] - W[:, b], axis=-1)
    L2p = lambda a, b: np.linalg.norm(px[:, a] - px[:, b], axis=-1)
    mpp = np.median((L3(11, 23) + L3(12, 24) + L3(11, 12)) / np.maximum(L2p(11, 23) + L2p(12, 24) + L2p(11, 12), 1.0))
    hip_px = (px[:, 23] + px[:, 24]) / 2
    # vertical bounce of the hips in the video (metres, up = +), standing = high percentile
    hz = smooth(-(hip_px[:, 1] - np.median(hip_px[:, 1])) * mpp, 2)
    # walking towards / away from the camera also moves the hips up/down in the picture: keep only the
    # quick up-down of the dance (bounce), not the slow drift (~1.2 s high-pass)
    hz = hz - smooth(hz, 18)
    drop = np.clip(np.percentile(hz, 90) - hz, 0, None)
    # sideways travel of the hips (same direction/scale as the rig's root motion)
    hx = smooth(-(hip_px[:, 0] - np.median(hip_px[:, 0])) * mpp * sway, 2)
    hipv = W[:, 24] - W[:, 23]
    hw = np.linalg.norm(hipv, axis=1, keepdims=True) + 1e-9
    side_ax = hipv / hw
    f = np.cross(up, hipv); f /= np.linalg.norm(f, axis=1, keepdims=True) + 1e-9
    confs = []
    for side, (hp, kn, an, he, to) in LEGS.items():
        conf = np.minimum(seen(kn), np.maximum(seen(an), 0.3 * seen(kn)))   # feet out of frame = guessed legs
        conf = smooth(conf, 15)
        confs.append(conf)
        info[side] = round(float(conf.mean()), 2)
        if conf.min() > 0.95:
            continue
        L1 = float(np.median(L3(hp, kn))); L2 = float(np.median(L3(kn, an)))
        sgn = 1 if side == "R" else -1
        # planted feet: the foot follows the hip with a lag (steps after the body), never more than a step
        hip_w = np.stack([hx, np.zeros(n), np.zeros(n)], 1)            # hip position in "world" (sideways)
        foot_w = smooth(hip_w, 10)                                       # ~0.35 s lag = weight shift / step
        rel = foot_w - hip_w
        rel = np.clip(rel, -0.18, 0.18)
        stance = sgn * 0.12 * hw[:, 0]                                   # feet slightly wider than the hips
        leg = L1 + L2
        foot = (W[:, hp] + side_ax * stance[:, None]
                + np.stack([rel[:, 0], np.zeros(n), np.zeros(n)], 1)
                + f * 0.03 - up * (leg * 0.985 - drop[:, None]))
        foot[:, 2] = np.minimum(foot[:, 2], W[:, hp, 2] - 0.35 * leg)   # never fold completely
        # a foot at the bottom edge of the picture is still seen sideways: its stance width (a wide squat!)
        # comes from the picture, not from the narrow default
        ay, ax = I[:, an, 1], I[:, an, 0]
        wp = np.clip((1.06 - ay) / 0.05, 0, 1) * ((ax > 0.02) & (ax < 0.98)) * (I[:, an, 3] > 0.2)
        wp = smooth(wp.astype(float), 3)
        x_pic = W[:, hp, 0] - (px[:, an, 0] - px[:, hp, 0]) * mpp
        foot[:, 0] = foot[:, 0] * (1 - wp) + x_pic * wp
        pole = f + side_ax * sgn * 0.25                                  # knees forward, a little outward
        knee, ank = _ik_knee(W[:, hp], foot, L1, L2, pole)
        # thighs: follow the video while the knee is visible
        ks = smooth(seen(kn), 6)[:, None]
        tk = W[:, kn] - W[:, hp]; tk /= np.linalg.norm(tk, axis=1, keepdims=True) + 1e-9
        knee_vid = W[:, hp] + tk * L1
        knee2 = knee * (1 - ks * 0.7) + knee_vid * (ks * 0.7)
        sh = ank - knee2; sh /= np.linalg.norm(sh, axis=1, keepdims=True) + 1e-9
        ank2 = knee2 + sh * L2
        heel = ank2 - f * 0.05 - up * 0.05
        toe = ank2 + f * 0.15 - up * 0.07
        w = (1 - conf)[:, None]
        for idx, target in ((kn, knee2), (an, ank2), (he, heel), (to, toe)):
            W[:, idx] = W[:, idx] * (1 - w) + target * w
    info["naik_turun_cm"] = round(float(drop.std() * 100), 1)
    # Roblox legs are short for the body: exaggerate the bounce a little so it reads like the video
    legs_len = float(np.median(L3(23, 25) + L3(25, 27)))
    # (only where the legs are guessed: visible legs already bend like the dancer's)
    hidden = 1.0 - np.minimum(*confs) if confs else np.ones(n)
    # creator emotes bounce ~2x more than our copy of the video (hip dip per step 0.08 vs 0.03-0.04 leg,
    # measured on 263 emotes): animators exaggerate the knee bounce, and short Roblox legs hide it
    # how tall the dancer stands in the picture (hips above the lower foot, vs her tallest): a deep knee
    # bend in MediaPipe's 3D under a skirt / baggy trousers is only believed if the picture shows it
    # per leg: hip->ankle distance in the picture vs that leg at its straightest (a sideways splay keeps
    # the distance, only a knee bend - or pointing at the camera - shortens it)
    tall = {}
    for side, (hp, kn, an, he, to) in LEGS.items():
        dd = np.linalg.norm(px[:, an] - px[:, hp], axis=1)
        ok = I[:, an, 1] < 0.98
        r = np.ones(n)
        if ok.sum() > 10:
            ref = np.percentile(dd[ok], 90)
            r = np.where(ok, np.clip(dd / max(ref, 1e-6), 0.4, 1.0), 1.0)
            # only where the leg looks straight in the picture (skirt / baggy trousers hiding a knee that
            # MediaPipe then bends at random); a knee bend you can see in the picture is kept
            u = px[:, hp] - px[:, kn]; v = px[:, an] - px[:, kn]
            k2 = np.degrees(np.arccos(np.clip((u * v).sum(1) / (np.linalg.norm(u, axis=1) * np.linalg.norm(v, axis=1) + 1e-9), -1, 1)))
            r = np.where(k2 > 155, r, 0.4)
            r = smooth(r, 3)
        tall[side] = r
    bounce_legs(W, np.minimum(drop * np.maximum(BOUNCE_GAIN, 1.0 + 0.8 * hidden), BOUNCE_CAP * legs_len), tall)
    return info


def bounce_legs(W: np.ndarray, drop: np.ndarray, tall: dict | None = None) -> None:
    """Make the body go up and down like in the video: MediaPipe's 3D is hip-centred, so the hip height
    is lost. Re-solve both legs so the hips sit `drop` lower than standing, feet keep their horizontal
    place, a lifted foot stays lifted, and the knees bend towards where they were."""
    up = np.array([0, 0, 1.0])
    rel = {s: W[:, LEGS[s][2]] - W[:, LEGS[s][0]] for s in LEGS}
    support = np.minimum(rel["L"][:, 2], rel["R"][:, 2])
    legl = float(np.median([np.linalg.norm(W[:, LEGS[s][1]] - W[:, LEGS[s][0]], axis=1).mean()
                            + np.linalg.norm(W[:, LEGS[s][2]] - W[:, LEGS[s][1]], axis=1).mean() for s in LEGS]))
    # creator emotes: the standing knee dips while the other foot steps (hip bob per step 0.08 leg)
    if STEP_BOB > 0:
        free = np.abs(rel["L"][:, 2] - rel["R"][:, 2]) / max(legl, 1e-6)
        bob = np.clip(free / 0.12, 0, 1)
        k = 3
        bob = np.convolve(np.pad(bob, k, mode="edge"), np.ones(2 * k + 1) / (2 * k + 1), mode="valid")
        drop = drop + STEP_BOB * legl * bob
    for side, (hp, kn, an, he, to) in LEGS.items():
        L1 = float(np.median(np.linalg.norm(W[:, kn] - W[:, hp], axis=1)))
        L2 = float(np.median(np.linalg.norm(W[:, an] - W[:, kn], axis=1)))
        H = 0.97 * (L1 + L2)
        lift = rel[side][:, 2] - support                       # 0 for the standing foot
        # tiny foot lifts (tracking noise / shuffles) stay on the floor, real steps go a bit higher
        thr = MICRO_LIFT * (L1 + L2)
        lift = np.where(lift < thr, lift * np.clip(lift / max(thr, 1e-6), 0, 1), lift) * LIFT_GAIN
        # keep the dancer's own knee bend (MediaPipe 3D keeps it, the picture shows it); the bounce only
        # adds depth when it is deeper - re-solving from a straight standing height straightened bent legs
        kept = support
        if tall is not None and side in tall and LEG_PIC_BOUND:
            # the leg can't be shorter (more bent) than the picture shows: the picture length is a lower
            # bound for the 3D hip->ankle distance (foreshortening only makes it look shorter)
            hor2 = rel[side][:, 0] ** 2 + rel[side][:, 1] ** 2
            need = (tall[side] * H * 0.97) ** 2 - hor2
            kept = np.minimum(support, -np.sqrt(np.maximum(need, 0.0)))
        tz = np.maximum(kept if KEEP_BEND else -1e9, -(H - drop)) + lift
        hor = rel[side].copy(); hor[:, 2] = 0
        maxh = np.sqrt(np.maximum((0.995 * (L1 + L2)) ** 2 - tz ** 2, 0))
        hn = np.linalg.norm(hor, axis=1)
        hor *= (np.minimum(hn, maxh) / np.maximum(hn, 1e-9))[:, None]
        ank = W[:, hp] + hor + up * tz[:, None]
        mid = (W[:, hp] + W[:, an]) / 2
        pole = W[:, kn] - mid
        knee, ank = _ik_knee(W[:, hp], ank, L1, L2, pole + np.array([0, 1e-3, 0]))
        delta = ank - W[:, an]
        W[:, kn] = knee
        for idx in (an, he, to):
            W[:, idx] = W[:, idx] + delta


def ground_feet(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int) -> dict:
    """Feet that stand still in the video stand on the floor. The camera usually looks a little down at
    the dancer, so a planted foot that is further away sits HIGHER in the picture; read flat, that looked
    like a lifted foot and folded the knee (rig 'running' while the dancer stood in a wide stance).
    A planted foot that is higher than the floor foot is put back on the floor and the height
    difference goes into distance from the camera; the knee is re-solved (bone lengths kept)."""
    n = len(W)
    if not GROUND_FEET or n < 9:
        return {}
    px = np.stack([I[..., 0] * Wd, I[..., 1] * Hd], axis=-1)
    torso = np.median(np.linalg.norm((px[:, 11] + px[:, 12]) / 2 - (px[:, 23] + px[:, 24]) / 2, axis=-1))
    planted = {}
    for an in (27, 28):
        v = np.linalg.norm(np.gradient(px[:, an], axis=0), axis=-1) / max(torso, 1.0)
        v = np.convolve(np.pad(v, 3, mode="edge"), np.ones(7) / 7, mode="valid")
        ok = (I[:, an, 3] > 0.5) & (I[:, an, 1] < 1.0)
        planted[an] = np.clip((GROUND_SPEED - v) / (0.5 * GROUND_SPEED), 0, 1) * ok
    up = np.array([0, 0, 1.0])
    fixed = 0
    tgt = {an: W[:, an].copy() for an in (27, 28)}
    wts = {an: np.zeros(n) for an in (27, 28)}
    for f in range(n):
        cand = [an for an in (27, 28) if planted[an][f] > 0.5]
        if not cand:
            continue
        floor = min(W[f, an, 2] for an in cand)
        for an in cand:
            hp = 23 if an == 27 else 24
            kn = an - 2
            leg = np.linalg.norm(W[f, kn] - W[f, hp]) + np.linalg.norm(W[f, an] - W[f, kn])
            dz = W[f, an, 2] - floor
            if dz < 0.04 * leg:
                continue
            t = W[f, an].copy()
            t[2] = floor
            t[1] -= GROUND_PERSP * dz                 # higher in the picture = further from the camera
            # the floor height wins over the guessed distance: keep the target within the leg's reach
            reach = 0.985 * leg
            vz = W[f, hp, 2] - floor
            hmax = np.sqrt(max(reach * reach - vz * vz, 0.0))
            hv = t[:2] - W[f, hp, :2]
            hl = float(np.linalg.norm(hv))
            if hl > hmax:
                # keep the sideways part (seen in the picture), shorten the depth part first
                dx = float(np.clip(hv[0], -hmax, hmax))
                dy = np.sign(hv[1]) * np.sqrt(max(hmax * hmax - dx * dx, 0.0))
                t[0] = W[f, hp, 0] + dx; t[1] = W[f, hp, 1] + dy
            tgt[an][f] = t
            wts[an][f] = planted[an][f]
            fixed += 1
    for an in (27, 28):
        w = np.convolve(np.pad(wts[an], 4, mode="edge"), np.ones(9) / 9, mode="valid")
        if w.max() <= 0:
            continue
        hp = 23 if an == 27 else 24
        kn = an - 2
        L1 = float(np.median(np.linalg.norm(W[:, kn] - W[:, hp], axis=1)))
        L2 = float(np.median(np.linalg.norm(W[:, an] - W[:, kn], axis=1)))
        T = W[:, an] * (1 - w[:, None]) + tgt[an] * w[:, None]
        # knee bends forward and towards where it was (sideways part from the picture)
        pole = (W[:, kn] - (W[:, hp] + W[:, an]) / 2) + np.array([0, 0.05, 0])
        knee, ank = _ik_knee(W[:, hp], T, L1, L2, pole)
        m = w > 1e-3
        delta = ank - W[:, an]
        W[m, kn] = knee[m]
        for idx in (an, an + 2, an + 4):
            W[m, idx] = W[m, idx] + delta[m]
    return {"kaki_dipijak_dibetulkan_frame": int(fixed)}


def _rot_between(a, b):
    """Rotation matrix taking unit vector a to unit vector b."""
    v = np.cross(a, b); c = float(np.dot(a, b)); sn = np.linalg.norm(v)
    if sn < 1e-8:
        return np.eye(3) if c > 0 else -np.eye(3)
    K = np.array([[0, -v[2], v[1]], [v[2], 0, -v[0]], [-v[1], v[0], 0]])
    return np.eye(3) + K + K @ K * ((1 - c) / (sn * sn))


def fix_elbow_depth(W: np.ndarray) -> int:
    """The picture gives the forearm's direction on screen, not whether it points towards or away from
    the camera. MediaPipe sometimes puts the hand BEHIND while the elbow bends forward - an elbow that
    bends backwards. The rig then had to twist the upper arm 150-190 deg (beyond the twist limit) and
    the forearm ended up pointing sideways. Where the guessed depth needs such an impossible elbow,
    the forearm's depth is mirrored to the side the elbow can actually bend to."""
    if not ELBOW_FIX:
        return 0
    fixed = 0
    n = len(W)
    for f_ in range(n):
        P = W[f_]
        sh_mid = (P[11] + P[12]) / 2; hip_mid = (P[23] + P[24]) / 2
        up = sh_mid - hip_mid; up /= np.linalg.norm(up) + 1e-9
        across = P[12] - P[11]; across -= up * across.dot(up); across /= np.linalg.norm(across) + 1e-9
        front = np.cross(up, across)
        nose = P[0] - sh_mid
        if nose.dot(front) < 0:
            front = -front
        for sh, el, wr, hand in ((11, 13, 15, (17, 19, 21)), (12, 14, 16, (18, 20, 22))):
            u = P[el] - P[sh]; fo = P[wr] - P[el]
            lu = np.linalg.norm(u); lf = np.linalg.norm(fo)
            if lu < 1e-6 or lf < 1e-6:
                continue
            ul = u / lu
            out = P[sh] - sh_mid; out -= up * out.dot(up); out /= np.linalg.norm(out) + 1e-9
            y0 = _rot_between(out, ul) @ front
            y0 -= ul * y0.dot(ul)
            if np.linalg.norm(y0) < 1e-6:
                continue
            y0 /= np.linalg.norm(y0)
            def twist(fv):
                w = fv - ul * fv.dot(ul)
                if np.linalg.norm(w) < 0.25 * lf:           # nearly straight elbow: any twist is fine
                    return 0.0
                w /= np.linalg.norm(w)
                return abs(math.degrees(math.atan2(np.cross(y0, w).dot(ul), y0.dot(w))))
            t0 = twist(fo)
            if t0 <= ELBOW_TWIST_MAX:
                continue
            f2 = fo.copy(); f2[1] = -f2[1]                  # same picture, other depth
            if twist(f2) + 20 < t0:
                delta = (P[el] + f2) - P[wr]
                W[f_, wr] += delta
                for h in hand:
                    W[f_, h] += delta
                fixed += 1
    return fixed


def anchor_torso(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int) -> dict:
    """How far the body is turned, read from the picture: MediaPipe's 3D under-turns the shoulders and
    hips (the picture shows them much narrower than the rig did -> the rig always faced the camera).
    Like the limbs: the shoulder/hip line's on-screen part comes from the picture, the rest of its
    length goes into depth (turn), with the turn's direction from MediaPipe (kept steady over time).
    Arms and legs move along with their shoulder/hip."""
    if TORSO_PIC <= 0:
        return {}
    n = len(W)
    px = np.stack([I[..., 0] * Wd, I[..., 1] * Hd], axis=-1)
    def L3(a, b): return np.linalg.norm(W[:, a] - W[:, b], axis=-1)
    def L2(a, b): return np.linalg.norm(px[:, a] - px[:, b], axis=-1)
    tor3 = 0.5 * (L3(11, 23) + L3(12, 24))
    tor2 = 0.5 * (L2(11, 23) + L2(12, 24))
    r = tor3 / np.maximum(tor2, 1.0)                       # metres per pixel from the torso sides
    k = 15
    rp = np.pad(r, k, mode="edge")
    mpp = np.array([np.median(rp[i:i + 2 * k + 1]) for i in range(n)])
    info = {}
    chains = {11: [13, 15, 17, 19, 21], 12: [14, 16, 18, 20, 22], 23: [25, 27, 29, 31], 24: [26, 28, 30, 32]}
    for a, b, nm in ((11, 12, "bahu"), (23, 24, "pinggul")):
        vis = np.minimum(I[:, a, 3], I[:, b, 3])
        L = float(np.percentile(np.concatenate([L3(a, b), L2(a, b) * mpp]), 90))
        d2 = px[:, b] - px[:, a]
        planar_x = -d2[:, 0] * mpp                          # blender x (picture x mirrored)
        v = W[:, b] - W[:, a]
        tz = v[:, 2]
        # turn direction: MediaPipe's depth sign, held when it is unsure (no flicker)
        sg = np.sign(v[:, 1]); conf = np.abs(v[:, 1]) / max(L, 1e-6)
        for i in range(1, n):
            if conf[i] < 0.15 or sg[i] == 0:
                sg[i] = sg[i - 1] if sg[i - 1] != 0 else 1.0
        if sg[0] == 0:
            sg[0] = 1.0
        px_ = np.clip(planar_x, -L, L)
        dep = sg * np.sqrt(np.maximum(L * L - px_ ** 2 - tz ** 2, 0.0))
        new = np.stack([px_, dep, tz], 1)
        # keep MediaPipe's length (rig proportions) and blend
        new *= (np.linalg.norm(v, axis=1) / np.maximum(np.linalg.norm(new, axis=1), 1e-9))[:, None]
        w = np.clip((vis - 0.4) / 0.3, 0, 1)[:, None] * TORSO_PIC
        v2 = v * (1 - w) + new * w
        mid = (W[:, a] + W[:, b]) / 2
        da = (mid - v2 / 2) - W[:, a]; db = (mid + v2 / 2) - W[:, b]
        for j, dl in ((a, da), (b, db)):
            W[:, j] += dl
            for c in chains[j]:
                W[:, c] += dl
        yaw0 = np.degrees(np.arctan2(np.abs(v[:, 1]), np.abs(v[:, 0])))
        yaw1 = np.degrees(np.arctan2(np.abs(v2[:, 1]), np.abs(v2[:, 0])))
        info[nm + "_putar_median_derajat"] = [round(float(np.median(yaw0)), 1), round(float(np.median(yaw1)), 1)]
    return info


def bridge_hidden_arms(W: np.ndarray, I: np.ndarray, vis_min: float = 0.3, max_gap: int = 20) -> int:
    """Elbows/wrists hidden behind the head, hair or body are only guessed by MediaPipe (often wrong
    side = 'broken' arm). Short hidden stretches are filled from the clear frames before and after,
    relative to the shoulder (so the body can still move)."""
    fixed = 0
    n = len(W)
    for k, sh in ((13, 11), (15, 11), (14, 12), (16, 12)):
        low = I[:, k, 3] < vis_min
        i = 0
        while i < n:
            if not low[i]:
                i += 1; continue
            j = i
            while j < n and low[j]:
                j += 1
            a, b = i - 1, j                              # clear frames around the hidden stretch
            if a >= 0 and b < n and (j - i) <= max_gap:
                for t in range(i, j):
                    u = (t - a) / (b - a)
                    W[t, k] = W[t, sh] + (W[a, k] - W[a, sh]) * (1 - u) + (W[b, k] - W[b, sh]) * u
                    I[t, k, :2] = I[t, sh, :2] + (I[a, k, :2] - I[a, sh, :2]) * (1 - u) + (I[b, k, :2] - I[b, sh, :2]) * u
                fixed += j - i
            i = j
    return fixed


def fix_flips(W: np.ndarray, I: np.ndarray) -> int:
    flips = 0
    for i in range(1, len(W)):
        e0 = np.linalg.norm(W[i] - W[i - 1], axis=1).sum()
        e1 = np.linalg.norm(W[i][SWAP] - W[i - 1], axis=1).sum()
        if e1 < 0.6 * e0:
            W[i] = W[i][SWAP]; I[i] = I[i][SWAP]; flips += 1
    return flips


def fix_depth_mirror(W: np.ndarray, I: np.ndarray) -> int:
    """The 3D tracker sometimes reverses front/back depth for a few frames while the picture clearly shows
    the dancer facing the camera (or clearly showing her back). Read as yaw, that is a fake full spin.
    A real turn has to pass through a side view, where shoulders and hips look narrow in the picture;
    so wherever the picture shows a WIDE body, its left/right order decides front vs back, and a 3D body
    that faces the other way is mirrored in depth (the picture itself does not change)."""
    if not DEPTH_MIRROR or len(W) < 10:
        return 0
    vis = np.minimum.reduce([I[:, k, 3] for k in (11, 12, 23, 24)]) > 0.5
    asp = 1.0
    sx = (I[:, 12, 0] - I[:, 11, 0]) + (I[:, 24, 0] - I[:, 23, 0])          # picture: right - left
    tor = np.hypot(((I[:, 11, 0] + I[:, 12, 0]) - (I[:, 23, 0] + I[:, 24, 0])) / 2,
                   ((I[:, 11, 1] + I[:, 12, 1]) - (I[:, 23, 1] + I[:, 24, 1])) / 2 * asp) + 1e-6
    wr = np.abs(sx) / tor
    if not vis.any():
        return 0
    ref = np.percentile(wr[vis], 90)
    wide = vis & (wr > 0.6 * ref)
    v3 = (W[:, 24] - W[:, 23]) + (W[:, 12] - W[:, 11])
    face3 = np.cross(np.array([0.0, 0.0, 1.0]), v3)[:, 1]                   # +: faces one way in depth
    s2 = -np.sign(sx)                                                        # +: picture says 'front'
    agree = np.sign(face3) * s2
    if (wide & (agree != 0)).sum() < 5:
        return 0
    # which 3D sign means 'front' for this rig/camera: the majority over wide frames
    conv = 1.0 if np.mean(agree[wide] > 0) >= 0.5 else -1.0
    bad = wide & (agree * conv < 0) & (np.abs(face3) > 0.15 * np.linalg.norm(v3[:, :2], axis=1))
    # isolated long stretches of 'bad' are more likely a real back view the majority got wrong: only fix
    # runs shorter than 1.5 s
    fixed = 0
    i = 0
    n = len(W)
    while i < n:
        if not bad[i]:
            i += 1; continue
        j = i
        while j + 1 < n and (bad[j + 1] or (j + 3 < n and bad[j + 2:j + 4].any())):
            j += 1
        if j - i + 1 <= int(1.5 * FPS):
            for k in range(i, j + 1):
                hy = (W[k, 23, 1] + W[k, 24, 1]) / 2
                W[k, :, 1] = 2 * hy - W[k, :, 1]
                fixed += 1
        i = j + 1
    return fixed


def yaw_of(P):
    v = P[..., 24, :] - P[..., 23, :]
    return np.arctan2(v[..., 1], v[..., 0])


def rotz(P, a):
    c, s = np.cos(a), np.sin(a)
    R = np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])
    return P @ R.T


def flip_islands(raw: np.ndarray, max_len: int = 15) -> np.ndarray:
    """Short runs (< 0.5 s) where the body reads about half a turn away from the frames on BOTH sides,
    which agree with each other: a momentary back-to-front misreading, not a turn. A real 360 spin in
    a few frames is impossible; unwrapped as-is, these islands became full fake spins."""
    n = len(raw)
    isl = np.zeros(n, bool)
    i = 1
    while i < n:
        if abs(wrap(raw[i] - raw[i - 1])) < np.radians(60):
            i += 1; continue
        a = i - 1
        end = None
        for j in range(i + 1, min(n, i + max_len + 1)):
            if abs(wrap(raw[j] - raw[a])) < np.radians(50):
                end = j; break
        if end is None:
            i += 1; continue
        mid = raw[i:end]
        off = np.abs(wrap(mid - raw[a]))
        if (off > np.radians(90)).mean() >= 0.5:
            isl[i:end] = True
            i = end
        else:
            i += 1
    return isl


def unwrap_yaw(W: np.ndarray, step_tol_deg: float = 35.0):
    """Continuous body yaw that never invents extra turns.

    Small frame-to-frame steps are trusted. Each run of untrusted frames (fast spin, mirrored
    reading) is bridged with the smallest rotation that agrees with the turning direction seen
    in the trusted frames around it, so a gap can add at most one turn.
    Returns (U, good) where good marks frames read reliably.
    """
    n = len(W)
    raw = yaw_of(W)
    hipw = np.linalg.norm((W[:, 24] - W[:, 23])[:, :2], axis=1)
    ok_frame = hipw > 0.05
    if FLIP_ISLANDS:
        ok_frame &= ~flip_islands(raw)
    steps = np.zeros(n)
    steps[1:] = wrap(np.diff(raw))
    trusted = np.zeros(n, bool)
    trusted[1:] = (np.abs(steps[1:]) < np.radians(step_tol_deg)) & ok_frame[1:] & ok_frame[:-1]
    good = ok_frame.copy()
    i = 1
    while i < n:
        if trusted[i]:
            i += 1
            continue
        j = i
        while j < n and not trusted[j]:
            j += 1
        a, b = i - 1, min(j, n - 1)          # trusted anchor frames around the gap
        while b < n - 1 and not ok_frame[b]:
            b += 1
        base = wrap(raw[b] - raw[a])
        span = b - a
        # expected rotation over the gap = average trusted turning speed around it
        lo, hi = max(1, a - 8), min(n, b + 9)
        tr = trusted[lo:hi]
        rate = steps[lo:hi][tr].mean() if tr.any() else 0.0
        expected = rate * span
        cands = [base + k * 2 * np.pi for k in (-1, 0, 1)]
        cands = [c for c in cands if abs(c) / max(span, 1) <= np.radians(40)] or [base]
        total = min(cands, key=lambda c: abs(c - expected))
        steps[a + 1:b + 1] = total / span if span else 0.0
        good[a + 1:b] = False
        i = b + 1
    U = raw[0] + np.cumsum(np.concatenate([[0.0], steps[1:]]))
    return U, good


def repair_turns(W: np.ndarray, depthf: np.ndarray, base_depth: float) -> list[dict]:
    """Rebuild unreadable frames inside fast turns with a clean body rotation."""
    U, good = unwrap_yaw(W)
    bad = np.flatnonzero(~good)
    info = []
    if len(bad):
        runs, a = [], bad[0]
        for i, j in zip(bad, bad[1:].tolist() + [None]):
            if j is None or j != i + 1:
                runs.append((a, i)); a = j
        for r0, r1 in runs:
            a = r0 - 1; b = r1 + 1
            if a < 0 or b >= len(W):
                continue
            ya, yb = U[a], U[b]
            L0, L1 = rotz(W[a], -yaw_of(W[a])), rotz(W[b], -yaw_of(W[b]))
            for i in range(a + 1, b):
                u = (i - a) / (b - a)
                W[i] = rotz(L0 * (1 - u) + L1 * u, ya + (yb - ya) * u)
                depthf[i] = 1.0
    # find turns: runs where the (smoothed) body yaw changes faster than 5 deg/frame
    Uf = np.interp(np.arange(len(U)), np.flatnonzero(good), U[good])
    dU = np.gradient(savgol_filter(Uf, 7, 2) if len(Uf) > 7 else Uf)
    active = np.abs(dU) > np.radians(5)
    runs, i = [], 0
    while i < len(active):
        if active[i]:
            j = i
            while j + 1 < len(active) and (active[j + 1] or (j + 4 < len(active) and active[j + 2:j + 5].any())):
                j += 1
            runs.append((i, j)); i = j + 1
        else:
            i += 1
    for r0, r1 in runs:
        r0 = max(0, r0 - 2); r1 = min(len(Uf) - 1, r1 + 2)
        deg = float(np.degrees(Uf[r1] - Uf[r0]))
        if abs(deg) > 150:
            info.append({"start_s": round(r0 / FPS, 2), "end_s": round(r1 / FPS, 2),
                         "turn_deg": int(round(deg)), "spin": bool(abs(deg) > 300)})
            depthf[r0:r1 + 1] = 1.0
    merged: list[dict] = []
    for t in info:
        if merged and t["start_s"] - merged[-1]["end_s"] < 0.3 and np.sign(t["turn_deg"]) == np.sign(merged[-1]["turn_deg"]):
            m = merged[-1]
            m["end_s"] = t["end_s"]; m["turn_deg"] += t["turn_deg"]; m["spin"] = abs(m["turn_deg"]) > 300
        else:
            merged.append(dict(t))
    for t in merged:
        if not t["spin"]:
            continue
        a = int(round(t["start_s"] * FPS)); b = min(len(W) - 1, int(round(t["end_s"] * FPS)))
        L0, L1 = rotz(W[a], -Uf[a]), rotz(W[b], -Uf[b])
        # keep what the dancer does during the spin wherever the frame reads well (a fouette's whipping
        # leg, the arms): only unreadable frames (left/right swapped, limbs collapsed, facing unknown)
        # get the in-between pose. Rebuilding every spin frame wiped out 4 s of turning choreography.
        Lv = {i: rotz(W[i], -Uf[i]) for i in range(a + 1, b)}
        med = {}
        for (p1, p2) in ((23, 25), (25, 27), (24, 26), (26, 28), (11, 13), (12, 14), (13, 15), (14, 16)):
            med[(p1, p2)] = float(np.median([np.linalg.norm(Lv[i][p2] - Lv[i][p1]) for i in Lv])) if Lv else 1.0
        wv = np.zeros(b - a + 1)
        for i in Lv:
            Lc = Lv[i]
            # only long spin sequences: in a short fast spin the 'readable' frames are mostly blur
            ok = bool(good[i]) if (SPIN_KEEP_VIDEO and (b - a) / FPS >= SPIN_KEEP_MIN_S) else False
            ok = ok and (Lc[24, 0] - Lc[23, 0]) * (Lc[12, 0] - Lc[11, 0]) > 0      # hips & shoulders agree
            for k_, m_ in med.items():
                ln = np.linalg.norm(Lc[k_[1]] - Lc[k_[0]])
                ok = ok and (0.6 * m_ < ln < 1.5 * m_)
            wv[i - a] = 1.0 if ok else 0.0
        if len(wv) > 5:
            wv = np.convolve(np.pad(wv, 2, mode="edge"), np.ones(5) / 5, mode="valid")
        for i in range(a + 1, b):
            u = (i - a) / (b - a); u = u * u * (3 - 2 * u)
            Li = L0 * (1 - u) + L1 * u
            w_ = wv[i - a]
            W[i] = rotz(Lv[i] * w_ + Li * (1 - w_), Uf[i])
        t["video_dipakai_persen"] = int(round(100 * float(np.mean(wv[1:-1])) if len(wv) > 2 else 0))
    return merged


def _SP_FREE_VIDEO_set(v: float) -> None:
    global _SP_FREE_VIDEO
    _SP_FREE_VIDEO = v


def _center_over_pivot(W: np.ndarray, a0: int, i: int, j: int, b0: int, support: int, piv_w: np.ndarray,
                       free_vid: np.ndarray | None = None) -> None:
    """A dancer turning on one foot balances over it: the standing hip comes over the pivot foot during
    the prep (a weight shift) and goes back on landing. Held where it was, the hips hung up to 0.4 m
    beside the pivot and the standing leg slanted 25 deg - the body looked like it was falling."""
    n = len(W)
    a0 = max(0, i - SPIN_CENTER_RAMP); b0 = min(n - 1, j + SPIN_CENTER_RAMP)   # slow weight shift
    hp_s = 23 if support == 27 else 24
    d = np.zeros((b0 - a0 + 1, 3)); wf = np.zeros(b0 - a0 + 1)
    for k in range(a0, b0 + 1):
        if k < i:
            w = (k - a0) / max(1, i - a0); w = w * w * (3 - 2 * w)
        elif k > j:
            w = (b0 - k) / max(1, b0 - j); w = w * w * (3 - 2 * w)
        else:
            w = 1.0
            e = min(k - i, j - k) / 4.0
            wf[k - a0] = min(1.0, e) ** 2 * (3 - 2 * min(1.0, e))
        # the body's centre (mid-hips ~ centre of mass) comes over the pivot foot: it is the turning axis,
        # so the shift is steady through the turn (the standing hip joint itself circles the axis)
        ctr = (W[k, 23, :2] + W[k, 24, :2]) / 2 if SPIN_CENTER_MID else W[k, hp_s, :2]
        off = piv_w[:2] - ctr
        nl = float(np.linalg.norm(off))
        if nl > SPIN_CENTER_MAX:
            off = off * (SPIN_CENTER_MAX / nl)
        d[k - a0, :2] = off * w * SPIN_CENTER
    legs = (25, 26, 27, 28, 29, 30, 31, 32)
    upper = [x for x in range(W.shape[1]) if x not in legs]
    # a planted foot must stay within reach of its hip (else the leg IK drags it = a slide)
    Ls = {}
    for an in (27, 28):
        hp = 23 if an == 27 else 24; kn = an - 2
        Ls[an] = (float(np.median(np.linalg.norm(W[a0:b0 + 1, kn] - W[a0:b0 + 1, hp], axis=1))),
                  float(np.median(np.linalg.norm(W[a0:b0 + 1, an] - W[a0:b0 + 1, kn], axis=1))))
    for k in range(b0 - a0 + 1):
        lo, hi = 0.0, 1.0
        for _ in range(12):
            sc = hi if lo == hi else (lo + hi) / 2
            ok = True
            for an in (27, 28):
                hp = 23 if an == 27 else 24
                wfk = wf[k] * (1.0 if SPIN_CENTER_FREE else (free_vid[a0 + k] if free_vid is not None else 0.0))
                fa = W[a0 + k, an] + (d[k] * sc * wfk if an != support else 0)
                # never further than 0.97 leg - or than it already was (a tall standing leg is ~0.98)
                lim = max(0.97 * sum(Ls[an]), float(np.linalg.norm(W[a0 + k, hp] - W[a0 + k, an])) + 1e-4)
                if np.linalg.norm(W[a0 + k, hp] + d[k] * sc - fa) > lim:
                    ok = False
            if ok:
                lo = sc
                if sc == hi:
                    break
            else:
                hi = sc
        if os.environ.get("ORNA_DEBUG_CTR") and k % 4 == 0:
            print("CTR_k", a0 + k, round(lo, 2), [round(float(np.linalg.norm(W[a0 + k, 23 if an == 27 else 24] + d[k] - W[a0 + k, an])) / sum(Ls[an]), 2) for an in (27, 28)])
        d[k] *= lo
    # gentle: limit how fast the hips shift (the speed check is < 1 stud/frame for every part)
    for k in range(1, len(d)):
        st = d[k] - d[k - 1]; sl = float(np.linalg.norm(st))
        if sl > SPIN_CENTER_STEP:
            d[k] = d[k - 1] + st * (SPIN_CENTER_STEP / sl)
    for k in range(len(d) - 2, -1, -1):
        st = d[k] - d[k + 1]; sl = float(np.linalg.norm(st))
        if sl > SPIN_CENTER_STEP:
            d[k] = d[k + 1] + st * (SPIN_CENTER_STEP / sl)
    for an in (27, 28):
        hp = 23 if an == 27 else 24; kn = an - 2
        L1, L2 = Ls[an]
        hnew = W[a0:b0 + 1, hp] + d
        if an != support and (SPIN_CENTER_FREE or free_vid is not None):
            # the free foot, in the air or only tapping during the turn, travels with the body
            # (planted before and after the turn, it stays)
            # a free leg copied from the video was placed for the old hip spot: it moves with the body;
            # a paddle foot is placed beside the pivot and stays
            wfree = wf if SPIN_CENTER_FREE else wf * (free_vid[a0:b0 + 1] if free_vid is not None else 0)
            for idx in (an, an + 2, an + 4, kn):
                W[a0:b0 + 1, idx] += d * wfree[:, None]
        pole = W[a0:b0 + 1, kn] - (W[a0:b0 + 1, hp] + W[a0:b0 + 1, an]) / 2 + np.array([0, 0.05, 0])
        knee, ank = _ik_knee(hnew, W[a0:b0 + 1, an], L1, L2, pole)
        dd = ank - W[a0:b0 + 1, an]
        W[a0:b0 + 1, kn] = knee
        for idx in (an, an + 2, an + 4):
            W[a0:b0 + 1, idx] += dd
    W[a0:b0 + 1][:, upper] += d[:, None, :]


def _read_turn_steps(I, a: int, b: int):
    """Read from the picture how the dancer turns: which foot moves when.
    Returns (kind, events): kind 'steps' (both feet step, alternately), 'pivot' (one foot stays
    put the whole turn) or None (feet not readable: hidden, blurred); events = [(ankle, s0, s1)]."""
    if I is None or b - a < 6:
        return None, []
    P = I[a:b + 1, :, :2].astype(float).copy(); P[..., 0] *= _ASPECT
    vis = I[a:b + 1, [27, 28], 3]
    if float(vis.mean()) < SPIN_READ_VIS:
        return None, []
    Pall = I[:, :, :2].astype(float).copy(); Pall[..., 0] *= _ASPECT
    tp = float(np.median(np.linalg.norm((Pall[:, 11] + Pall[:, 12]) / 2 - (Pall[:, 23] + Pall[:, 24]) / 2, axis=1)))
    ev, frac = [], {}
    for an in (27, 28):
        v = np.linalg.norm(np.diff(P[:, an], axis=0), axis=1) / max(tp, 1e-6) * 100
        v = np.convolve(np.pad(v, 1, mode="edge"), np.ones(3) / 3, mode="valid")
        mv = v > SPIN_READ_MOVE
        # close 1-2 frame gaps, drop 1-2 frame blips
        k = 0; n = len(mv)
        while k < n:
            e = k
            while e < n and mv[e] == mv[k]:
                e += 1
            if not mv[k] and 0 < k and e < n and e - k <= 2:
                mv[k:e] = True
            k = e
        k = 0
        while k < n:
            e = k
            while e < n and mv[e] == mv[k]:
                e += 1
            if mv[k]:
                if e - k >= 3:
                    ev.append((an, a + k, a + e))
                else:
                    mv[k:e] = False
            k = e
        frac[an] = float(mv.mean())
    lo, hi = min(frac.values()), max(frac.values())          # fraction of the turn each foot moves
    if hi <= 0.25:
        # both feet (almost) still: the dancer swivels round on the spot - tiny shuffles, feet low
        return "shuffle", []
    if lo <= 0.45 and hi >= 0.85:
        # one foot stays, the other circles round it the whole time: a pivot turn
        return "pivot", ev
    if not any(e[0] == 27 for e in ev) or not any(e[0] == 28 for e in ev):
        return ("pivot" if hi >= 0.6 else "shuffle"), ev
    return "steps", sorted(ev, key=lambda e: e[1])


def _tidy_steps(events: list, psi: np.ndarray, i: int, j: int, support: int) -> list:
    """Make the video's step timing physically possible:
    - one foot at a time (an overlapping second step starts when the first lands);
    - no foot stays planted while the body turns more than SPIN_STEP_MAXROT: a small extra step is put
      in (dancers shuffle there too, it is just too small or blurred to see)."""
    ev = sorted(events, key=lambda e: e[1])
    out = []
    for an, s0, s1 in ev:
        if out and out[-1][0] != an and s0 < out[-1][2]:
            s0 = out[-1][2]
        if out and out[-1][0] == an and s0 <= out[-1][2]:
            out[-1] = (an, out[-1][1], max(out[-1][2], s1)); continue
        if s1 - s0 >= 3:
            out.append((an, s0, s1))
    lim = math.radians(SPIN_STEP_MAXROT)
    for _ in range(12):
        added = False
        for an in (27, 28):
            mine = [e for e in out if e[0] == an]
            t0 = i
            for e in mine + [(an, j + 1, j + 1)]:
                if abs(psi[min(e[1], j)] - psi[t0]) > lim:
                    # first frame after t0 where the turn passes ~90 deg, in a gap of the other foot
                    tgt = psi[t0] + math.copysign(math.radians(SPIN_STEPS_DEG * 2), psi[min(e[1], j)] - psi[t0])
                    k = t0 + 1
                    while k < min(e[1], j) and abs(psi[k] - psi[t0]) < abs(tgt - psi[t0]):
                        k += 1
                    L_ = 6
                    busy = lambda a_, b_: any(o[0] != an and o[1] < b_ and a_ < o[2] for o in out)
                    k0 = k
                    while k0 + L_ <= j and busy(k0, k0 + L_):
                        k0 += 1
                    if k0 + L_ <= j and k0 < e[1]:
                        out.append((an, k0, k0 + L_)); added = True
                    break
                t0 = e[2]
            if added:
                break
        out.sort(key=lambda e: e[1])
        if not added:
            break
    return out


def _steps_ok(events: list, psi: np.ndarray, i: int, j: int) -> bool:
    """Video step timing is used only if no single step and no planted spell turns the body more than
    SPIN_STEP_MAXROT (beyond that the dancer really pivots, and a held foot crosses the legs)."""
    lim = math.radians(SPIN_STEP_MAXROT)
    for an in (27, 28):
        t0 = i
        for e in [e for e in events if e[0] == an] + [(an, j, j)]:
            if abs(psi[min(e[1], j)] - psi[t0]) > lim or abs(psi[min(e[2], j)] - psi[min(e[1], j)]) > lim:
                return False
            t0 = min(e[2], j)
    return True


def _step_turn(W: np.ndarray, a0: int, i: int, j: int, b0: int, support: int, total_deg: float,
               events: list | None = None, lift_scale: float = 1.0) -> np.ndarray:
    """How most people turn in a TikTok dance: small steps, left-right-left, while the body comes round -
    not a spin on one foot. Each foot in turn is lifted and set down again further round, the other one
    stays planted. The last step of each foot lands where the video foot lands after the turn.
    Returns the planted foot per frame (27/28) for the contact logic."""
    n = len(W)
    sup = np.zeros(n, dtype=int)
    hc = (W[:, 23] + W[:, 24]) / 2
    hv = W[:, 24, :2] - W[:, 23, :2]
    psi = np.unwrap(np.arctan2(hv[:, 1], hv[:, 0]))
    def rz(v, a):
        c, s_ = math.cos(a), math.sin(a)
        return np.array([c * v[0] - s_ * v[1], s_ * v[0] + c * v[1], v[2]])
    legs = {27: (23, 25, 29, 31), 28: (24, 26, 30, 32)}
    Ls = {an: (float(np.median(np.linalg.norm(W[a0:b0 + 1, kn] - W[a0:b0 + 1, hp], axis=1))),
               float(np.median(np.linalg.norm(W[a0:b0 + 1, an] - W[a0:b0 + 1, kn], axis=1))))
          for an, (hp, kn, _h, _t) in legs.items()}
    hipw = float(np.median(np.linalg.norm(hv[a0:b0 + 1], axis=1)))
    # foot shape (heel, toe from the ankle) and stance offset in the body frame at the turn start
    shape, stance = {}, {}
    for an, (hp, kn, he, to) in legs.items():
        shape[an] = (rz(W[i, he] - W[i, an], -psi[i]), rz(W[i, to] - W[i, an], -psi[i]))
        off = rz(W[i, an] - hc[i], -psi[i])
        side = 1.0 if an == 28 else -1.0
        if np.sign(rz(W[i, legs[an][0]] - hc[i], -psi[i])[0]) != 0:
            side = float(np.sign(rz(W[i, legs[an][0]] - hc[i], -psi[i])[0]))
        stance[an] = np.array([side * max(abs(off[0]), 0.5 * hipw * SPIN_STEPS_WIDTH), 0.0, 0.0])
    zfloor = {an: float(W[i, an, 2]) for an in legs}
    events = [(an, max(i, s0), min(j, s1)) for an, s0, s1 in (events or []) if min(j, s1) - max(i, s0) >= 2]
    first_foot = events[0][0] if events else None
    events = _tidy_steps(events, psi, i, j, support) if events else []
    if events and not _steps_ok(events, psi, i, j):
        events = []                       # the video timing would wind the legs up: even steps instead
    if not events and first_foot is not None:
        support = 27 if first_foot == 28 else 28     # the foot that moves first in the video steps first
    if not events:
        free = 28 if support == 27 else 27
        # feet not readable: even left-right steps, one per ~SPIN_STEPS_DEG
        nst = max(2, int(round(abs(total_deg) / SPIN_STEPS_DEG)))
        bnd = np.linspace(i, j, nst + 1)
        events = [(free if m % 2 == 0 else support, int(round(bnd[m])), int(round(bnd[m + 1]))) for m in range(nst)]
    if os.environ.get("ORNA_DEBUG_CTR"):
        print("STEPS_TIDY", i, j, [(e[0], e[1], e[2], round(float(np.degrees(psi[min(e[2], j)] - psi[i])))) for e in events])
    last = {an: max([q for q, e in enumerate(events) if e[0] == an], default=-1) for an in legs}
    pos = {an: W[i, an].copy() for an in legs}
    off = {an: 0.0 for an in legs}                     # foot yaw relative to the body
    path = {an: np.zeros((j - i + 1, 3)) for an in legs}
    fyaw = {an: np.zeros(j - i + 1) for an in legs}
    lift = {an: np.zeros(j - i + 1) for an in legs}
    cur = {an: None for an in legs}                    # running step: (s0, s1, start, target, off0, off1)
    for t in range(i, j + 1):
        moving = []
        for an in legs:
            if cur[an] is None:
                for q, (fa, s0, s1) in enumerate(events):
                    if fa == an and s0 == t:
                        if q == last[an]:
                            tgt = W[b0, an].copy()                   # last step: where the video foot lands
                            o1 = float(np.angle(np.exp(1j * (psi[b0] - psi[s1]))))
                        else:
                            tgt = hc[s1] + rz(stance[an], psi[s1]); tgt[2] = zfloor[an]; o1 = 0.0
                        cur[an] = (s0, s1, pos[an].copy(), tgt, off[an], o1)
            if cur[an] is not None:
                s0, s1, st0, tgt, o0, o1 = cur[an]
                u = (t - s0) / max(1, s1 - s0)
                v = float(np.clip((u - 0.1) / 0.8, 0, 1)); v = v * v * (3 - 2 * v)
                path[an][t - i] = st0 * (1 - v) + tgt * v
                fyaw[an][t - i] = psi[t] + o0 * (1 - v) + o1 * v
                lift[an][t - i] = SPIN_STEPS_LIFT * lift_scale * sum(Ls[an]) * math.sin(math.pi * u)
                moving.append(an)
                if t >= s1:
                    pos[an] = tgt; off[an] = o1; cur[an] = None
            else:
                path[an][t - i] = pos[an]
                if SPIN_SWIVEL:
                    # a planted foot swivels on its ball with the body (held still, the leg wound up)
                    fyaw[an][t - i] = psi[t] + off[an]
                else:
                    fyaw[an][t - i] = psi[i] + off[an] if t == i else fyaw[an][t - i - 1]
        sup[t] = 55 if not moving else (0 if len(moving) == 2 else (27 if moving[0] == 28 else 28))
    yaw = {an: fyaw[an][-1] for an in legs}
    psi_end = psi[j]
    # after the turn the feet stay where they landed while the body settles (landing blend)
    rng = list(range(i, b0 + 1))
    for an, (hp, kn, he, to) in legs.items():
        A = np.array([path[an][t - i] if t <= j else pos[an] for t in rng])
        Y = np.array([fyaw[an][t - i] if t <= j else yaw[an] + (psi[t] - psi_end if SPIN_SWIVEL else 0.0) for t in rng])
        Z = np.array([lift[an][t - i] if t <= j else 0.0 for t in rng])
        A[:, 2] += Z
        # forward of the body (perpendicular to the hips), knees bend that way and a little out
        fw = np.stack([-np.sin(psi[i:b0 + 1] + 0.0), np.cos(psi[i:b0 + 1]), np.zeros(len(rng))], 1)
        k0 = W[i, kn] - (W[i, hp] + W[i, an]) / 2
        if np.dot(k0[:2], fw[0, :2]) < 0:
            fw = -fw
        side = np.sign(stance[an][0])
        out_ = np.stack([np.cos(psi[i:b0 + 1]), np.sin(psi[i:b0 + 1]), np.zeros(len(rng))], 1) * side * 0.3
        knee, ank = _ik_knee(W[i:b0 + 1, hp], A, Ls[an][0], Ls[an][1], fw + out_)
        W[i:b0 + 1, kn] = knee
        W[i:b0 + 1, an] = ank
        for q, t in enumerate(rng):
            hv_, tv_ = shape[an]
            pitch = min(1.0, Z[q] / (0.5 * SPIN_STEPS_LIFT * sum(Ls[an]) + 1e-6))
            W[t, he] = ank[q] + rz(hv_, Y[q]) + np.array([0, 0, 0.04 * pitch])   # heel peels up first
            W[t, to] = ank[q] + rz(tv_, Y[q])
    sup[j + 1:b0 + 1] = 0
    return sup


def _stepify_free_foot(W: np.ndarray, i: int, j: int, an: int, total_deg: float) -> None:
    """The paddling free foot of a turn takes real steps: it rests on the floor, lifts, moves to its next
    spot and sets down - a foot gliding round the pivot just above the floor read as sliding."""
    hp = 23 if an == 27 else 24; kn = an - 2; he = an + 2; to = an + 4
    n_ = j - i + 1
    if n_ < 8:
        return
    steps = max(2, int(round(total_deg / SPIN_STEP_DEG)))   # ~3 steps per full turn
    L1 = float(np.median(np.linalg.norm(W[i:j + 1, kn] - W[i:j + 1, hp], axis=1)))
    L2 = float(np.median(np.linalg.norm(W[i:j + 1, an] - W[i:j + 1, kn], axis=1)))
    floor = float(np.median(np.minimum(W[i:j + 1, 27, 2], W[i:j + 1, 28, 2])))
    path = W[i:j + 1, an].copy()
    if (path[:, 2] - floor).max() > 0.18 * (L1 + L2):
        return                     # the video's raised leg (kick / passe) is kept as it is
    newp = path.copy()
    piv = W[i:j + 1, 55 - an]                  # the other ankle (27 <-> 28)
    gap = SPIN_PADDLE_GAP * (L1 + L2) * SPIN_STEP_CLEAR
    bounds = np.linspace(0, n_ - 1, steps + 1).round().astype(int)
    for s0, s1 in zip(bounds[:-1], bounds[1:]):
        m = s1 - s0
        if m < 2:
            continue
        a_, b_ = path[s0].copy(), path[s1].copy()
        # the step swings round the pivot (polar), not straight across it - a chord passed through
        # the pivot leg
        ra = a_[:2] - piv[s0, :2]; rb = b_[:2] - piv[s1, :2]
        ang_a = math.atan2(ra[1], ra[0]); ang_b = math.atan2(rb[1], rb[0])
        dang = (ang_b - ang_a + math.pi) % (2 * math.pi) - math.pi
        rad_a = float(np.hypot(*ra)); rad_b = float(np.hypot(*rb))
        rmin = gap
        for t in range(s0, s1 + 1):
            u = (t - s0) / m
            # rest 30 %, move 55 % (lifted), set down 15 %
            v = float(np.clip((u - 0.30) / 0.55, 0, 1)); v = v * v * (3 - 2 * v)
            # lift first, travel while up, set straight down - a low, fast foot read as a slide
            vh = float(np.clip((v - 0.2) / 0.6, 0, 1)); vh = vh * vh * (3 - 2 * vh)
            ang = ang_a + dang * vh; rad = rad_a * (1 - vh) + rad_b * vh
            if 0 < vh < 1:
                rad = max(rad, rmin * math.sin(math.pi * vh) + rad * (1 - math.sin(math.pi * vh)))
            p_ = a_.copy()
            c_ = piv[s0] * (1 - vh) + piv[s1] * vh    # resting foot stays put even if the pivot drifts
            p_[0] = c_[0] + rad * math.cos(ang); p_[1] = c_[1] + rad * math.sin(ang)
            lift = SPIN_STEP_LIFT * (L1 + L2) * math.sin(math.pi * v) ** 0.5
            p_[2] = floor + lift
            newp[t] = p_
    delta = newp - path
    W[i:j + 1, an] += delta; W[i:j + 1, he] += delta; W[i:j + 1, to] += delta
    pole = W[i:j + 1, kn] - (W[i:j + 1, hp] + W[i:j + 1, an]) / 2 + np.array([0, 0.05, 0])
    knee, ank = _ik_knee(W[i:j + 1, hp], W[i:j + 1, an], L1, L2, pole)
    d2 = ank - W[i:j + 1, an]
    W[i:j + 1, kn] = knee
    for idx in (an, he, to):
        W[i:j + 1, idx] += d2


def _ease5(u):
    """minimum-jerk easing 0..1 (bell-shaped speed, like animators' slow-in/slow-out)."""
    u = min(max(u, 0.0), 1.0)
    return u * u * u * (10 - 15 * u + 6 * u * u)


def turn_mode(W: np.ndarray, I: np.ndarray | None = None) -> list:
    """Every real turn (>= TURN_MODE_MIN degrees at > 2 deg/frame) is re-animated the way pro Roblox
    dance emotes animate turns (measured on 18 spins in creator emotes): a knee-bend prep before the
    turn, a smooth slow-fast-slow rotation, the turn taken on one foot with the free knee raised high
    (passe), a slight lean, and a soft landing. Arms and the upper body still come from the video."""
    if not SPIN_MODE or len(W) < 12:
        return []
    U, good = unwrap_yaw(W)
    Uf = np.interp(np.arange(len(U)), np.flatnonzero(good), U[good])
    Us = savgol_filter(Uf, 9, 2) if len(Uf) > 9 else Uf
    rate = np.gradient(Us)
    act = np.abs(rate) > np.radians(2.0)
    out = []
    n = len(W)
    runs, i = [], 0
    while i < n:
        if not act[i]:
            i += 1; continue
        j = i
        while j + 1 < n and act[j + 1] and np.sign(rate[j + 1]) == np.sign(rate[i]):
            j += 1
        if runs and np.sign(rate[i]) != runs[-1][2] and j - i < 4 and i - runs[-1][1] <= 12:
            i = j + 1; continue
        if runs and np.sign(rate[i]) == runs[-1][2] and i - runs[-1][1] <= 12:
            runs[-1][1] = j
        else:
            runs.append([i, j, np.sign(rate[i])])
        i = j + 1
    for i, j, sgn in runs:
        tot = float(Us[j] - Us[i])
        if abs(np.degrees(tot)) < TURN_MODE_MIN or j - i < 6:
            continue
        # keep only the core of the turn (5%..95% of the rotation): pauses before/after stay video
        prog = (Us[i:j + 1] - Us[i]) / tot
        i2 = i + int(np.argmax(prog >= 0.05)); j2 = i + int(np.argmax(prog >= 0.95))
        if j2 - i2 >= 6:
            i, j = i2, j2
            tot = float(Us[j] - Us[i])
        PRE, POST = 6, 6
        a0, b0 = max(0, i - PRE), min(n - 1, j + POST)
        L_all = {k: rotz(W[k], -Us[k]) for k in range(a0, b0 + 1)}
        # support foot: the one that is lower (standing) at the start of the turn
        Li = L_all[i]
        support = 27 if Li[27, 2] <= Li[28, 2] else 28
        base_z = float(np.median([((L_all[k][23] + L_all[k][24]) / 2)[2] for k in range(a0, b0 + 1)]))
        # one floor for the whole turn (per-frame floors from the blurred video legs made the hips bob)
        floor_z = float(np.median([min(L_all[k][27, 2], L_all[k][28, 2]) for k in range(a0, b0 + 1)]))
        # legs clearly visible in the turn: the free leg copies the video (the animator's raised knee only
        # fills in for legs hidden by a skirt or the picture edge)
        keep = 0.0
        if I is not None and SPIN_VIS_KEEP > 0:
            v = np.min(I[a0:b0 + 1][:, [25, 26, 27, 28], 3], axis=1)
            inside = np.max(I[a0:b0 + 1][:, [27, 28], 1], axis=1) < 0.97
            keep = float(np.clip((np.mean(v * inside) - 0.5) / 0.3, 0, 1)) * SPIN_VIS_KEEP
        # the pivot foot stays where it stood before the turn (in the world, the body is held in place
        # during the turn): only the body turns over it. Moving it under the hips made it slide.
        piv_w = rotz(L_all[a0], Us[a0])[support].copy()
        free_vid = np.ones(b0 - a0 + 1)
        for k in range(a0, b0 + 1):
            L = L_all[k]
            if k < i:
                w = (k - a0 + 1) / (i - a0 + 1); w = w * w * (3 - 2 * w)
                phase = ("prep", (k - a0) / max(1, i - a0))
                yaw = Us[k]
            elif k > j:
                w = (b0 - k + 1) / (b0 - j + 1); w = w * w * (3 - 2 * w)
                phase = ("land", (k - j) / max(1, b0 - j))
                yaw = Us[k]
            else:
                w = 1.0
                u = (k - i) / max(1, j - i)
                phase = ("turn", u)
                yaw = (Us[i] + tot * _ease5(u)) * SPIN_EASE + Us[k] * (1 - SPIN_EASE)
            yaw_k = yaw
            piv_local = rotz(piv_w[None, :], -yaw_k)[0] if SPIN_PIVOT_FIX else None
            _SP_FREE_VIDEO_set(1.0)
            P = spin_pose(L, phase, support, tot, base_z, keep, piv_local, floor_z)
            free_vid[k - a0] = _SP_FREE_VIDEO
            Wk = L * (1 - w) + P * w
            if k > j and SPIN_LAND_STEP > 0:
                # landing: the pivot foot moves from the pivot spot back to where the video has it -
                # that is a step (lifted), not a slide along the floor
                hp_ = 23 if support == 27 else 24
                legl_ = np.linalg.norm(L[support - 2] - L[hp_]) + np.linalg.norm(L[support] - L[support - 2])
                dist = np.linalg.norm((P[support] - L[support])[:2])
                if dist > 0.05 * legl_:
                    pr = (k - j) / max(1, b0 - j + 1)
                    lift = min(SPIN_LAND_STEP * legl_, 0.8 * dist) * math.sin(math.pi * pr)
                    for idx in (support, support + 2, support + 4):
                        Wk[idx, 2] += lift
                    Wk[support - 2, 2] += 0.6 * lift
                    Wk[support - 2, 1] += 0.3 * lift
            if phase[0] == "turn" and SPIN_ARMS_DEG > 0:
                # fast spins: the dancer pulls the arms in (hands far out at that speed also break
                # Roblox's 1 stud/frame limit)
                om = abs(math.degrees(tot)) / max(1, j - i)
                if os.environ.get("ORNA_DEBUG_CTR") and k == i:
                    print("ARMS_OM", i, j, round(float(math.degrees(tot))), round(om, 2))
                if om > SPIN_ARMS_DEG and abs(math.degrees(tot)) >= SPIN_ARMS_MIN_TURN:
                    env = min(1.0, phase[1] / 0.15, (1 - phase[1]) / 0.15)
                    env = env * env * (3 - 2 * env)
                    sc_ = 1.0 - (1.0 - max(SPIN_ARMS_MIN, SPIN_ARMS_DEG / om)) * env
                    hc_ = (Wk[23] + Wk[24]) / 2
                    for sh_i, chain in ((11, (13, 15, 17, 19, 21)), (12, (14, 16, 18, 20, 22))):
                        for idx in chain:
                            Wk[idx, :2] = Wk[sh_i, :2] + (Wk[idx, :2] - Wk[sh_i, :2]) * sc_ \
                                + (hc_[:2] - Wk[sh_i, :2]) * (1 - sc_) * 0.5
            W[k] = rotz(Wk, yaw)
            if w > 0.5:
                SPIN_MASK[k] = True
                SPIN_SUP[k] = support
        travel_t = 0.0
        if I is not None:
            # how far the dancer walks during the turn, in torso lengths (picture): a turn danced while
            # travelling is not balanced over one standing spot
            am_ = (I[:, 27, :2] + I[:, 28, :2]) / 2
            tp_ = np.median(np.linalg.norm((I[:, 11, :2] + I[:, 12, :2]) / 2 - (I[:, 23, :2] + I[:, 24, :2]) / 2, axis=1))
            travel_t = float(np.linalg.norm(am_[b0] - am_[a0]) / max(tp_, 1e-6))
        kind_, events_ = _read_turn_steps(I, i, j) if SPIN_READ else (None, [])
        step_turn = (SPIN_SMALL_STYLE == "steps" and abs(np.degrees(tot)) <= SPIN_STEPS_MAX
                     and travel_t <= SPIN_CENTER_TRAVEL and kind_ != "pivot")
        if os.environ.get("ORNA_DEBUG_CTR"):
            print("TURN_READ", i, j, round(float(np.degrees(tot))), kind_, events_)
        if step_turn:
            sp_ = _step_turn(W, a0, i, j, b0, support, float(np.degrees(tot)), events_ if kind_ == "steps" else None,
                             lift_scale=SPIN_SHUFFLE_LIFT if kind_ == "shuffle" else 1.0)
            for k in range(i, j + 1):
                if SPIN_MASK[k]:
                    SPIN_SUP[k] = sp_[k] if sp_[k] else SPIN_SUP[k]
        if (not step_turn) and SPIN_CENTER > 0 and SPIN_PIVOT_FIX and abs(np.degrees(tot)) <= 540 and travel_t <= SPIN_CENTER_TRAVEL:
            fv = np.ones(len(W)); fv[a0:b0 + 1] = free_vid
            if len(fv) > 5:
                fv = np.convolve(np.pad(fv, 2, mode="edge"), np.ones(5) / 5, mode="valid")
            _center_over_pivot(W, a0, i, j, b0, support, piv_w, fv)
            if os.environ.get("ORNA_DEBUG_CTR"):
                _tr = None
                if I is not None:
                    _am = (I[:, 27, :2] + I[:, 28, :2]) / 2; _tp = np.median(np.linalg.norm((I[:, 11, :2] + I[:, 12, :2]) / 2 - (I[:, 23, :2] + I[:, 24, :2]) / 2, axis=1))
                    _tr = round(float(np.linalg.norm(_am[b0] - _am[a0]) / max(_tp, 1e-6)), 2)
                print("CTR_turn", a0, i, j, b0, support, round(float(np.degrees(tot)), 0), "travel", _tr, np.round(piv_w, 2), np.round(((W[a0:b0+1, 23, 0] + W[a0:b0+1, 24, 0]) / 2)[::3], 2))
        if (not step_turn) and SPIN_STYLE == "paddle" and SPIN_STEPIFY and abs(np.degrees(tot)) <= 540:
            _stepify_free_foot(W, i, j, 28 if support == 27 else 27, total_deg=abs(np.degrees(tot)))
        out.append({"start_s": round(i / FPS, 2), "end_s": round(j / FPS, 2),
                    "turn_deg": int(round(np.degrees(tot))), "kaki_tumpu": "kiri" if support == 27 else "kanan"})
    return out


_SP_FREE_VIDEO = 1.0


def spin_pose(L: np.ndarray, phase, support: int, total: float, base_z: float | None = None, keep: float = 0.0, piv: np.ndarray | None = None, floor_fix: float | None = None) -> np.ndarray:
    """One frame of a pro-style turn in the local frame (hips on +-x, facing +y, z up).
    phase = ("prep"|"turn"|"land", 0..1)."""
    P = L.copy()
    kind, u = phase
    hip = (P[23] + P[24]) / 2
    th = 0.5 * (np.linalg.norm(P[25] - P[23]) + np.linalg.norm(P[26] - P[24]))
    sh_ = 0.5 * (np.linalg.norm(P[27] - P[25]) + np.linalg.norm(P[28] - P[26]))
    leg = th + sh_
    floor = min(P[27, 2], P[28, 2])        # ankle height of the standing foot (toes/heel sit lower)
    if floor_fix is not None and SPIN_FLOOR_FIX:
        floor = floor_fix
    # hip height: knee-bend prep, soft knees while turning, a little give on landing
    if kind == "prep":
        dip = SPIN_PREP * leg * math.sin(math.pi * min(1.0, u * 1.25))
    elif kind == "turn":
        dip = SPIN_SOFT * leg
    else:
        dip = SPIN_SOFT * leg + (SPIN_PREP * 0.6 - SPIN_SOFT) * leg * math.sin(math.pi * u)
    stand = floor + 0.985 * leg
    ref_z = min(stand, base_z) if base_z is not None else stand   # the dancer's own height around the turn
    # ...but turns are danced tall (creator emotes: ~0.1 leg below standing): a hip that only *looks* lower
    # while the body turns (hip points shift in the picture) must not fold the knees
    ref_z = max(ref_z, stand - SPIN_MAX_DIP * leg)
    target_hip_z = ref_z - dip
    dz = target_hip_z - hip[2]
    upper = [k for k in range(33) if k not in (25, 26, 27, 28, 29, 30, 31, 32)]
    P[upper, 2] += dz
    hip = (P[23] + P[24]) / 2
    # torso: keep part of the video's tilt, plus a slight lean into the turn
    sh = (P[11] + P[12]) / 2
    sp = sh - hip
    if np.linalg.norm(sp) > 1e-6:
        v = sp / np.linalg.norm(sp)
        lean = math.radians(SPIN_LEAN) * (math.sin(math.pi * u) if kind == "turn" else 0.0)
        tgt = np.array([math.sin(lean) * (1 if total > 0 else -1) * 0.0, -math.sin(lean), math.cos(lean)])
        tgt = tgt / np.linalg.norm(tgt)
        vt = v * (1 - SPIN_UPRIGHT) + tgt * SPIN_UPRIGHT; vt /= np.linalg.norm(vt)
        ax = np.cross(v, vt); sn = np.linalg.norm(ax)
        if sn > 1e-6:
            ang = math.atan2(sn, float(v.dot(vt))); ax = ax / sn
            K = np.array([[0, -ax[2], ax[1]], [ax[2], 0, -ax[0]], [-ax[1], ax[0], 0]])
            R = np.eye(3) + math.sin(ang) * K + (1 - math.cos(ang)) * K @ K
            up_i = [k for k in upper if k not in (23, 24)]
            P[up_i] = (P[up_i] - hip) @ R.T + hip
    # legs
    support0 = support
    free = 28 if support == 27 else 27
    # multi-turns: change the standing foot every full turn (a step, like chaines)
    if kind == "turn" and abs(total) > math.radians(540):
        nrev = abs(total) / (2 * math.pi)
        rev = int(min(_ease5(u) * nrev, nrev - 1e-6))
        if rev % 2 == 1:
            support, free = free, support
        u_loc = _ease5(u) * nrev - rev
    else:
        u_loc = u
    passe = 0.0
    if kind == "turn":
        passe = math.sin(math.pi * min(1.0, max(0.0, (u_loc - 0.08) / 0.84))) ** 0.7
    elif kind == "prep":
        passe = 0.0
    else:
        passe = 0.0
    for an in (27, 28):
        hp = 23 if an == 27 else 24; kn = an - 2; he = an + 2; to = an + 4
        hpos = P[hp]
        side = (hpos[0] - hip[0])
        if an == support:
            # the pivot foot stands under the turning axis (the hips' centre): beside it, it orbited the
            # axis as the body turned and slid around the floor
            foot = np.array([hip[0] + side * SPIN_PIVOT_OFF, hip[1] + 0.02 * leg, floor])
            if piv is not None and an == support0:
                foot = np.array([piv[0], piv[1], floor])
                # keep it within reach of the hip
                hv = foot[:2] - hpos[:2]; hl = np.linalg.norm(hv); mx = 0.45 * leg
                if hl > mx:
                    foot[:2] = hpos[:2] + hv / hl * mx
            ko = SPIN_KNEE_OUT if (kind == "turn" and abs(total) <= math.radians(540)) else 0.0
            kfwd = np.array([math.copysign(ko, side), 1.0, 0.0])
        else:
            base = np.array([hip[0] + side * SPIN_NARROW, hip[1] + 0.02 * leg, floor])
            # passe: the free foot comes up to the standing knee, knee turned out
            sup_side = (P[23 if support == 27 else 24][0] - hip[0])
            up = np.array([hip[0] + sup_side * 0.25, hip[1] + 0.10 * leg, floor + SPIN_PASSE * leg])
            foot = base * (1 - passe) + up * passe
            kfwd = np.array([math.copysign(SPIN_TURNOUT, side) * passe, 1.0, 0.0])
            # a leg the video shows clearly raised (kick, passe, fouette whip) is the dance itself: copy it
            vid_floor = min(L[27, 2], L[28, 2])
            vid_lift = (L[an, 2] - vid_floor) / max(leg, 1e-6)
            raised = float(np.clip((vid_lift - 0.12) / 0.10, 0, 1)) * (1.0 if keep > 0 else 0.0)
            paddle_on = SPIN_STYLE == "paddle" and kind == "turn" and raised < 1.0
            global _SP_FREE_VIDEO
            _SP_FREE_VIDEO = 0.0 if paddle_on else 1.0
            if paddle_on:
                # paddle turn (how most people turn on the spot): the free foot stays close beside the
                # pivot foot, on the side it belongs to, and taps the floor in small steps as the body
                # goes round - no leg swinging behind, no crossing
                if piv is not None:
                    pv = np.array([piv[0], piv[1]])
                else:
                    pv = np.array([hip[0] - side * SPIN_PIVOT_OFF, hip[1]])
                sgn_side = 1.0 if side > 0 else -1.0
                fx = pv[0] + sgn_side * SPIN_PADDLE_GAP * leg
                fy = pv[1] - 0.04 * leg
                taps = max(2, int(round(2 * abs(total) / (2 * math.pi))))
                lift = SPIN_PADDLE_LIFT * leg * abs(math.sin(math.pi * taps * min(1.0, max(0.0, u_loc))))
                foot = np.array([fx, fy, floor + lift])
                kfwd = np.array([(max(0.15, SPIN_KNEE_OUT) if abs(total) <= math.radians(540) else 0.15) * sgn_side, 1.0, 0.0])
                passe = 0.0
        d = foot - hpos; dl0 = np.linalg.norm(d)
        dl = min(dl0, leg * 0.999); dn = d / max(dl0, 1e-9)
        a_ = (th * th - sh_ * sh_ + dl * dl) / (2 * dl)
        h_ = math.sqrt(max(th * th - a_ * a_, 0.0))
        fwd = kfwd - dn * kfwd.dot(dn); fwd = fwd / max(np.linalg.norm(fwd), 1e-9)
        knee = hpos + dn * a_ + fwd * h_
        ank = hpos + dn * dl
        fl = max(np.linalg.norm(P[to] - P[an]), 1e-3); hl = max(np.linalg.norm(P[he] - P[an]), 1e-3)
        P[kn] = knee; P[an] = ank
        if an == support:
            # standing foot: rise a little onto the ball of the foot while turning
            rise = SPIN_RISE * leg * (math.sin(math.pi * u) if kind == "turn" else 0.0)
            P[an, 2] += rise
            P[to] = ank + np.array([0.0, fl * 0.85, -0.02 * leg - rise])
            P[he] = ank + np.array([0.0, -hl * 0.6, -0.04 * leg + rise * 0.5])
        else:
            P[to] = ank + np.array([0.0, fl * 0.7, -0.06 * leg * (0.3 + passe)])
            P[he] = ank + np.array([0.0, -hl * 0.6, 0.0])
            if paddle_on and raised <= 0:
                # paddle: the heel comes up, the ball of the foot stays on (or just above) the floor
                h_up = max(0.0, P[an, 2] - floor)
                P[to] = ank + np.array([0.0, fl * 0.75, -max(h_up - 0.01 * leg, 0.0) - 0.02 * leg])
                P[he] = ank + np.array([0.0, -hl * 0.6, -0.02 * leg])
            kv = keep if not paddle_on else keep * raised
            if kv > 0:
                # copy the video's free leg (relative to its hip), keeping the new hip position
                for idx in (kn, an, he, to):
                    vid = P[hp] + (L[idx] - L[hp])
                    P[idx] = P[idx] * (1 - kv) + vid * kv
                # ...but while the body turns, the free foot travels around the pivot: it must be off the
                # floor (a dragged foot slid around), so it gets at least a small lift
                # the free leg must not pass through the pivot leg (the copied video legs stand close
                # together): keep its knee and foot a leg-thickness away from the pivot leg
                sp_h = P[23 if support0 == 27 else 24]; sp_k = P[support0 - 2]; sp_a = P[support0]
                def seg_d(pt, a, b):
                    ab = b - a; t = np.clip((pt - a).dot(ab) / max(ab.dot(ab), 1e-9), 0, 1)
                    q = a + ab * t; return np.linalg.norm(pt - q), pt - q
                mind = SPIN_LEG_GAP * leg
                for idx in (kn, an):
                    d1, v1 = seg_d(P[idx], sp_h, sp_k); d2, v2 = seg_d(P[idx], sp_k, sp_a)
                    dd, vv = (d1, v1) if d1 < d2 else (d2, v2)
                    vv = vv.copy(); vv[2] = 0
                    if dd < mind:
                        if np.linalg.norm(vv) < 1e-6:
                            vv = np.array([math.copysign(1.0, side), 0.0, 0.0])
                        vv = vv / np.linalg.norm(vv)
                        push = (mind - dd) * vv
                        if idx == kn:
                            P[kn] += push
                        for j2 in (an, he, to):
                            P[j2] += push
                if kind == "turn":
                    need = floor + SPIN_MIN_LIFT * leg * math.sin(math.pi * min(1.0, max(0.0, u_loc)))
                    lift = max(0.0, need - P[an, 2])
                    if lift > 0:
                        for idx in (an, he, to):
                            P[idx, 2] += lift
                        P[kn, 2] += 0.6 * lift
                        P[kn, 1] += 0.4 * lift
    return P


def choose_segment(W: np.ndarray, start, dur: float) -> tuple[int, int, str]:
    n = len(W)
    seg_len = int(round(min(dur, MAX_DURATION) * FPS))
    if n < FPS:
        raise RuntimeError("Video terlalu pendek (kurang dari 1 detik).")
    if seg_len >= n:
        return 0, n - 1, "seluruh video (lebih pendek dari durasi)"
    if start == "auto":
        speed = np.zeros(n)
        speed[1:] = np.linalg.norm(np.diff(W[:, LIMBS], axis=0), axis=2).sum(axis=1)
        speed = np.minimum(speed, np.percentile(speed, 98))  # ignore tracking spikes
        csum = np.concatenate([[0], np.cumsum(speed)])
        best, best_s = 0, -1.0
        for s in range(0, n - seg_len + 1, 3):
            e = csum[s + seg_len] - csum[s]
            if e > best_s:
                best, best_s = s, e
        return best, best + seg_len - 1, "otomatis (bagian paling aktif)"
    s = int(round(float(start) * FPS))
    if s >= n - FPS:
        raise RuntimeError(f"Detik mulai {start} terlalu dekat dengan akhir video ({n / FPS:.1f} detik).")
    e = min(n - 1, s + seg_len - 1)
    return s, e, "manual"


def refine_loop(W: np.ndarray, c0: int, c1: int, manual_start: bool) -> tuple[int, int, float, float]:
    """Pick loop points whose poses (and motion direction) match, so the end needs little blending into
    the start (a big blend makes the last half second rush). End may come up to 0.8 s earlier, start may
    move 0.3 s (only when chosen automatically). Returns c0, c1, distance before, distance after."""
    n = len(W)
    J = [11, 12, 13, 14, 15, 16, 23, 24, 25, 26, 27, 28, 0]
    rel = W[:, J] - (W[:, 23:24] + W[:, 24:25]) / 2
    vel = np.zeros_like(rel); vel[1:] = rel[1:] - rel[:-1]

    def dist(a, b):
        return float(np.mean(np.linalg.norm(rel[a] - rel[b], axis=-1)) +
                     4.0 * np.mean(np.linalg.norm(vel[a] - vel[min(b + 1, n - 1)], axis=-1)))
    d0 = dist(c1, c0)
    seg = c1 - c0
    best = (d0, c0, c1)
    starts = [c0] if manual_start else range(max(0, c0 - 9), min(n - 1, c0 + 10))
    for s0 in starts:
        for e in range(max(s0 + int(0.85 * seg), c1 - 24), min(n - 1, s0 + seg) + 1):
            d = dist(e, s0)
            if d < best[0] - 1e-9:
                best = (d, s0, e)
    return best[1], best[2], d0, best[0]


def loop_blend(arr: np.ndarray, c0: int, c1: int, target) -> None:
    n = min(int(round(0.45 * FPS)), (c1 - c0) // 4)
    for k in range(n):
        i = c1 - n + 1 + k
        u = (k + 1) / n; u = u * u * (3 - 2 * u)
        arr[i] = arr[i] * (1 - u) + target * u


GROOVE = float(os.environ.get("ORNA_GROOVE", "0.9"))          # how much of the picture's hip groove to restore
GROOVE_SIDE = float(os.environ.get("ORNA_GROOVE_SIDE", "0"))  # sideways hip sway share


def _band(x: np.ndarray, s_hi: float = 0.8, s_lo: float = 4.0) -> np.ndarray:
    """Band-pass ~1.2-6 Hz at 30 fps (difference of two Gaussian smoothings): the beat-rate part."""
    def g(v, sg):
        r = int(math.ceil(3 * sg)); k = np.exp(-0.5 * (np.arange(-r, r + 1) / sg) ** 2); k /= k.sum()
        return np.convolve(np.pad(v, r, mode="edge"), k, mode="valid")
    return g(x, s_hi) - g(x, s_lo)


BEAT_LEGS = float(os.environ.get("ORNA_BEAT_LEGS", "1.0"))      # strength of the on-beat legs where the video hides them
BEAT_SWAY = float(os.environ.get("ORNA_BEAT_SWAY", "0.17"))     # hip sway to each side, m
BEAT_DIP = float(os.environ.get("ORNA_BEAT_DIP", "0.09"))      # knee dip on the beat, x leg
BEAT_HEEL = float(os.environ.get("ORNA_BEAT_HEEL", "0.075"))    # heel lift of the free foot, m
BEAT_TILT = float(os.environ.get("ORNA_BEAT_TILT", "9"))        # pelvis drop towards the free leg, deg
BEAT_STANCE = float(os.environ.get("ORNA_BEAT_STANCE", "1.0"))  # feet outside the hip joints, x hip width


BEAT_STEP = float(os.environ.get("ORNA_BEAT_STEP", "0.20"))      # step-touch: the free foot closes in by this much, m
BEAT_LIFT = float(os.environ.get("ORNA_BEAT_LIFT", "0.16"))      # ...clearing the floor by this much on the way, m
BEAT_LEAN = float(os.environ.get("ORNA_BEAT_LEAN", "8"))         # upper body leans over the standing leg, deg
HEEL_UP = None      # deg the heel is peeled off the floor per frame (L, R), read by retarget.py


def beat_legs(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int, video: Path) -> tuple[dict, np.ndarray]:
    """Legs the video does not show (cut at the hips / thighs) were parked: two planted feet under an
    upper body that danced - the "robot". A dancer keeps the beat with the legs, so they are made from the
    song: the weight arrives on the other foot on the beat, the pelvis drops to the free side, the free
    heel peels off the floor with the knee coming in, and both knees dip on every beat. Which foot starts
    comes from the hip sway that is visible in the picture. Only as strong as the legs are hidden.
    Returns (info, sideways hip shift in metres for the root)."""
    n = len(W); zero = np.zeros(n)
    seen = np.clip((I[:, [27, 28], 3].mean(1) - 0.22) / 0.2, 0, 1) * (I[:, [27, 28], 1].min(1) < 1.0)
    # Feet below the picture: MediaPipe squeezes a whole leg into what is left of the frame and often calls
    # it visible. Such a leg is too short for its body (real ones measured >= 1.17 torso lengths).
    P = I[..., :2] * [Wd, Hd]
    mid = lambda j: (P[:, j] + P[:, j + 1]) / 2  # noqa: E731
    ratio = float(np.median(np.linalg.norm(mid(23) - mid(27), axis=1) / (np.linalg.norm(mid(11) - mid(23), axis=1) + 1e-6)))
    invented = ratio < 1.08 and float(np.median(I[:, 27:29, 1])) > 0.94
    if invented:
        seen = np.zeros(n)
    # one decision per video part: legs flickering between two sources look worse than either
    w = 1 - np.convolve(np.pad(seen, 30, mode="edge"), np.ones(61) / 61, mode="valid")
    w = np.clip((w - 0.45) / 0.3, 0, 1) * BEAT_LEGS
    if BEAT_LEGS <= 0 or n < 30 or w.max() < 0.05:
        return {}, zero
    import beats
    bt, bpm, strength = beats.beat_times(Path(video))
    src = "lagu"
    if len(bt) < 6 or strength < 0.15:
        bt = np.arange(0, n / FPS + 1, 0.55); bpm = 60 / 0.55; src = "tetap"
    bf = bt * FPS
    per = float(np.median(np.diff(bf)))
    while bf[0] > 0:
        bf = np.r_[bf[0] - per, bf]
    while bf[-1] < n + per:
        bf = np.r_[bf, bf[-1] + per]
    m = 2 if per / FPS < 0.42 else 1                       # one weight change per 0.42-0.85 s
    big = float(np.clip(per * m / FPS / 0.72, 0.5, 1.0))   # quick songs get smaller steps (speed limit)
    t = np.arange(n, dtype=float)
    def ease(u): u = np.clip(u, 0, 1); return u * u * (3 - 2 * u)
    def sway(first, sgn):
        q = np.zeros(n); hit = bf[first::m]
        for k in range(len(hit) - 1):
            a, b = hit[k], hit[k + 1]; z = (t >= a) & (t < b); s0 = sgn * (-1) ** k
            u = (t[z] - a) / (b - a)                       # stay, then travel to arrive on the next beat
            q[z] = s0 * (1 - 2 * ease((u - 0.25) / 0.75))
        return q
    px = np.stack([I[..., 0] * Wd, I[..., 1] * Hd], axis=-1)
    hip = (px[:, 23] + px[:, 24]) / 2
    r = 12; hx = -hip[:, 0]; hx = hx - np.convolve(np.pad(hx, r, mode="edge"), np.ones(2 * r + 1) / (2 * r + 1), "valid")
    best = max(((float((sway(f, 1) * hx * w).sum()), f) for f in range(m)), key=lambda v: abs(v[0]))
    q = sway(best[1], 1 if best[0] >= 0 else -1)           # +1 = weight towards +x
    ph = np.interp(t, bf, np.arange(len(bf)))
    dip = (0.5 + 0.5 * np.cos(2 * np.pi * ph)) ** 1.5      # deepest on the beat
    if per / FPS > 0.6:                                    # slow song: a smaller bounce between the beats
        dip = np.maximum(dip, 0.55 * (0.5 - 0.5 * np.cos(2 * np.pi * ph)) ** 1.5)
    up = np.array([0, 0, 1.0])
    hc = (W[:, 23] + W[:, 24]) / 2
    hv = W[:, 24] - W[:, 23]; hw = np.linalg.norm(hv[:, :2], axis=1)
    sx = np.where(np.abs(hv[:, 0]) > 1e-6, np.sign(hv[:, 0]), 1.0)    # body side that points to +x
    shift = big * BEAT_SWAY * q * w * np.clip(np.abs(hv[:, 0]) / np.maximum(hw, 1e-6), 0.3, 1)
    feet0 = {an: W[:, an].copy() for an in (27, 28)}
    global HEEL_UP
    HEEL_UP = np.zeros((n, 2))
    # pelvis: the hip over the standing leg goes up, the free side drops
    a = np.radians(BEAT_TILT) * q * w * sx
    for j, s_ in ((23, -1.0), (24, 1.0)):
        W[:, j, 2] += s_ * 0.5 * hw * np.tan(a)
    # the upper body goes with the weight, hips first (rigid turn about the hips: the arms keep their pose)
    lag = 3
    al = np.radians(BEAT_LEAN) * np.r_[np.full(lag, q[0]), q[:-lag]] * w
    rel = W[:, :23] - hc[:, None]
    ca, sa = np.cos(al)[:, None], np.sin(al)[:, None]
    W[:, :23, 0] = hc[:, None, 0] + rel[..., 0] * ca + rel[..., 2] * sa
    W[:, :23, 2] = hc[:, None, 2] - rel[..., 0] * sa + rel[..., 2] * ca
    f = np.cross(up, hv); f /= np.linalg.norm(f, axis=1, keepdims=True) + 1e-9
    side_ax = hv.copy(); side_ax[:, 2] = 0; side_ax /= np.linalg.norm(side_ax, axis=1, keepdims=True) + 1e-9
    for side, (hp, kn, an, he, to) in LEGS.items():
        sg = 1.0 if side == "R" else -1.0
        L1 = float(np.median(np.linalg.norm(W[:, kn] - W[:, hp], axis=1))); L2 = float(np.median(np.linalg.norm(W[:, an] - W[:, kn], axis=1)))
        leg = L1 + L2
        free = np.clip(-q * sx * sg, 0, 1)                 # 1 = this foot carries no weight
        free = free * free * (3 - 2 * free)
        # keep the depth of the dip the picture's hips asked for (bounce_legs), add the beat's own
        low = np.minimum(feet0[27][:, 2], feet0[28][:, 2]) - hc[:, 2]
        if invented:                                       # no real feet: nothing to keep
            low = np.full(n, -0.97 * leg)
        base = np.maximum(low, -0.975 * leg) + big * BEAT_DIP * leg * dip
        ank = hc + side_ax * (sg * (0.5 + big * BEAT_STANCE) * hw)[:, None] + up * base[:, None]
        ank[:, 0] -= shift                                 # feet stay while the hips travel
        ank -= side_ax * (sg * big * BEAT_STEP * free)[:, None]   # step-touch: close, tap on the ball, open again
        ank += up * (big * BEAT_LIFT * 4 * free * (1 - free))[:, None]
        ank += up * (BEAT_HEEL * free)[:, None] + f * (0.35 * BEAT_HEEL * free)[:, None]
        HEEL_UP[:, 0 if side == "L" else 1] = np.degrees(np.arcsin(np.clip(BEAT_HEEL * free / 0.17, 0, 0.7))) * w
        pole = f + side_ax * (sg * (0.25 - 0.45 * free))[:, None]     # free knee turns in
        knee, ank = _ik_knee(W[:, hp], ank, L1, L2, pole)
        toe = ank + f * 0.15 - up * (0.07 + BEAT_HEEL * free)[:, None]
        heel = ank - f * 0.05 - up * (0.05 - 0.2 * BEAT_HEEL * free)[:, None]
        for idx, tg in ((kn, knee), (an, ank), (he, heel), (to, toe)):
            W[:, idx] = W[:, idx] * (1 - w[:, None]) + tg * w[:, None]
    return {"kaki_dari_ketukan_persen": round(float(100 * w.mean())), "bpm": round(bpm), "sumber": src,
            "ketukan_jelas": round(strength, 2)}, shift


def groove_restore(W: np.ndarray, I: np.ndarray, Wd: int, Hd: int, c0: int, c1: int) -> dict:
    """The dancer's groove: the hips bounce and sway against the feet on every beat (1.5-6 Hz). The 3D
    pose and the smoothing kept only 4-40 % of it (measured against the picture), so emotes walked through
    the dance like a robot. Here that beat-rate part of the hips-vs-feet motion is read from the picture
    (scaled by torso length) and put back: the upper body moves with the hips, the feet stay, the knees
    re-bend to absorb it. Not inside turns (their feet are re-animated) nor across the loop seam."""
    n = len(W)
    if n < 20:
        return {}
    P = I[..., :2].astype(float).copy(); P[..., 0] *= Wd; P[..., 1] *= Hd
    vis = np.minimum(I[:, 23, 3], I[:, 24, 3])
    tlP = float(np.median(np.linalg.norm((P[:, 11] + P[:, 12]) / 2 - (P[:, 23] + P[:, 24]) / 2, axis=1)))
    tlW = float(np.median(np.linalg.norm((W[:, 11] + W[:, 12]) / 2 - (W[:, 23] + W[:, 24]) / 2, axis=1)))
    sc = tlW / max(tlP, 1e-6)
    hP = (P[:, 23] + P[:, 24]) / 2
    fvis = np.minimum(I[:, 27, 3], I[:, 28, 3])
    fP = np.where((fvis > 0.5)[:, None], (P[:, 27] + P[:, 28]) / 2, hP + np.array([0.0, 1.0]) * 0)
    rel_v = -(hP[:, 1] - fP[:, 1]) * sc               # picture y down -> up
    rel_s = (hP[:, 0] - fP[:, 0]) * sc
    hW = (W[:, 23] + W[:, 24]) / 2; fW = (W[:, 27] + W[:, 28]) / 2
    want_v = _band(rel_v) - _band(hW[:, 2] - fW[:, 2])
    want_s = _band(rel_s) - _band(hW[:, 0] - fW[:, 0])
    # confidence: hips seen, not in a turn, fade at the clip ends and the loop seam
    wgt = np.clip((vis - 0.4) / 0.3, 0, 1)
    # feet not in the picture: there is nothing to compare the hips with (the difference read as "no
    # bounce" and wiped out the bounce that was there) - those legs come from beat_legs
    fw_ = np.clip((fvis - 0.35) / 0.2, 0, 1) * (np.maximum(I[:, 27, 1], I[:, 28, 1]) < 1.0)
    wgt *= np.convolve(np.pad(fw_, 5, mode="edge"), np.ones(11) / 11, mode="valid")
    if SPIN_MASK is not None and len(SPIN_MASK) == n:
        sp = np.convolve(np.pad(SPIN_MASK.astype(float), 8, mode="edge"), np.ones(17) / 17, mode="valid")
        wgt *= 1 - np.clip(sp * 2, 0, 1)
    # ...nor while the body turns fast (bounce + spin pushed the hands past Roblox's speed limit)
    hv = W[:, 24, :2] - W[:, 23, :2]
    yr = np.abs(np.diff(np.unwrap(np.arctan2(hv[:, 1], hv[:, 0])), prepend=0.0))
    yr = np.degrees(np.convolve(np.pad(yr, 4, mode="edge"), np.ones(9) / 9, mode="valid"))
    wgt *= 1 - np.clip((yr - 3.0) / 3.0, 0, 1)
    # ...nor where a hand or foot already moves near the speed limit (~1 stud = 0.28 torso lengths / frame)
    ext = np.linalg.norm(np.diff(W[:, [15, 16, 27, 28]], axis=0, prepend=W[:1, [15, 16, 27, 28]]), axis=2).max(1) / max(tlW, 1e-6)
    ext = np.convolve(np.pad(ext, 4, mode="edge"), np.ones(9) / 9, mode="valid")
    wgt *= 1 - np.clip((ext - 0.08) / 0.08, 0, 1)
    for e in (c0, c1):
        for k in range(max(0, e - 6), min(n, e + 7)):
            wgt[k] *= abs(k - e) / 6.0
    # a bounce never deeper than a quarter of the knee travel
    lim = 0.12 * tlW
    dz = np.clip(want_v * GROOVE * wgt, -lim, lim)
    dx = np.clip(want_s * GROOVE * GROOVE_SIDE * wgt, -lim, lim)
    legs = (25, 26, 27, 28, 29, 30, 31, 32)
    upper = [j for j in range(W.shape[1]) if j not in legs]
    W[:, upper, 2] += dz[:, None]
    W[:, upper, 0] += dx[:, None]
    for hp, kn, an in ((23, 25, 27), (24, 26, 28)):
        L1 = float(np.median(np.linalg.norm(W[:, kn] - W[:, hp], axis=1)))
        L2 = float(np.median(np.linalg.norm(W[:, an] - W[:, kn], axis=1)))
        pole = W[:, kn] - (W[:, hp] + W[:, an]) / 2 + np.array([0, 0.02, 0])
        knee, ank = _ik_knee(W[:, hp], W[:, an], L1, L2, pole)
        act = (np.abs(dz) + np.abs(dx)) > 1e-4                 # only where a bounce was put in
        d_ = (ank - W[:, an]) * act[:, None]
        W[act, kn] = knee[act]
        for j in (an, an + 2, an + 4):
            W[:, j] += d_
    return {"groove_naik_turun_cm": round(float(np.std(dz) * 100), 1), "groove_samping_cm": round(float(np.std(dx) * 100), 1)}


def run(pose_npz: Path, video: Path, out_npz: Path, overrides: dict | None = None) -> dict:
    st = load_settings(video, overrides)
    d = np.load(pose_npz)
    valid = d["valid"]; Wd, Hd = int(d["width"]), int(d["height"])
    W = to_blender(fill_gaps(d["world"], valid))
    I = fill_gaps(d["img"], valid)
    flips = fix_flips(W, I)
    hidden_fixed = bridge_hidden_arms(W, I)
    torso_turn = anchor_torso(W, I, Wd, Hd)
    anchor_limbs(W, I, Wd, Hd, depth_keep=float(os.environ.get("ORNA_DEPTH_KEEP", "1.0")))
    head_fix = anchor_head(W, I, Wd, Hd)
    grounded = ground_feet(W, I, Wd, Hd)
    legs_seen = legs_from_view(W, I, Wd, Hd, st.geser_badan)
    global HEEL_UP
    HEEL_UP = None
    beat_info, beat_shift = beat_legs(W, I, Wd, Hd, video)
    depthf = np.full(len(W), st.kedalaman)
    mirrored = fix_depth_mirror(W, I)
    elbows_fixed = fix_elbow_depth(W)
    global SPIN_MASK, SPIN_SUP
    SPIN_MASK = np.zeros(len(W), bool)
    SPIN_SUP = np.zeros(len(W), np.int16)
    turns = repair_turns(W, depthf, st.kedalaman)
    global _ASPECT
    _ASPECT = Wd / max(Hd, 1)
    turn_steps = turn_mode(W, I)
    if os.environ.get("ORNA_DEBUG_CTR"):
        print("CTR_after_turn_mode", np.round(((W[:, 23, 0] + W[:, 24, 0]) / 2)[80:125:4], 2), np.round(W[80:125:4, 28, 0], 2))

    c0, c1, mode = choose_segment(W, st.mulai, st.durasi)
    loop_fit = None
    if st.loop and LOOP_REFINE:
        c0, c1, d_before, d_after = refine_loop(W, c0, c1, st.mulai != "auto")
        loop_fit = {"jarak_pose_sebelum": round(d_before, 3), "jarak_pose_sesudah": round(d_after, 3)}
    if st.loop:
        loop_blend(W, c0, c1, W[c0].copy())

    win = 9 if len(W) > 9 else (len(W) // 2) * 2 - 1
    I_raw = I.copy()
    if win >= 5:
        W = savgol_filter(W, win, 2, axis=0)
        I = savgol_filter(I, win, 2, axis=0)
    groove = groove_restore(W, I_raw, Wd, Hd, c0, c1) if GROOVE > 0 else {}
    depthf = np.convolve(np.pad(depthf, 4, mode="edge"), np.ones(9) / 9, mode="valid")

    hip = (I[:, 23, :2] + I[:, 24, :2]) / 2
    sh = (I[:, 11, :2] + I[:, 12, :2]) / 2
    torso_px = np.median(np.hypot((sh[:, 0] - hip[:, 0]) * Wd, (sh[:, 1] - hip[:, 1]) * Hd))
    scale = RIGS[st.rig]["torso_len"] / max(torso_px, 1.0)
    # Sideways motion has two parts: the whole body travelling (feet move too) and the hips swaying over
    # the feet (weight shift). Only travel is damped (an emote has to stay in place); the sway is the
    # dance itself and is kept in full - damping both made hip-sway dances look stiff.
    ank = (I[:, 27, :2] + I[:, 28, :2]) / 2
    feet_ok = (I[:, 27, 1] < 0.99) & (I[:, 28, 1] < 0.99) & (np.minimum(I[:, 27, 3], I[:, 28, 3]) > 0.3)
    if SWAY_SPLIT and feet_ok.mean() > 0.6:
        fx = np.interp(np.arange(len(I)), np.flatnonzero(feet_ok), ank[feet_ok, 0])
        if len(fx) > 31:
            fx = savgol_filter(fx, 31, 2)                       # where the feet are (slow)
        travel = (fx - fx[c0]) * Wd * scale
        sway = ((hip[:, 0] - fx) - (hip[c0, 0] - fx[c0])) * Wd * scale
        rootx = -(travel * st.geser_badan + sway)
    else:
        rootx = -(hip[:, 0] - hip[c0, 0]) * Wd * scale * st.geser_badan  # image right = character's -X side
    if np.any(beat_shift):
        tl_ = float(np.median(np.linalg.norm((W[:, 11] + W[:, 12]) / 2 - (W[:, 23] + W[:, 24]) / 2, axis=1)))
        rootx = rootx + beat_shift * RIGS[st.rig]["torso_len"] / max(tl_, 1e-6)
    if len(rootx) > 15:
        rootx = savgol_filter(rootx, 15, 2)
    rootx = rootx - rootx[c0]
    if st.loop:
        loop_blend(rootx, c0, c1, 0.0)
    # turns are done on a pivot foot: the body can't travel during the turn (the pivot foot was dragged
    # across the floor). Hold the body where the turn starts, catch up in the landing step after it.
    if SPIN_HOLD and SPIN_MASK.any():
        m = SPIN_MASK.copy()
        i = 0
        nW = len(rootx)
        while i < nW:
            if not m[i]:
                i += 1; continue
            j = i
            while j + 1 < nW and m[j + 1]:
                j += 1
            hold = rootx[max(i - 1, 0)]
            # catch up after the turn over a stretch that grows with the distance to make up (the steps
            # after the turn carry the body there; a quick catch-up dragged the planted feet)
            gap = float(np.max(np.abs(rootx[min(nW - 1, j + 1)] - hold))) if np.ndim(rootx) > 1 else abs(float(rootx[min(nW - 1, j + 1)] - hold))
            n_catch = int(np.clip(8 + SPIN_CATCH_PER_M * gap, 8, 40))
            end = min(nW - 1, j + n_catch)
            if gap > SPIN_HOLD_MAX:
                # a travelling turn: the dancer really moves across the floor while turning - keep the
                # travel (holding it and catching up afterwards dragged the feet)
                i = j + 1
                continue
            target_end = rootx[end]
            rootx[i:j + 1] = hold
            for k_ in range(j + 1, end + 1):
                u = (k_ - j) / (end - j + 1); u = u * u * (3 - 2 * u)
                rootx[k_] = hold * (1 - u) + rootx[k_] * u
            i = end + 1
        if st.loop:
            loop_blend(rootx, c0, c1, 0.0)
    # Roblox: the root must stay near its start -> soft limit (keeps the shape of the sway)
    rootx = ROOTX_MAX * np.tanh(rootx / ROOTX_MAX)

    U2, g2 = unwrap_yaw(W)
    yaw = np.interp(np.arange(len(W)), np.flatnonzero(g2), U2[g2])
    seg = slice(c0, c1 + 1)
    np.savez_compressed(out_npz, W=W[seg], rootx=rootx[seg], depthf=depthf[seg], yaw=yaw[seg], loop=np.array(st.loop),
                        I=I[seg], aspect=np.array(Wd / max(Hd, 1)), spin=SPIN_MASK[seg], spin_sup=SPIN_SUP[seg],
                        heel_up=(HEEL_UP if HEEL_UP is not None and len(HEEL_UP) == len(W) else np.zeros((len(W), 2)))[seg])
    meta = {
        "settings": {k: v for k, v in st.__dict__.items()},
        "groove": groove,
        "kaki_berirama": beat_info,
        "kepala": head_fix,
        "segment": {"start_s": round(c0 / FPS, 2), "end_s": round((c1 + 1) / FPS, 2),
                    "frames": c1 - c0 + 1, "mode": mode, "titik_loop": loop_fit},
        "video_seconds": round(len(W) / FPS, 2),
        "tracked_ratio": round(float(valid.mean()), 3),
        "orang_di_video": int(d["people"]) if "people" in d else None,
        "lr_swaps_fixed": flips,
        "depan_belakang_dibalik_frame": mirrored,
        "putaran_teknik_dansa": turn_steps,
        "tangan_tertutup_diisi_frame": hidden_fixed,
        "kaki_terlihat": legs_seen,
        "kaki_menapak": grounded,
        "badan_putar_dari_gambar": torso_turn,
        "siku_dibetulkan_frame": elbows_fixed,
        "turns_repaired": [t for t in turns if t["start_s"] < (c1 + 1) / FPS and t["end_s"] > c0 / FPS],
    }
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("pose", type=Path)
    ap.add_argument("video", type=Path, help="original video path (for its .yml settings)")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--meta", type=Path, required=True)
    ap.add_argument("--overrides", default="{}")
    a = ap.parse_args(argv)
    meta = run(a.pose, a.video, a.out, json.loads(a.overrides))
    write_json(a.meta, meta)
    print(json.dumps(meta, ensure_ascii=False))


if __name__ == "__main__":
    sys.exit(main())
