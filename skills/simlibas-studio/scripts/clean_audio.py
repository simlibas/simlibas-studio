#!/usr/bin/env python3
"""Clean the sound of clips where people talk: wind rumble, hiss, engine and crowd noise.

  python clean_audio.py LOG_DIR [--clips C002,C005 | --all] [--strength light|medium|strong] [--no-level]

Reads LOG_DIR/clips.json from scan.py. By default it cleans only the clips with voices
(speech on at least 10% of the clip), because on quiet B-roll the "noise" is usually the
atmosphere an editor wants to keep (wind, birds, water).

For each clip it writes LOG_DIR/clean/<id>_<name>_clean.mp4: the picture is copied untouched,
only the sound is rebuilt:
  1. high-pass at 80 Hz: removes wind rumble and handling thumps under the voice
  2. RNNoise speech model (downloaded once, sh.rnnn): removes steady and changing noise around speech
  3. FFT denoise with noise tracking: removes the remaining hiss
  4. loudness levelling to -16 LUFS (social media / YouTube level), unless --no-level

It also measures, before and after, how loud the voices and the gaps between them are,
and writes LOG_DIR/clean/clean.json. report.py --reel --clean uses these files in the reel.
"""
import argparse, json, math, subprocess, sys
from pathlib import Path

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




STRENGTH = {
    "light": (0.6, 8),
    "medium": (0.85, 14),
    "strong": (1.0, 22),
}


def pcm(path, sr=16000):
    p = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                        "-ar", str(sr), "-f", "s16le", "-"], capture_output=True)
    return np.frombuffer(p.stdout, np.int16).astype(np.float32) / 32768.0


def level(x, ranges, sr=16000):
    parts = [x[int(a * sr):int(b * sr)] for a, b in ranges if b > a]
    parts = [q for q in parts if q.size]
    if not parts:
        return None
    y = np.concatenate(parts)
    return round(20 * math.log10(float(np.sqrt(np.mean(y ** 2))) + 1e-9), 1)


def gaps(speech, dur):
    out, cur = [], 0.0
    for a, b in speech:
        if a - cur > 0.3:
            out.append((cur + 0.1, a - 0.1))
        cur = b
    if dur - cur > 0.3:
        out.append((cur + 0.1, dur))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--clips", default="", help="comma separated clip ids, e.g. C002,C005")
    ap.add_argument("--all", action="store_true", help="clean every clip that has sound")
    ap.add_argument("--strength", default="medium", choices=list(STRENGTH))
    ap.add_argument("--no-level", action="store_true", help="do not level loudness")
    ap.add_argument("--lufs", type=float, default=-16, help="speech level; the final mix with music goes to -14 (YouTube)")
    a = ap.parse_args()

    d = Path(a.log_dir)
    clips = json.loads((d / "clips.json").read_text())["clips"]
    want = {x.strip() for x in a.clips.split(",") if x.strip()}
    todo = []
    for c in clips:
        au = c.get("audio") or {}
        if not c.get("has_audio"):
            continue
        if want:
            if c["id"] in want:
                todo.append(c)
        elif a.all or (isinstance(au.get("speech_share"), float) and au["speech_share"] >= 0.1):
            todo.append(c)
    if not todo:
        sys.exit(json.dumps({"ok": False, "error": "no clips to clean (no voices found; use --all or --clips)"}))

    out_dir = d / "clean"
    out_dir.mkdir(exist_ok=True)
    mix, nr = STRENGTH[a.strength]
    chain = ["highpass=f=80"]
    try:
        rn = model_path("sh.rnnn")
        chain.append(f"arnndn=m='{rn.as_posix()}':mix={mix}")
    except Exception as e:
        print(f"RNNoise model unavailable ({e}); using FFT denoise only", file=sys.stderr)
    chain.append(f"afftdn=nr={nr}:nf=-50:tn=1")
    if not a.no_level:
        chain.append(f"loudnorm=I={a.lufs}:TP=-1.5:LRA=11")
    chain.append("aresample=48000")
    af = ",".join(chain)

    report = {}
    cj = out_dir / "clean.json"
    if cj.exists():
        report = json.loads(cj.read_text())
    for c in todo:
        src = Path(c["path"])
        dst = out_dir / f"{c['id']}_{src.stem}_clean.mp4"
        print(f"cleaning {c['id']} {src.name}", file=sys.stderr)
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src), "-map", "0:v:0?", "-map", "0:a:0",
               "-c:v", "copy", "-af", af, "-c:a", "aac", "-b:a", "192k", "-ac", "2", "-movflags", "+faststart", str(dst)]
        ok = subprocess.run(cmd).returncode == 0 and dst.exists()
        rec = {"ok": ok, "file": str(dst), "strength": a.strength, "levelled": not a.no_level}
        if ok:
            speech = [tuple(x) for x in ((c.get("audio") or {}).get("speech_segments") or [])]
            g = gaps(speech, float(c.get("duration") or 0))
            x0, x1 = pcm(src), pcm(dst)
            rec.update({"voice_db_before": level(x0, speech), "voice_db_after": level(x1, speech),
                        "gap_noise_db_before": level(x0, g), "gap_noise_db_after": level(x1, g)})
            vb, va, nb, na = (rec["voice_db_before"], rec["voice_db_after"],
                              rec["gap_noise_db_before"], rec["gap_noise_db_after"])
            if None not in (vb, va, nb, na):
                rec["voice_over_noise_db_before"] = round(vb - nb, 1)
                rec["voice_over_noise_db_after"] = round(va - na, 1)
        report[c["id"]] = rec
    cj.write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "cleaned": [k for k, v in report.items() if v.get("ok")], "json": str(cj),
                      "details": report}, ensure_ascii=False))


if __name__ == "__main__":
    main()
