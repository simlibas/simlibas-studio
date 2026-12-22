#!/usr/bin/env python3
"""Look library: builds real 3D LUTs (.cube, 33 points) that work in Premiere Pro, DaVinci Resolve,
Final Cut, CapCut and ffmpeg.

  python looks.py --list
  python looks.py --export DIR [--strength 0.8]          # the whole pack as .cube files
  python looks.py --reference photo.jpg --source-frames a.jpg b.jpg --out ref.cube
                                                         # match the colour of a reference photo

Used by grade.py; can also be run alone.
"""
import argparse, json, sys
from pathlib import Path

import numpy as np

N = 33
LW = np.array([0.2126, 0.7152, 0.0722], np.float32)

LOOKS = {
    "natural":       "No change: only the clip-to-clip match.",
    "documentary":   "Clean and true, a touch of contrast. Safe for interviews and skin.",
    "warm":          "Gentle warmth, friendly and sunny.",
    "golden":        "Golden-hour glow: warm highlights, rich colour.",
    "cool":          "Fresh and clean, slightly blue.",
    "film":          "Classic colour-negative film: soft blacks, warm highlights, cyan shadows.",
    "teal_orange":   "Cinematic teal shadows and orange skin tones.",
    "moody":         "Dark, desaturated, cool shadows. For serious documentaries.",
    "vintage":       "Faded 70s print: lifted blacks, yellowed highlights, muted colour.",
    "matte":         "Flat, soft-contrast matte look, popular on Instagram.",
    "pastel":        "Light, airy pastel colours.",
    "nordic":        "Cold and muted, low saturation, clean whites.",
    "vivid":         "Punchy colour and contrast for social media.",
    "night":         "Blue night tint, darker, for dusk and evening shots.",
    "bw":            "Soft black and white.",
    "bw_contrast":   "Hard, high-contrast black and white (red-filter mix).",
}


def identity():
    r = np.linspace(0, 1, N, dtype=np.float32)
    b, g, rr = np.meshgrid(r, r, r, indexing="ij")
    return np.stack([rr.ravel(), g.ravel(), b.ravel()], 1)


def luma(x):
    return (x @ LW)[:, None]


def sat(x, s):
    y = luma(x)
    return y + (x - y) * s


def scurve(x, k):
    s = x * x * (3 - 2 * x)
    return x + k * (s - x)


def fade(x, lift, roll=0.0):
    return lift + x * (1 - lift - roll)


def split(x, shadow, highlight, amount=1.0):
    y = np.clip(luma(x), 0, 1)
    ws, wh = (1 - y) ** 2, y ** 2
    return x + amount * (ws * np.array(shadow, np.float32) + wh * np.array(highlight, np.float32))


def gains(x, r=1.0, g=1.0, b=1.0):
    return x * np.array([r, g, b], np.float32)


def gamma(x, gm):
    return np.clip(x, 0, 1) ** (1.0 / gm)


def protect_skin(x, y0):
    r, g, b = x[:, 0], x[:, 1], x[:, 2]
    mx, mn = x.max(1), x.min(1)
    hue = np.degrees(np.arctan2(np.sqrt(3) * (g - b), 2 * r - g - b)) % 360
    sk = np.clip(1 - np.abs(hue - 28) / 25, 0, 1) * np.clip((mx - mn) * 4, 0, 1) * np.clip(mx * 2, 0, 1)
    return x + (y0 - x) * (0.5 * sk)[:, None]


