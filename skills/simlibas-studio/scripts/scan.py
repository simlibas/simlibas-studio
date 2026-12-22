#!/usr/bin/env python3
"""Scan a folder of raw clips and measure what a logger would check by eye.

Per moment: sharpness, exposure, shake, camera moves, scene cuts, voices. Writes clips.json and
one contact sheet per clip for Claude to look at.

  python scan.py FOLDER [-o OUT_DIR] [--fps 4] [--frames 6]
"""
import argparse, json, math, os, subprocess, sys, unicodedata
from pathlib import Path

import cv2
import numpy as np

import hashlib
import os
import sys
import urllib.request

class ModelMissing(RuntimeError):
    pass


def model_dir():
    return Path(os.environ.get("SIMLIBAS_STUDIO_MODELS") or Path.home() / ".cache" / "simlibas-studio")


def model_path(name):
    p = model_dir() / name
    if not p.exists():
        raise ModelMissing(f"model {name} not downloaded: run doctor.py and ask the user first")
    return p


VIDEO_EXT = {".mp4", ".mov", ".m4v", ".mkv", ".avi", ".mts", ".m2ts", ".webm", ".3gp"}
W = 320





def ffprobe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_format", "-show_streams", str(path)],
        capture_output=True, text=True)
    if out.returncode != 0:
        return None
    return json.loads(out.stdout)


def probe_info(path):
    d = ffprobe(path)
    if not d:
        return None
    v = next((s for s in d["streams"] if s.get("codec_type") == "video"), None)
    a = next((s for s in d["streams"] if s.get("codec_type") == "audio"), None)
    if v is None:
        return None
    dur = float(d["format"].get("duration") or v.get("duration") or 0)
    fr = v.get("avg_frame_rate") or v.get("r_frame_rate") or "0/1"
    try:
        n, m = fr.split("/"); fps = float(n) / float(m) if float(m) else 0.0
    except Exception:
        fps = 0.0
    w, h = int(v.get("width", 0)), int(v.get("height", 0))
    rot = 0
    for sd in v.get("side_data_list", []) or []:
        if "rotation" in sd:
            rot = int(sd["rotation"])
    if "rotate" in (v.get("tags") or {}):
        rot = int(v["tags"]["rotate"])
    if abs(rot) in (90, 270):
        w, h = h, w
    tags = {**(d["format"].get("tags") or {}), **(v.get("tags") or {})}
    created = tags.get("creation_time") or tags.get("com.apple.quicktime.creationdate")
    return {
        "duration": round(dur, 2), "width": w, "height": h, "fps": round(fps, 2),
        "orientation": "vertical" if h > w else ("square" if h == w else "horizontal"),
        "codec": v.get("codec_name"), "has_audio": a is not None, "created": created,
    }


def audio_level(path, duration):
    sr = 16000
    cmd = ["ffmpeg", "-hide_banner", "-nostats", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
           "-ar", str(sr), "-f", "s16le", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0 or not p.stdout:
        return None
    raw = p.stdout
    x = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if x.size == 0:
        return None
    n = x.size // sr
    rms = [float(np.sqrt(np.mean(x ** 2)) + 1e-9)] if n == 0 else list(np.sqrt(np.mean(x[: n * sr].reshape(n, sr) ** 2, axis=1)) + 1e-9)
    db = [20 * math.log10(r) for r in rms]
    out = {"mean_db": round(float(np.mean(db)), 1), "max_db": round(float(np.max(db)), 1),
           "active_share": round(sum(1 for d in db if d > -40) / len(db), 2)}
    try:
        import onnxruntime as ort
        model = model_path("silero_vad.onnx")
        sess = ort.InferenceSession(str(model), providers=["CPUExecutionProvider"])
    except ModelMissing as e:
        out["speech"] = f"not checked: {e}"
        return out
    except Exception as e:
        out["speech"] = f"not checked ({e.__class__.__name__}: pip install onnxruntime)"
        return out
    state = np.zeros((2, 1, 128), np.float32); ctx = np.zeros((1, 64), np.float32); probs = []
    srv = np.array(sr, dtype=np.int64)
    for i in range(0, x.size - 512 + 1, 512):
        inp = np.concatenate([ctx, x[i:i + 512][None, :]], 1)
        pr, state = sess.run(None, {"input": inp, "state": state, "sr": srv})
        ctx = inp[:, -64:]
        probs.append(float(pr[0, 0]))
    flags = np.array(probs) > 0.5
    if flags.size == 0:
        out["speech_share"] = 0.0; out["speech_segments"] = []; return out
    win = 15
    dens = np.convolve(flags.astype(float), np.ones(win) / win, mode="same")
    talk = dens > 0.3
    segs, st = [], None
    for i, t in enumerate(list(talk) + [False]):
        if t and st is None:
            st = i
        elif not t and st is not None:
            a, b = st * 0.032, i * 0.032
            if segs and a - segs[-1][1] < 0.6:
                segs[-1][1] = b
            else:
                segs.append([a, b])
            st = None
    segs = [[round(a, 1), round(b, 1)] for a, b in segs if b - a >= 0.6]
    out["speech_share"] = round(sum(b - a for a, b in segs) / max(duration, 0.01), 2)
    out["speech_segments"] = segs
    return out


def log_hint(path, dur):
    n, w = 4, 320
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vf",
                        f"fps={n / max(dur, 0.5):.4f},scale={w}:-2", "-frames:v", str(n), "-pix_fmt", "bgr24",
                        "-f", "rawvideo", "-"], capture_output=True)
    if not p.stdout:
        return None
    a = np.frombuffer(p.stdout, np.uint8).reshape(-1, 1, 3)
    g = cv2.cvtColor(a, cv2.COLOR_BGR2GRAY)
    sat = cv2.cvtColor(a, cv2.COLOR_BGR2HSV)[..., 1]
    lo, hi, s90 = float(np.percentile(g, 1)), float(np.percentile(g, 99)), float(np.percentile(sat, 90))
    return {"black": round(lo), "white": round(hi), "saturation": round(s90), "likely_log": lo > 18 and s90 < 95}


