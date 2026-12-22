#!/usr/bin/env python3
"""Vertical (9:16) or square (1:1) version of a horizontal video that follows the person on screen.

  python reframe.py VIDEO -o OUT.mp4 [--aspect 9:16] [--subs file.srt] [--zoom 1.0]

Finds faces 5 times a second (YuNet face detector, MIT, downloaded once) and moves the crop calmly:
small movements are ignored, the crop glides instead of jumping, and it only jumps at a scene cut.
When nobody is in frame it keeps its last position (or the centre). Works on a single clip, the selects
reel or a tightened talking clip. Give it a video WITHOUT burned subtitles and pass --subs: the subtitles
are then placed for vertical viewing (bigger, higher, inside the safe area of Reels/TikTok/Shorts).
Writes OUT.mp4 and OUT.crop.json (the crop path, for checking).
"""
import argparse, json, subprocess, sys, tempfile
from pathlib import Path

import cv2
import numpy as np

import argparse, json, re, subprocess, sys
import hashlib
import os
import sys
import urllib.request

FILLERS = {"e", "ee", "eee", "eeee", "eh", "ı", "ıı", "ııı", "ıııı", "ıh", "ıhm", "ım", "ımm", "hm", "hmm", "hmmm",
           "mm", "mmm", "a", "aa", "aaa", "ah", "um", "umm", "uh", "uhh", "uhm", "er", "erm", "ehm", "äh", "ähm", "euh"}


def norm(w):
    return re.sub(r"[^\wçğıöşüâîû]", "", w.lower())


class ModelMissing(RuntimeError):
    pass


def model_dir():
    return Path(os.environ.get("SIMLIBAS_STUDIO_MODELS") or Path.home() / ".cache" / "simlibas-studio")


def model_path(name):
    p = model_dir() / name
    if not p.exists():
        raise ModelMissing(f"model {name} not downloaded: run doctor.py and ask the user first")
    return p




AW = 640


def probe(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
                          "stream=width,height,r_frame_rate:format=duration", "-of", "json", str(path)],
                         capture_output=True, text=True).stdout
    d = json.loads(out)
    s = d["streams"][0]
    n, m = s["r_frame_rate"].split("/")
    return int(s["width"]), int(s["height"]), float(n) / float(m), float(d["format"]["duration"])