def build(name, strength=1.0, base=None):
    x0 = identity() if base is None else np.clip(base, 0, 1).astype(np.float32)
    x = x0.copy()
    if name == "natural":
        pass
    elif name == "documentary":
        x = scurve(x, 0.15); x = sat(x, 1.04)
    elif name == "warm":
        x = gains(x, 1.06, 1.0, 0.9); x = sat(x, 1.06)
    elif name == "golden":
        x = split(x, [0.03, 0.0, -0.04], [0.09, 0.045, -0.09]); x = sat(x, 1.15); x = scurve(x, 0.15)
    elif name == "cool":
        x = gains(x, 0.93, 1.0, 1.08); x = sat(x, 0.95)
    elif name == "film":
        x = scurve(x, 0.3); x = fade(x, 0.06, 0.03)
        x = split(x, [-0.05, 0.015, 0.05], [0.06, 0.025, -0.05]); x = sat(x, 0.88)
    elif name == "teal_orange":
        x = scurve(x, 0.2)
        x = split(x, [-0.08, 0.03, 0.09], [0.08, 0.03, -0.07])
        x = sat(x, 1.08)
        x = protect_skin(x, sat(scurve(x0, 0.2), 1.1) * np.array([1.03, 1.0, 0.96], np.float32))
    elif name == "moody":
        x = gamma(x, 0.85); x = scurve(x, 0.35); x = sat(x, 0.6)
        x = split(x, [-0.02, 0.0, 0.035], [0.015, 0.01, -0.01]); x = fade(x, 0.02)
    elif name == "vintage":
        x = fade(x, 0.1, 0.05); x = sat(x, 0.7)
        x = split(x, [0.05, -0.01, 0.05], [0.07, 0.05, -0.09]); x = scurve(x, 0.12)
    elif name == "matte":
        x = fade(x, 0.14, 0.04); x = scurve(x, -0.15); x = sat(x, 0.85)
    elif name == "pastel":
        x = gamma(x, 1.25); x = fade(x, 0.08); x = sat(x, 0.75)
        x = split(x, [0.04, 0.0, 0.05], [0.04, 0.0, 0.03])
    elif name == "nordic":
        x = sat(x, 0.6); x = gains(x, 0.95, 1.0, 1.06); x = scurve(x, 0.15); x = fade(x, 0.04)
    elif name == "vivid":
        x = scurve(x, 0.3); x = sat(x, 1.35)
    elif name == "night":
        x = gamma(x, 0.85); x = gains(x, 0.86, 0.95, 1.12); x = sat(x, 0.8); x = scurve(x, 0.15)
    elif name == "bw":
        y = x @ np.array([0.3, 0.59, 0.11], np.float32)
        x = np.repeat(y[:, None], 3, 1); x = scurve(x, 0.1); x = fade(x, 0.02)
    elif name == "bw_contrast":
        y = x @ np.array([0.55, 0.4, 0.05], np.float32)
        x = np.repeat(y[:, None], 3, 1); x = scurve(x, 0.45)
    else:
        raise SystemExit(json.dumps({"ok": False, "error": f"unknown look {name}", "looks": list(LOOKS)}))
    x = x0 + (np.clip(x, 0, 1) - x0) * float(np.clip(strength, 0, 1))
    if name.startswith("bw"):
        x = np.repeat(np.clip(x @ np.array([0.3, 0.59, 0.11], np.float32), 0, 1)[:, None], 3, 1)
    return np.clip(x, 0, 1)


def reference_lut(ref_img, src_imgs, strength=0.8):
    import cv2

    def stats(imgs):
        lab = np.concatenate([cv2.cvtColor(i, cv2.COLOR_RGB2LAB).reshape(-1, 3) for i in imgs])
        return lab.mean(0), lab.std(0) + 1e-3

    def load(p):
        im = cv2.imread(str(p), cv2.IMREAD_COLOR)
        if im is None:
            raise SystemExit(json.dumps({"ok": False, "error": f"cannot read {p}"}))
        h, w = im.shape[:2]
        sc = 480 / max(h, w)
        im = cv2.resize(im, (int(w * sc), int(h * sc)), interpolation=cv2.INTER_AREA)
        return cv2.cvtColor(im, cv2.COLOR_BGR2RGB).astype(np.float32) / 255.0

    mr, sr = stats([load(ref_img)])
    ms, ss = stats([load(p) for p in src_imgs] if isinstance(src_imgs[0], (str, Path)) else src_imgs)
    scale = sr / ss
    scale[0] = np.clip(scale[0], 0.8, 1.25)
    scale[1:] = np.clip(scale[1:], 0.6, 1.6)
    x0 = identity()
    lab = cv2.cvtColor(x0.reshape(-1, 1, 3), cv2.COLOR_RGB2LAB).reshape(-1, 3)
    lab2 = (lab - ms) * scale + mr
    x = cv2.cvtColor(lab2.reshape(-1, 1, 3).astype(np.float32), cv2.COLOR_LAB2RGB).reshape(-1, 3)
    x = x0 + (np.clip(x, 0, 1) - x0) * float(np.clip(strength, 0, 1))
    return np.clip(x, 0, 1)


