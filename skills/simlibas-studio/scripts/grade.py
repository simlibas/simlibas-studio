#!/usr/bin/env python3
"""Colour: make the clips of one shoot match, then optionally give them a look.

  python grade.py LOG_DIR [--look NAME] [--look-strength 0.8] [--reference photo.jpg] [--lut FILE.cube]
                          [--neutral] [--preview] [--export] [--export-luts DIR]

  Looks (python looks.py --list): documentary, warm, golden, cool, film, teal_orange, moody, vintage, matte,
  pastel, nordic, vivid, night, bw, bw_contrast.

1. Match: measures every clip's colour cast and brightness on a few frames and pulls each clip
   toward the shoot's own average, so a cloudy clip and a sunny clip of the same day sit together.
   The shoot's overall mood (golden hour warmth, blue dusk) is kept; --neutral also removes it.
2. Look: an optional finishing look from the built-in library (real 33-point .cube LUTs, also exportable
   for Premiere, Resolve, Final Cut and CapCut), a match to a reference photo (a film still, a photo whose
   colours the user likes), or the user's own .cube LUT.
   --preview renders one frame of the shoot in every look on one sheet, so the user can choose.

Writes LOG_DIR/grade/grade.json with one ffmpeg filter per clip; report.py --grade uses it in the
reel. --export also writes graded full-quality copies to LOG_DIR/grade/ (sound copied untouched).
The same numbers are listed per clip so they can be copied into Premiere, CapCut or Resolve by hand.
"""
import argparse, json, math, subprocess, sys
from pathlib import Path

import numpy as np

import argparse, json, sys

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



def frames_rgb(path, dur, n=5, w=320, pre=""):
    out = []
    for k in range(n):
        t = dur * (k + 0.5) / n
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path),
                            "-frames:v", "1", "-vf", (pre + "," if pre else "") + f"scale={w}:-2", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
                           capture_output=True)
        b = p.stdout
        if len(b) >= w * 3:
            h = len(b) // (w * 3)
            out.append(np.frombuffer(b[: h * w * 3], np.uint8).reshape(h, w, 3).astype(np.float32))
    return out


def measure(fr):
    px = np.concatenate([f.reshape(-1, 3) for f in fr])
    y = px @ np.array([0.2126, 0.7152, 0.0722], np.float32)
    mid = px[(y > 40) & (y < 220)]
    if len(mid) < 100:
        mid = px
    m = mid.mean(0) + 1e-3
    return {"r_g": float(m[0] / m[1]), "b_g": float(m[2] / m[1]), "luma": float(np.median(y))}