def read_frames(path, fps, info):
    h = int(round(W * info["height"] / max(info["width"], 1) / 2) * 2) or W
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-threads", "2", "-i", str(path),
           "-vf", f"fps={fps},scale={W}:{h},format=gray", "-f", "rawvideo", "-"]
    p = subprocess.run(cmd, capture_output=True)
    buf = p.stdout
    size = W * h
    n = len(buf) // size
    if n == 0:
        return None
    return np.frombuffer(buf[: n * size], dtype=np.uint8).reshape(n, h, W)


SHAKE = 1.2
FOCUS_W, FOCUS_FPS = 960, 2.0


def focus_measure(f, n=8, top=3):
    g = f.astype(np.float32)
    fine = np.abs(cv2.Laplacian(g, cv2.CV_32F))
    coarse = np.abs(cv2.Laplacian(cv2.GaussianBlur(g, (0, 0), 2.0), cv2.CV_32F)) * 4
    fs = cv2.resize(fine, (n, n), interpolation=cv2.INTER_AREA)
    cs = cv2.resize(coarse, (n, n), interpolation=cv2.INTER_AREA)
    ok = cs > max(float(np.percentile(cs, 40)), 0.5)
    if ok.sum() < 2:
        return float(fine.mean() / (coarse.mean() + 1e-3))
    tiles = np.sort((fs[ok] / (cs[ok] + 1e-3)).ravel())[::-1]
    return float(tiles[:top].mean())


def focus_track(path, info, n_samples, fps):
    h = int(round(FOCUS_W * info["height"] / max(info["width"], 1) / 2) * 2) or FOCUS_W
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-threads", "2", "-i", str(path),
                        "-vf", f"fps={FOCUS_FPS},scale={FOCUS_W}:{h},format=gray", "-f", "rawvideo", "-"],
                       capture_output=True)
    size = FOCUS_W * h
    m = len(p.stdout) // size
    if m == 0:
        return None
    fr = np.frombuffer(p.stdout[: m * size], np.uint8).reshape(m, h, FOCUS_W)
    vals = np.array([focus_measure(f) for f in fr])
    t_src = (np.arange(m) + 0.5) / FOCUS_FPS
    t_dst = (np.arange(n_samples) + 0.5) / fps
    return np.interp(t_dst, t_src, vals)


def global_motion(a, b):
    pts = cv2.goodFeaturesToTrack(a, 200, 0.01, 8)
    if pts is None or len(pts) < 12:
        return None
    nxt, st, _ = cv2.calcOpticalFlowPyrLK(a, b, pts, None, winSize=(21, 21), maxLevel=3)
    ok = st.ravel() == 1
    if ok.sum() < 12:
        return None
    m, inl = cv2.estimateAffinePartial2D(pts[ok], nxt[ok], method=cv2.RANSAC, ransacReprojThreshold=2.0)
    if m is None or inl is None or inl.sum() < 0.4 * ok.sum():
        return None
    return float(m[0, 2]), float(m[1, 2])