def karaoke(words, path, w, h):
    words = [x for x in words if norm(x["w"]) not in FILLERS]
    lines, cur = [], []
    for i, x in enumerate(words):
        cur.append(x)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if len(cur) >= 4 or not nxt or nxt["s"] - x["e"] > 0.6 or x["w"].endswith((".", "?", "!", ",")):
            lines.append(cur); cur = []
    ts = lambda s: f"{int(s // 3600)}:{int(s % 3600 // 60):02d}:{s % 60:05.2f}"
    ev = []
    for ln in lines:
        for i, x in enumerate(ln):
            t0 = ln[0]["s"] if i == 0 else x["s"]
            t1 = ln[i + 1]["s"] if i + 1 < len(ln) else ln[-1]["e"] + 0.2
            txt = " ".join(("{\\c&H00D6FF&}" + y["w"] + "{\\c&HFFFFFF&}") if j == i else y["w"] for j, y in enumerate(ln))
            ev.append(f"Dialogue: 0,{ts(t0)},{ts(t1)},K,,0,0,0,,{txt}")
    path.write_text(
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\n\n[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: K,DejaVu Sans,{h // 24},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,"
        f"{h // 300},{h // 600},2,60,90,{int(h * 0.31)},1\n\n[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n" + "\n".join(ev) + "\n",
        encoding="utf-8")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("video")
    ap.add_argument("-o", "--out", required=True)
    ap.add_argument("--aspect", default="9:16", choices=["9:16", "4:5", "1:1"])
    ap.add_argument("--subs", default="", help=".srt to burn after reframing")
    ap.add_argument("--words", default="", help="word timings (tight/<id>_tight_words.json): big karaoke captions")
    ap.add_argument("--zoom", type=float, default=1.0, help=">1 crops tighter on the person (e.g. 1.2)")
    ap.add_argument("--rate", type=float, default=5.0, help="face checks per second")
    a = ap.parse_args()

    W, H, fps, dur = probe(a.video)
    aw, ah = map(int, a.aspect.split(":"))
    ch = int(H / a.zoom) // 2 * 2
    cw = int(ch * aw / ah) // 2 * 2
    if cw > W:
        sys.exit(json.dumps({"ok": False, "error": "video is already narrower than the target shape"}))
    y0 = (H - ch) // 2
    ah_px = int(round(AW * H / W / 2) * 2)
    sc = W / AW
    try:
        det = cv2.FaceDetectorYN.create(str(model_path("yunet.onnx")), "", (AW, ah_px), 0.7, 0.3, 50)
    except ModelMissing as e:
        sys.exit(json.dumps({"ok": False, "error": str(e)}))

    p = subprocess.Popen(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", a.video, "-vf",
                          f"fps={a.rate},scale={AW}:{ah_px}", "-pix_fmt", "bgr24", "-f", "rawvideo", "-"],
                         stdout=subprocess.PIPE)
    size = AW * ah_px * 3
    raw_x, cuts, prev_hist, last, k = [], [], None, None, 0
    while True:
        buf = p.stdout.read(size)
        if len(buf) < size:
            break
        fr = np.frombuffer(buf, np.uint8).reshape(ah_px, AW, 3)
        g = cv2.cvtColor(fr, cv2.COLOR_BGR2GRAY)
        hist = cv2.calcHist([g], [0], None, [32], [0, 256]).ravel(); hist /= hist.sum() + 1e-9
        cut = prev_hist is not None and 0.5 * np.abs(hist - prev_hist).sum() > 0.45
        prev_hist = hist
        _, faces = det.detect(fr)
        x = None
        if faces is not None and len(faces):
            cands = [(f[0] + f[2] / 2, f[2] * f[3]) for f in faces]
            if last is not None and not cut:
                cx, area = min(cands, key=lambda c: abs(c[0] * sc - last) - 0.0001 * c[1])
            else:
                cx, area = max(cands, key=lambda c: c[1])
            x = cx * sc
            last = x
        raw_x.append(x)
        if cut:
            cuts.append(k)
        k += 1
    p.wait()
    n = len(raw_x)
    if n == 0:
        sys.exit(json.dumps({"ok": False, "error": "could not read video"}))
    found = sum(v is not None for v in raw_x)
    first = next((v for v in raw_x if v is not None), W / 2)
    filled, cur = [], first
    for i, v in enumerate(raw_x):
        if i in cuts and v is None:
            cur = W / 2
        cur = v if v is not None else cur
        filled.append(cur)
    dead, max_step = 0.06 * W, 0.18 * W / a.rate
    pos, path = filled[0], []
    for i, target in enumerate(filled):
        if i in cuts:
            pos = target
        elif abs(target - pos) > dead:
            step = (target - pos) * 0.35
            pos += float(np.clip(step, -max_step, max_step))
        path.append(pos)
    xs = [int(np.clip(v - cw / 2, 0, W - cw)) // 2 * 2 for v in path]

    tmp = Path(tempfile.mkdtemp())
    cmds = tmp / "crop.cmd"
    cmds.write_text("".join(f"{i / a.rate:.3f} crop x {x};\n" for i, x in enumerate(xs)))
    outw, outh = (1080, 1920) if a.aspect == "9:16" else ((1080, 1350) if a.aspect == "4:5" else (1080, 1080))
    vf = f"sendcmd=f='{cmds.as_posix()}',crop={cw}:{ch}:{xs[0]}:{y0},scale={outw}:{outh}:flags=lanczos,setsar=1"
    if a.words:
        ass = tmp / "k.ass"
        karaoke(json.loads(Path(a.words).read_text()), ass, outw, outh)
        vf += f",subtitles='{ass.as_posix()}'"
    elif a.subs:
        style = ("FontName=DejaVu Sans,FontSize=13,Bold=1,PrimaryColour=&H00FFFFFF,OutlineColour=&H90000000,"
                 f"BorderStyle=1,Outline=2,Shadow=0,MarginV={85 if a.aspect == '9:16' else 60},MarginL=30,MarginR=40")
        vf += f",subtitles='{Path(a.subs).resolve().as_posix()}':force_style='{style}'"
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", a.video, "-vf", vf,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "21", "-c:a", "aac", "-b:a", "192k",
                        "-movflags", "+faststart", a.out])
    Path(a.out).with_suffix(".crop.json").write_text(json.dumps(
        {"crop_width": cw, "crop_height": ch, "samples_per_second": a.rate, "face_found_share": round(found / n, 2),
         "scene_cuts": [round(c / a.rate, 2) for c in cuts], "x": xs}, indent=0))
    print(json.dumps({"ok": r.returncode == 0, "out": a.out, "aspect": a.aspect, "faces_found": f"{100 * found // n}%",
                      "scene_cuts": len(cuts)}))


if __name__ == "__main__":
    main()
