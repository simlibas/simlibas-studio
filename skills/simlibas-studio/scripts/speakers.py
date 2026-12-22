#!/usr/bin/env python3
"""Tell the interviewer from the interviewee, so the questions can be cut and only the answers stay.

  python speakers.py LOG_DIR [--clips C001] [--min-gap-db 4]

Needs subtitles.py first. For every sentence of a talking clip it measures, on the ORIGINAL sound:
  - loudness: the person on camera wears the mic or sits near it; the interviewer behind the camera is
    usually several dB quieter;
  - voice pitch;
  - whether the sentence is a question ("?" in the transcript).
It splits the sentences into two voices and calls the one that talks most the interviewee. If the two voices
are too alike to separate safely (less than --min-gap-db apart in loudness and close in pitch) it says so and
marks nothing, so nothing is cut by mistake.

Writes LOG_DIR/subs/speakers.json. tighten.py --drop-interviewer then cuts the interviewer's sentences, and the
timeline and subtitles follow.
"""
import argparse, json, subprocess, sys
from pathlib import Path

import numpy as np

SR = 16000


def pcm(path):
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                          "-ar", str(SR), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


def sentences(words):
    out, cur = [], []
    for i, w in enumerate(words):
        cur.append(w)
        nxt = words[i + 1] if i + 1 < len(words) else None
        if w["w"].rstrip().endswith((".", "?", "!", "…")) or not nxt or nxt["s"] - w["e"] > 1.0:
            out.append(cur); cur = []
    return out


def voice_features(x, a, b):
    seg = x[int(a * SR):int(b * SR)]
    if seg.size < SR // 5:
        return None
    fr = seg[: len(seg) // 320 * 320].reshape(-1, 320)
    e = np.sqrt((fr ** 2).mean(1)) + 1e-9
    loud = 20 * np.log10(np.percentile(e, 80))
    f0s = []
    for k in range(0, len(seg) - 640, 800):
        f = seg[k:k + 640] - seg[k:k + 640].mean()
        ac = np.correlate(f, f, "full")[639:]
        lo, hi = SR // 400, SR // 70
        if ac[0] <= 0:
            continue
        lag = lo + int(np.argmax(ac[lo:hi]))
        if ac[lag] / ac[0] > 0.45:
            f0s.append(SR / lag)
    return loud, (float(np.median(f0s)) if len(f0s) >= 3 else None)


def two_means(v, iters=30):
    c = np.array([v.min(0), v.max(0)], dtype=float)
    lab = np.zeros(len(v), int)
    for _ in range(iters):
        d = ((v[:, None, :] - c[None]) ** 2).sum(-1)
        lab = d.argmin(1)
        for k in (0, 1):
            if (lab == k).any():
                c[k] = v[lab == k].mean(0)
    return lab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--clips", default="")
    ap.add_argument("--min-gap-db", type=float, default=4.0)
    a = ap.parse_args()
    d = Path(a.log_dir)
    clips = {c["id"]: c for c in json.loads((d / "clips.json").read_text())["clips"]}
    sj = d / "subs" / "subs.json"
    if not sj.exists():
        sys.exit(json.dumps({"ok": False, "error": "run subtitles.py first"}))
    subs = json.loads(sj.read_text())
    want = {x.strip() for x in a.clips.split(",") if x.strip()} or {k for k, v in subs.items() if v.get("words")}
    res = {}
    for cid in sorted(want):
        c, s = clips.get(cid), subs.get(cid) or {}
        if not c or not s.get("words"):
            continue
        x = pcm(c["path"])
        rows = []
        for sent in sentences(s["words"]):
            a0, b0 = sent[0]["s"], sent[-1]["e"]
            f = voice_features(x, a0, b0)
            if f is None:
                continue
            text = " ".join(w["w"] for w in sent)
            rows.append({"start": round(a0, 2), "end": round(b0, 2), "text": text,
                         "question": text.rstrip().endswith("?"), "loud_db": round(float(f[0]), 1),
                         "pitch": round(float(f[1])) if f[1] else None})
        if len(rows) < 3:
            res[cid] = {"separable": False, "reason": "too few sentences", "segments": []}
            continue
        pitches = [r["pitch"] for r in rows if r["pitch"]]
        pmed = float(np.median(pitches)) if pitches else 150.0
        v = np.array([[r["loud_db"] / 3.0, ((r["pitch"] or pmed) - pmed) / 40.0] for r in rows])
        lab = two_means(v)
        dur = [sum(r["end"] - r["start"] for r, l in zip(rows, lab) if l == k) for k in (0, 1)]
        main_k = int(np.argmax(dur))
        loud = [np.mean([r["loud_db"] for r, l in zip(rows, lab) if l == k] or [0]) for k in (0, 1)]
        pit = [np.median([r["pitch"] for r, l in zip(rows, lab) if l == k and r["pitch"]] or [pmed]) for k in (0, 1)]
        gap_db, gap_hz = abs(loud[0] - loud[1]), abs(pit[0] - pit[1])
        q_other = sum(r["question"] for r, l in zip(rows, lab) if l != main_k)
        q_main = sum(r["question"] for r, l in zip(rows, lab) if l == main_k)
        separable = (gap_db >= a.min_gap_db or gap_hz >= 40) and (lab != main_k).any()
        for r, l in zip(rows, lab):
            r["speaker"] = "interviewee" if (l == main_k or not separable) else "interviewer"
        res[cid] = {"separable": bool(separable), "loudness_gap_db": round(float(gap_db), 1), "pitch_gap_hz": round(float(gap_hz)),
                    "interviewer_questions": int(q_other), "interviewee_questions": int(q_main),
                    "interviewer_seconds": round(sum(r["end"] - r["start"] for r in rows if r["speaker"] == "interviewer"), 1),
                    "segments": rows}
        if not separable:
            res[cid]["reason"] = "the two voices are too alike to separate safely; nothing marked"
    (d / "subs" / "speakers.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "json": str(d / "subs" / "speakers.json"),
                      "clips": {k: {kk: vv for kk, vv in v.items() if kk != "segments"} for k, v in res.items()}},
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