def analyse(frames, fps):
    n = len(frames)
    sharp = np.zeros(n)
    bright = np.array([f.mean() for f in frames])
    clip_dark = np.array([(f < 16).mean() for f in frames])
    clip_bright = np.array([(f > 245).mean() for f in frames])
    shift = np.zeros((n, 2), np.float32)
    cut = np.zeros(n, bool)
    tracked = np.ones(n, bool)
    prev_hist = None
    for i in range(n):
        hist = cv2.calcHist([frames[i]], [0], None, [32], [0, 256]).ravel()
        hist /= hist.sum() + 1e-9
        if prev_hist is not None:
            if 0.5 * np.abs(hist - prev_hist).sum() > 0.45:
                cut[i] = True
            else:
                gm = global_motion(frames[i - 1], frames[i])
                if gm is not None:
                    shift[i] = gm
                else:
                    tracked[i] = False
        prev_hist = hist
    k = max(3, int(fps) | 1)
    if k > n:
        k = n if n % 2 else n - 1
    k = max(k, 1)
    ker = np.ones(k) / k
    smooth = np.stack([np.convolve(shift[:, j], ker, mode="same") for j in range(2)], 1)
    jitter = np.linalg.norm(shift - smooth, axis=1) * (192.0 / W)
    move = np.linalg.norm(smooth, axis=1) * fps / W
    speed = np.linalg.norm(shift, axis=1) * fps / W
    return sharp, bright, clip_dark, clip_bright, jitter, move, smooth, cut, speed, tracked


def movement_label(move, smooth, fps, jitter=None):
    if jitter is not None and len(jitter) and float(np.median(jitter)) > SHAKE:
        return "handheld, shaky"
    m = float(np.median(move)) if len(move) else 0
    if m < 0.03:
        return "static"
    dx, dy = float(np.median(smooth[:, 0])), float(np.median(smooth[:, 1]))
    if abs(dx) >= abs(dy):
        return "pan right" if dx < 0 else "pan left"
    return "tilt down" if dy < 0 else "tilt up"


def segments(good, fps, min_len=2.0):
    out, start = [], None
    for i, g in enumerate(list(good) + [False]):
        if g and start is None:
            start = i
        elif not g and start is not None:
            if (i - start) / fps >= min_len:
                out.append((round(start / fps, 1), round(i / fps, 1)))
            start = None
    return sorted(out, key=lambda s: s[1] - s[0], reverse=True)