def make_preview(clips, res, out_dir, strength, reference=""):
    import cv2
    best = max(clips, key=lambda c: (c.get("quality") or {}).get("usable_share", 0) + (c.get("quality") or {}).get("sharp_score", 0) * 0.1)
    t = float(best.get("duration") or 2) / 2
    names = [n for n in LOOKS]
    tiles = []
    for n in names + (["reference"] if reference else []):
        if n == "reference":
            cube = out_dir / "luts" / "reference_match.cube"
        else:
            cube = Path(write_cube(build(n, strength), out_dir / "luts" / f"_prev_{n}.cube", n))
        vf = res.get(best["id"], {}).get("base_filter", "null")
        vf = f"{vf},lut3d=file='{cube.resolve().as_posix()}',scale=480:-2"
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", best["path"],
                            "-frames:v", "1", "-vf", vf + ",format=bgr24", "-f", "rawvideo", "-"], capture_output=True)
        b = p.stdout
        if len(b) < 480 * 3:
            continue
        h = len(b) // (480 * 3)
        im = np.frombuffer(b[: h * 480 * 3], np.uint8).reshape(h, 480, 3).copy()
        cv2.rectangle(im, (0, 0), (8 + 11 * len(n), 26), (0, 0, 0), -1)
        cv2.putText(im, n, (6, 19), cv2.FONT_HERSHEY_SIMPLEX, 0.55, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(cv2.copyMakeBorder(im, 0, 4, 0, 4, cv2.BORDER_CONSTANT, value=(255, 255, 255)))
    for f in (out_dir / "luts").glob("_prev_*.cube"):
        f.unlink()
    cols = 4
    while len(tiles) % cols:
        tiles.append(np.full_like(tiles[0], 255))
    sheet = np.vstack([np.hstack(tiles[i:i + cols]) for i in range(0, len(tiles), cols)])
    dst = out_dir / "looks_preview.jpg"
    cv2.imwrite(str(dst), sheet, [cv2.IMWRITE_JPEG_QUALITY, 85])
    return dst


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--input-log", default="", choices=["", *LOGS],
                    help="the footage was shot in a log profile: convert it to a normal picture first (flog, flog2)")
    ap.add_argument("--log-exposure", type=float, default=1.0, help="brightness after the log conversion (1 = as shot)")
    ap.add_argument("--look", default="natural", choices=list(LOOKS))
    ap.add_argument("--look-strength", type=float, default=1.0, help="how strong the look is (0-1)")
    ap.add_argument("--reference", default="", help="a photo whose colours the footage should take on")
    ap.add_argument("--preview", action="store_true", help="one frame in every look on a sheet (looks_preview.jpg)")
    ap.add_argument("--export-luts", default="", help="also write the whole look library as .cube files here")
    ap.add_argument("--lut", default="", help="a .cube LUT applied after the match")
    ap.add_argument("--neutral", action="store_true", help="also remove the shoot's overall colour cast")
    ap.add_argument("--strength", type=float, default=0.7, help="how far each clip moves toward the shoot average (0-1)")
    ap.add_argument("--export", action="store_true", help="write graded copies to LOG_DIR/grade/")
    a = ap.parse_args()

    d = Path(a.log_dir)
    clips = [c for c in json.loads((d / "clips.json").read_text())["clips"] if "quality" in c]
    if not clips:
        sys.exit(json.dumps({"ok": False, "error": "no scanned clips"}))
    if a.lut and not Path(a.lut).exists():
        sys.exit(json.dumps({"ok": False, "error": f"LUT not found: {a.lut}"}))
    out_dir = d / "grade"
    (out_dir / "luts").mkdir(parents=True, exist_ok=True)
    pre = ""
    if a.input_log:
        lc = write_cube(log_to_709(a.input_log, a.log_exposure), out_dir / "luts" / f"{a.input_log}_to_rec709.cube",
                          LOG_NAMES[a.input_log] + " to Rec.709")
        pre = f"lut3d=file='{Path(lc).resolve().as_posix()}'"
    stats = {}
    for c in clips:
        fr = frames_rgb(c["path"], float(c.get("duration") or 1), pre=pre)
        if fr:
            stats[c["id"]] = measure(fr)
    if not stats:
        sys.exit(json.dumps({"ok": False, "error": "could not read frames"}))
    ok = [v for v in stats.values() if 50 < v["luma"] < 210] or list(stats.values())
    t_rg = 1.0 if a.neutral else float(np.median([v["r_g"] for v in ok]))
    t_bg = 1.0 if a.neutral else float(np.median([v["b_g"] for v in ok]))
    t_y = float(np.clip(np.median([v["luma"] for v in ok]), 95, 140))

    out_dir = d / "grade"
    out_dir.mkdir(exist_ok=True)
    lut_dir = out_dir / "luts"
    lut_dir.mkdir(exist_ok=True)
    look_cube = None
    if a.reference:
        src = []
        for c in clips[:12]:
            for f in frames_rgb(c["path"], float(c.get("duration") or 1), n=2, w=480, pre=pre):
                src.append(f / 255.0)
        look_cube = write_cube(reference_lut(a.reference, src, a.look_strength), lut_dir / "reference_match.cube",
                                 "Reference match")
    elif a.look != "natural":
        look_cube = write_cube(build(a.look, a.look_strength), lut_dir / f"{a.look}.cube", a.look)
    editor_cube = None
    if a.input_log:
        conv = log_to_709(a.input_log, a.log_exposure)
        x = build(a.look, a.look_strength, base=conv) if a.look != "natural" else conv
        editor_cube = write_cube(x, lut_dir / f"editor_{a.input_log}_{a.look}.cube",
                                   f"{LOG_NAMES[a.input_log]} to Rec.709 + {a.look}")
    if a.export_luts:
        Path(a.export_luts).mkdir(parents=True, exist_ok=True)
        for n in LOOKS:
            if n != "natural":
                write_cube(build(n, a.look_strength), Path(a.export_luts) / f"{n}.cube", n)
    res = {}
    for c in clips:
        v = stats.get(c["id"])
        if not v:
            continue
        k = max(0.0, min(1.0, a.strength))
        gr = float(np.clip((t_rg / v["r_g"]) ** k, 0.85, 1.15))
        gb = float(np.clip((t_bg / v["b_g"]) ** k, 0.85, 1.15))
        norm = 1.0 / (0.2126 * gr + 0.7152 + 0.0722 * gb)
        gr, gg, gb = gr * norm, norm, gb * norm
        yv = max(v["luma"], 5.0)
        gamma = float(np.clip(math.log(yv / 255) / math.log(t_y / 255), 0.8, 1.25)) if abs(yv - t_y) > 6 else 1.0
        gamma = 1.0 + (gamma - 1.0) * k
        parts = ([pre] if pre else []) + [f"colorchannelmixer=rr={gr:.3f}:gg={gg:.3f}:bb={gb:.3f}"]
        if abs(gamma - 1.0) > 0.01:
            parts.append(f"eq=gamma={gamma:.3f}")
        base = ",".join(parts)
        if look_cube:
            parts.append(f"lut3d=file='{Path(look_cube).resolve().as_posix()}'")
        if a.lut:
            parts.append(f"lut3d=file='{Path(a.lut).resolve().as_posix()}'")
        vf = ",".join(parts)
        rec = {"filter": vf, "base_filter": base, "input_log": a.input_log or None, "red_gain": round(gr, 3), "green_gain": round(gg, 3), "blue_gain": round(gb, 3),
               "gamma": round(gamma, 3), "look": "reference" if a.reference else a.look, "look_cube": look_cube, "editor_cube": editor_cube or look_cube, "lut": a.lut or None,
               "before": {k2: round(x, 3) for k2, x in v.items()}}
        if a.export:
            dst = out_dir / f"{c['id']}_{Path(c['path']).stem}_graded.mp4"
            r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", c["path"], "-map", "0:v:0",
                                "-map", "0:a:0?", "-vf", vf + ",format=yuv420p", "-c:v", "libx264", "-preset", "medium",
                                "-crf", "18", "-c:a", "copy", "-movflags", "+faststart", str(dst)])
            rec["file"] = str(dst) if r.returncode == 0 else None
        res[c["id"]] = rec
    preview = None
    if a.preview:
        preview = str(make_preview(clips, res, out_dir, a.look_strength, a.reference))
    (out_dir / "grade.json").write_text(json.dumps(
        {"target": {"r_g": round(t_rg, 3), "b_g": round(t_bg, 3), "luma": round(t_y, 1)}, "clips": res},
        ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "json": str(out_dir / "grade.json"), "look": a.look, "clips": len(res),
                      "exported": a.export, "preview": preview,
                      "look_cube": look_cube}, ensure_ascii=False))


if __name__ == "__main__":
    main()