LOGS = {
    "flog":  {"a": 0.555556, "b": 0.009468, "c": 0.344676, "d": 0.790453, "e": 8.735631, "f": 0.092864,
              "cut2": 0.100537775223865, "gamut": "rec2020"},
    "flog2": {"a": 5.555556, "b": 0.064829, "c": 0.245281, "d": 0.384316, "e": 8.799461, "f": 0.092864,
              "cut2": 0.100686685370811, "gamut": "rec2020"},
}
LOG_NAMES = {"flog": "Fujifilm F-Log", "flog2": "Fujifilm F-Log2"}
M2020_709 = np.array([[1.6605, -0.5876, -0.0728], [-0.1246, 1.1329, -0.0083], [-0.0182, -0.1006, 1.1187]], np.float32)


def log_decode(x, prof):
    p = LOGS[prof]
    return np.where(x >= p["cut2"], (10 ** ((x - p["d"]) / p["c"]) - p["b"]) / p["a"], (x - p["f"]) / p["e"])


def filmic(lin, exposure=1.0):
    x = np.clip(lin * exposure, 0, None) * 0.6
    y = (x * (2.51 * x + 0.03)) / (x * (2.43 * x + 0.59) + 0.14)
    return np.clip(y, 0, 1) ** (1 / 2.4)


def log_to_709(prof, exposure=1.0):
    x0 = identity()
    lin = log_decode(x0, prof)
    if LOGS[prof]["gamut"] == "rec2020":
        lin = lin @ M2020_709.T
    return np.clip(filmic(lin, exposure), 0, 1)


def write_cube(x, path, title):
    with open(path, "w") as f:
        f.write(f'TITLE "{title}"\n# Simlibas Studio look library\nLUT_3D_SIZE {N}\n'
                "DOMAIN_MIN 0.0 0.0 0.0\nDOMAIN_MAX 1.0 1.0 1.0\n")
        f.write("\n".join(f"{r:.6f} {g:.6f} {b:.6f}" for r, g, b in x) + "\n")
    return str(path)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--export", default="", help="folder: write every look as a .cube")
    ap.add_argument("--strength", type=float, default=1.0)
    ap.add_argument("--reference", default="", help="photo whose colour to match")
    ap.add_argument("--source-frames", nargs="*", default=[], help="frames from the footage (for --reference)")
    ap.add_argument("--out", default="reference_match.cube")
    ap.add_argument("--log-lut", default="", help="write the conversion LUT for a log profile (flog, flog2)")
    a = ap.parse_args()
    if a.list:
        print(json.dumps(LOOKS, ensure_ascii=False, indent=1)); return
    if a.log_lut:
        print(json.dumps({"ok": True, "cube": write_cube(log_to_709(a.log_lut), a.out, LOG_NAMES[a.log_lut] + " to Rec.709")}))
        return
    if a.reference:
        if not a.source_frames:
            sys.exit(json.dumps({"ok": False, "error": "--source-frames needed"}))
        x = reference_lut(a.reference, a.source_frames, a.strength)
        print(json.dumps({"ok": True, "cube": write_cube(x, a.out, "Reference match")})); return
    if a.export:
        out = Path(a.export); out.mkdir(parents=True, exist_ok=True)
        files = [write_cube(build(n, a.strength), out / f"{n}.cube", n) for n in LOOKS if n != "natural"]
        print(json.dumps({"ok": True, "files": files})); return
    ap.print_help()


if __name__ == "__main__":
    main()