def contact_sheet(path, times, out_jpg, info):
    tw = 360
    th = int(round(tw * info["height"] / max(info["width"], 1)))
    tiles = []
    for t in times:
        p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", str(path),
                            "-frames:v", "1", "-vf", f"scale={tw}:{th}", "-f", "rawvideo", "-pix_fmt", "bgr24", "-"],
                           capture_output=True)
        if len(p.stdout) >= tw * th * 3:
            img = np.frombuffer(p.stdout[: tw * th * 3], np.uint8).reshape(th, tw, 3).copy()
        else:
            img = np.zeros((th, tw, 3), np.uint8)
        label = f"{int(t // 60):02d}:{t % 60:04.1f}"
        cv2.rectangle(img, (0, 0), (92, 24), (0, 0, 0), -1)
        cv2.putText(img, label, (5, 17), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (255, 255, 255), 1, cv2.LINE_AA)
        tiles.append(img)
    cols = 3 if info["orientation"] != "vertical" else 6
    while len(tiles) % cols:
        tiles.append(np.zeros_like(tiles[0]))
    gap = 4
    pad = lambda im: cv2.copyMakeBorder(im, 0, gap, 0, gap, cv2.BORDER_CONSTANT, value=(255, 255, 255))
    rows = [np.hstack([pad(t) for t in tiles[i:i + cols]]) for i in range(0, len(tiles), cols)]
    sheet = np.vstack(rows)
    cv2.imwrite(str(out_jpg), sheet, [cv2.IMWRITE_JPEG_QUALITY, 82])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("folder")
    ap.add_argument("-o", "--out", default=None, help="output folder (default: FOLDER/_footage_log)")
    ap.add_argument("--fps", type=float, default=8.0, help="analysis samples per second")
    ap.add_argument("--frames", type=int, default=6, help="frames per contact sheet")
    args = ap.parse_args()

    folder = Path(args.folder).expanduser().resolve()
    for form in ("NFC", "NFD"):
        alt = Path(unicodedata.normalize(form, str(folder)))
        folder = alt if not folder.is_dir() and alt.is_dir() else folder
    key = lambda f: unicodedata.normalize("NFC", str(f))
    out = Path(args.out) if args.out else folder / "_footage_log"
    if not args.out and not os.access(folder, os.W_OK):
        out = Path.home() / "footage_logs" / folder.name
    (out / "sheets").mkdir(parents=True, exist_ok=True)
    files = sorted((p for p in folder.rglob("*") if p.suffix.lower() in VIDEO_EXT and "_footage_log" not in p.parts),
                   key=lambda p: str(p.relative_to(folder)).casefold())
    if not files:
        sys.exit(json.dumps({"ok": False, "error": "no video files found"}))
    old = {}
    if (out / "clips.json").exists():
        old = {key(c["file"]): c["id"] for c in json.loads((out / "clips.json").read_text())["clips"]}
    nxt = max([int(v[1:]) for v in old.values() if v[1:].isdigit()] + [0])
    ids = {}
    for f in files:
        rel = key(f.relative_to(folder))
        if rel not in old:
            nxt += 1
        ids[rel] = old.get(rel) or f"C{nxt:03d}"

    clips, sharp_all = [], []
    for idx, f in enumerate(files, 1):
        info = probe_info(f)
        if not info:
            print(f"skip (unreadable): {f.name}", file=sys.stderr); continue
        print(f"[{idx}/{len(files)}] {f.name} ({info['duration']}s)", file=sys.stderr)
        frames = read_frames(f, args.fps, info)
        rec = {"id": ids[key(f.relative_to(folder))], "file": str(f.relative_to(folder)), "path": str(f), **info}
        if frames is None or len(frames) < 2:
            rec["error"] = "could not decode"; clips.append(rec); continue
        sharp, bright, dark, blown, jitter, move, smooth, cut, speed, tracked = analyse(frames, args.fps)
        ft = focus_track(f, info, len(frames), args.fps)
        sharp = ft if ft is not None else np.array([focus_measure(x, 4, 2) for x in frames])
        rec["_sharp"] = sharp; rec["_bright"] = bright; rec["_jitter"] = jitter
        rec["_dark"] = dark; rec["_blown"] = blown; rec["_speed"] = speed; rec["_tracked"] = tracked; rec["_cut"] = cut
        rec["camera"] = movement_label(move, smooth, args.fps, jitter)
        lh = log_hint(f, info["duration"])
        rec["tonal"] = lh
        rec["_flat"] = bool(lh and lh["likely_log"])
        rec["cuts_inside"] = [round(i / args.fps, 1) for i in np.nonzero(cut)[0]]
        rec["audio"] = audio_level(f, info["duration"]) if info["has_audio"] else None
        sharp_all.append(sharp)
        clips.append(rec)

    flat = [c for c in clips if c.get("_flat")]
    if flat and len(clips) >= 5 and len(flat) <= max(1, len(clips) // 10):
        for c in flat:
            c["_flat"] = False
            c["tonal"]["note"] = "flat, but the shoot is not log: likely a grey subject"

    allv = np.concatenate(sharp_all) if sharp_all else np.array([1.0])
    ref = float(np.percentile(allv, 75)) or 1.0
    for rec in clips:
        if "_sharp" not in rec:
            continue
        s = rec.pop("_sharp") / ref
        b = rec.pop("_bright"); j = rec.pop("_jitter"); d = rec.pop("_dark"); bl = rec.pop("_blown")
        fps = args.fps
        sp = rec.pop("_speed"); tr = rec.pop("_tracked"); cu = rec.pop("_cut")
        darkf = (b < 40) | (d > 0.6)
        soft = (s < 0.4) & ~darkf
        jm = np.array([np.median(j[max(0, i - 1):i + 2]) for i in range(len(j))])
        shaky = jm > SHAKE
        blownf = bl > 0.35
        ks = max(1, int(fps // 4) | 1)
        sps = np.convolve(sp, np.ones(ks) / ks, mode="same") if len(sp) >= ks else sp
        accel = np.abs(np.diff(sps, prepend=sps[:1])) * fps
        lost = ~tr & ~cu & (s < 0.8 * float(np.median(s)))
        whip = (sps > 0.45) | (accel > 2.5) | lost
        motion_bad = shaky | whip
        pad = max(1, int(round(0.25 * fps)))
        motion_bad = np.convolve(motion_bad.astype(float), np.ones(2 * pad + 1), mode="same") > 0
        good = ~(soft | motion_bad | darkf | blownf)
        bad_ranges = []
        for lab, arr in (("sudden move", whip), ("shake", shaky), ("soft", soft), ("dark", darkf), ("blown", blownf)):
            st = None
            for i, v in enumerate(list(arr) + [False]):
                if v and st is None:
                    st = i
                elif not v and st is not None:
                    bad_ranges.append([round(max(0, st - pad) / fps, 1), round(min(len(arr), i + pad) / fps, 1), lab])
                    st = None
        rec["bad_ranges"] = sorted(bad_ranges)
        rec["quality"] = {
            "sharp_score": round(float(np.median(s)), 2),
            "soft_share": round(float(soft.mean()), 2),
            "shaky_share": round(float(shaky.mean()), 2),
            "sudden_move_share": round(float(whip.mean()), 2),
            "dark_share": round(float(darkf.mean()), 2),
            "blown_share": round(float(blownf.mean()), 2),
            "usable_share": round(float(good.mean()), 2),
            "brightness": round(float(np.median(b)), 0),
        }
        segs = segments(good, fps)
        rec["usable_segments"] = [{"in": a, "out": z} for a, z in segs[:5]]
        n = len(s)
        times = []
        step = n / args.frames
        for k in range(args.frames):
            lo, hi = int(k * step + 0.3 * step), int(k * step + 0.7 * step) + 1
            lo, hi = min(lo, n - 1), max(min(hi, n), min(lo, n - 1) + 1)
            score = s[lo:hi] - 2 * motion_bad[lo:hi]
            best = lo + int(np.argmax(score)) if score.max() - score.min() > 0.05 else (lo + hi) // 2
            times.append(min(best / fps, max(rec["duration"] - 0.05, 0)))
        sheet = out / "sheets" / f"{rec['id']}.jpg"
        contact_sheet(Path(rec["path"]), times, sheet, rec)
        rec["sheet"] = str(sheet.relative_to(out))
        rec["sheet_times"] = [round(t, 1) for t in times]
        flags = []
        if rec["quality"]["usable_share"] < 0.3: flags.append("mostly unusable")
        if rec["quality"]["shaky_share"] > 0.25: flags.append("shaky")
        wr = [r for r in bad_ranges if r[2] == "sudden move"]
        if wr:
            flags.append("sudden camera move at " + ", ".join(f"{int(a // 60)}:{a % 60:04.1f}" for a, _, _ in wr[:3]))
        if rec["quality"]["soft_share"] > 0.3: flags.append("soft/out of focus")
        if rec["quality"]["dark_share"] > 0.3: flags.append("dark")
        if rec["quality"]["blown_share"] > 0.3: flags.append("blown highlights")
        if rec["duration"] < 2: flags.append("very short")
        if rec.pop("_flat", False): flags.append("flat picture: probably log footage (F-Log, S-Log...)")
        rec["flags"] = flags
        au = rec.get("audio") or {}
        if isinstance(au.get("speech_share"), float) and au["speech_share"] >= 0.25:
            rec["info"] = [f"voices ({int(au['speech_share'] * 100)}% of clip)"]

    total = sum(c.get("duration", 0) for c in clips)
    q = lambda c, k: (c.get("quality") or {}).get(k, 0) * c.get("duration", 0)
    talk = sum(((c.get("audio") or {}).get("speech_share") or 0) * c.get("duration", 0) for c in clips)
    fpss = sorted({round(c["fps"], 2) for c in clips if c.get("fps")})
    summary = {"folder": str(folder), "clips": len(clips), "total_seconds": round(total, 1),
               "vertical": sum(c.get("orientation") == "vertical" for c in clips),
               "flagged": sum(bool(c.get("flags")) for c in clips),
               "minutes": {"steady": round(sum(q(c, "usable_share") for c in clips) / 60, 1),
                           "talking": round(talk / 60, 1)},
               "frame_rates": fpss}
    if len(fpss) > 1:
        summary["warning"] = f"mixed frame rates {fpss}"
    big = [c["file"] for c in clips if (c.get("height") or 0) >= 2000 or c.get("codec") in ("hevc", "h265")]
    if big:
        summary["tip"] = f"{len(big)} 4K/HEVC clips: slow to scan, proxies are faster"
    (out / "clips.json").write_text(json.dumps({"summary": summary, "clips": clips}, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "out": str(out), **summary}))


if __name__ == "__main__":
    main()
