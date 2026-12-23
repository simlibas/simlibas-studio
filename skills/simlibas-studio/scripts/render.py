#!/usr/bin/env python3
"""Turn the rough cut from timeline.py into files: CapCut clips, an EDL, a music bed and a preview.

  python render.py LOG_DIR [--capcut] [--preview] [--edl] [--grade] [--crf 18] [--punch-in 1.15]
                           [--titles] [--music a.mp3,b.mp3] [--duck -15] [--hold 8] [--bed -9] [--lufs -14]

Reads LOG_DIR/timeline/items.json (written by timeline.py) and writes, in LOG_DIR/timeline/:
  capcut_clips/001_C011.mp4 ...  every piece in order (and rough_cut_order.txt): select all, drag into CapCut
  rough_cut.edl                  CMX3600 EDL for any editor (relink by clip name)
  music_bed.wav                  the music for the whole cut, one track per chapter, dipped under speech:
                                 put it on its own track at 0:00
  rough_cut_preview.mp4          the whole cut at 720p, with the music mixed in, levelled for YouTube
--punch-in: every other piece of a jump-cut talking clip is zoomed a little, so the cut reads as a new angle.
--titles: chapter titles from notes.json appear over the first seconds of each chapter.
"""
import argparse, json, shutil, subprocess, sys, tempfile
from pathlib import Path

import numpy as np

import argparse, json, shutil, subprocess, sys
from fractions import Fraction
from xml.sax.saxutils import escape, quoteattr

def tcode(nfr, rate):
    fps = round(rate[0] / rate[1])
    s, fr = divmod(nfr, fps)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{fr:02d}"


SR = 48000


def cut_piece(it, dst, w, h, crf, rate, grade="", zoom=1.0, title=None):
    vf = []
    if zoom > 1:
        vf.append(f"crop=iw/{zoom}:ih/{zoom}")
    vf += [f"scale={w}:{h}:force_original_aspect_ratio=decrease", *([grade] if grade else []),
           f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1", f"fps={rate[0]}/{rate[1]}"]
    if title:
        vf.append(f"drawtext=textfile='{title}':font='Sans\\:style=Bold':fontsize=h/10:fontcolor=white:"
                  "shadowcolor=black@0.6:shadowx=3:shadowy=3:x=w/18:y=h/12:"
                  "alpha='if(lt(t,0.4),t/0.4,if(lt(t,3),1,max(0,(3.5-t)/0.5)))'")
    vf.append("format=yuv420p")
    dur = (it["out"] - it["in"]) * rate[1] / rate[0]
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{it['s0']:.3f}", "-t", f"{dur:.3f}",
           "-i", str(it["path"]), "-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=48000:cl=stereo",
           "-map", "0:v:0", "-map", "0:a:0?" if it["audio"] else "1:a:0", "-vf", ",".join(vf),
           "-c:v", "libx264", "-preset", "veryfast", "-crf", str(crf), "-c:a", "aac", "-b:a", "192k",
           "-ar", "48000", "-ac", "2", "-shortest", str(dst)]
    return subprocess.run(cmd).returncode == 0


def zooms(items, z):
    out, prev, on = [], None, False
    for it in items:
        jump = prev and prev["id"] == it["id"] and it["s0"] > prev["s1"] + 0.01
        on = (not on) if jump else False
        out.append(z if (on and z > 1) else 1.0)
        prev = it
    return out


def even_out(a, lift=10.0, cut=3.0):
    """A song has quiet bars, breakdowns and a fading tail. Under talking, where the music is already low, those
    sound like the music dropping out and coming back. Pull the level of every second towards the song's median
    (at most +`lift` / -`cut` dB, changing slowly) and drop the tail that fades away."""
    if len(a) < 3 * SR:
        return a
    mono = a.mean(1).astype(np.float64)
    hop = SR // 20
    c = np.concatenate([[0.0], np.cumsum(mono ** 2)])
    at = np.arange(0, len(mono), hop)
    lo, hi = np.maximum(0, at - SR // 2), np.minimum(len(mono), at + SR // 2)
    lev = 10 * np.log10((c[hi] - c[lo]) / (hi - lo) + 1e-10)
    mid = float(np.median(lev))
    full = np.where(lev > mid - 9)[0]
    end = min(len(mono), int(at[full[-1]]) + SR // 2) if len(full) else len(mono)
    g = np.clip(mid - lev, -cut, lift)
    k = np.exp(-0.5 * (np.arange(-24, 25) / 8.0) ** 2)
    g = np.convolve(np.pad(g, 24, mode="edge"), k / k.sum(), "valid")
    gain = 10 ** (np.interp(np.arange(len(mono)), at, g) / 20)
    return (a * gain[:, None].astype(np.float32))[:end]


def load(path, even=True):
    raw = subprocess.run(["ffmpeg", "-v", "error", "-i", str(path), "-f", "f32le", "-ac", "2", "-ar", str(SR), "-"],
                         capture_output=True).stdout
    a = np.frombuffer(raw, np.float32).reshape(-1, 2)
    rms = float(np.sqrt(np.mean(a ** 2))) or 1.0
    a = a * (10 ** (-14 / 20) / rms)
    return even_out(a) if even else a


def xfade(a, b, sec):
    n = min(int(sec * SR), len(a), len(b))
    if n == 0:
        return np.concatenate([a, b])
    r = np.linspace(0, 1, n, dtype=np.float32)[:, None]
    return np.concatenate([a[:-n], a[-n:] * (1 - r) + b[:n] * r, b[n:]])


def duck_curve(total, speech, duck, bed, hold=8.0, down=1.4, up=2.2, wait=0.5):
    """Music level in dB, 100 values a second. The music goes down once before a stretch of talking and comes
    back only when nobody has spoken for `hold` seconds: it must not pump up and down in the pauses between
    sentences. Slow, even ramps (`down` s before the first word, `up` s after `wait` s of quiet)."""
    n = int(total * 100) + 1
    t = np.arange(n) / 100.0
    blocks = []
    for x, y in sorted(speech):
        if blocks and x - blocks[-1][1] < hold:
            blocks[-1][1] = max(blocks[-1][1], y)
        else:
            blocks.append([x, y])
    low = np.zeros(n)
    for x, y in blocks:
        r = np.clip((t - (x - down - 0.1)) / down, 0, 1) * np.clip(1 - (t - (y + wait)) / up, 0, 1)
        low = np.maximum(low, r * r * (3 - 2 * r))
    return (bed + (duck - bed) * low).astype(np.float32)


def music_bed(tracks, cuts, total, speech, duck, bed, hold=8.0, even=True):
    songs = [load(t, even) for t in tracks]
    bounds = sorted(set([0.0] + [c for c in cuts if 0 < c < total])) + [total]
    out, k = np.zeros((0, 2), np.float32), 0
    for s0, s1 in zip(bounds, bounds[1:]):
        need, part = int((s1 - s0 + 2) * SR), songs[k % len(songs)]
        while len(part) < need:
            k += 1
            part = xfade(part, songs[k % len(songs)], 3)
        k += 1
        part = part[:need]
        out = part[:int((s1 - s0) * SR)] if not len(out) else xfade(out, part, 2)[:int(s1 * SR)]
    out = np.pad(out, ((0, max(0, int(total * SR) - len(out))), (0, 0)))[:int(total * SR)]
    g = duck_curve(total, speech, duck, bed, hold)
    n = len(g)
    gain = 10 ** (np.interp(np.arange(len(out)) / SR, np.arange(n) / 100, g) / 20)
    fade = np.clip((total - np.arange(len(out)) / SR) / 3, 0, 1)
    return np.clip(out * (gain * fade)[:, None], -1, 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--capcut", action="store_true", help="numbered clips for CapCut")
    ap.add_argument("--preview", action="store_true", help="the whole cut as one 720p video")
    ap.add_argument("--edl", action="store_true", help="also write rough_cut.edl (CMX3600)")
    ap.add_argument("--grade", action="store_true", help="bake the colour from grade.py in")
    ap.add_argument("--crf", type=int, default=18, help="quality of the CapCut clips: 18 best, 23 faster and smaller")
    ap.add_argument("--punch-in", type=float, default=0, help="zoom for every other jump-cut piece, e.g. 1.15")
    ap.add_argument("--titles", action="store_true", help="chapter titles over the start of each chapter")
    ap.add_argument("--music", default="", help="music files, comma separated: one per chapter, in order")
    ap.add_argument("--duck", type=float, default=-15, help="music level under speech, dB (-60: no music under speech)")
    ap.add_argument("--hold", type=float, default=8.0,
                    help="the music stays down through pauses in the talking shorter than this, seconds")
    ap.add_argument("--keep-dynamics", action="store_true",
                    help="leave the songs' own quiet bars and fade-outs as they are (default: evened out)")
    ap.add_argument("--bed", type=float, default=-9, help="music level between speech, dB")
    ap.add_argument("--lufs", type=float, default=-14, help="loudness of the preview mix (YouTube: -14)")
    a = ap.parse_args()
    d = Path(a.log_dir)
    out = d / "timeline"
    ij = out / "items.json"
    if not ij.exists():
        sys.exit(json.dumps({"ok": False, "error": "run timeline.py first"}))
    tl = json.loads(ij.read_text())
    rate, (W, H), items = tuple(tl["rate"]), tl["size"], tl["items"]
    sec = lambda f: f * rate[1] / rate[0]
    total = sec(sum(it["out"] - it["in"] for it in items))
    grades = {}
    gj = d / "grade" / "grade.json"
    if a.grade and gj.exists():
        grades = {k: v["filter"] for k, v in json.loads(gj.read_text())["clips"].items()}
    zs = zooms(items, a.punch_in)
    broll = tl.get("broll", [])
    tmp = Path(tempfile.mkdtemp())
    titles = {}
    for k, it in enumerate(items):
        if a.titles and it.get("title"):
            titles[k] = tmp / f"title{k}.txt"
            titles[k].write_text(it["title"], encoding="utf-8")
    piece = lambda k, dst, w, h, crf: cut_piece(items[k], dst, w, h, crf, rate, grades.get(items[k]["id"], ""),
                                                zs[k], titles.get(k) and titles[k].as_posix())
    res = {"ok": True, "pieces": len(items), "seconds": round(total, 1)}
    if a.edl:
        edl = ["TITLE: Rough cut", "FCM: NON-DROP FRAME", ""]
        for k, it in enumerate(items, 1):
            edl += [f"{k:03d}  AX       AA/V  C        {tcode(it['in'], rate)} {tcode(it['out'], rate)} "
                    f"{tcode(it['rec'], rate)} {tcode(it['rec'] + it['out'] - it['in'], rate)}",
                    f"* FROM CLIP NAME: {it['name']}", ""]
        (out / "rough_cut.edl").write_text("\n".join(edl), encoding="utf-8")
        res["edl"] = str(out / "rough_cut.edl")
    if a.capcut:
        cdir = out / "capcut_clips"
        shutil.rmtree(cdir, ignore_errors=True)
        cdir.mkdir()
        bad = [k + 1 for k, it in enumerate(items) if not piece(k, cdir / f"{k + 1:03d}_{it['id']}.mp4", W, H, a.crf)]
        (out / "rough_cut_order.txt").write_text("".join(
            f"{k}. {it['name']}  {it['s0']:.1f}s - {it['s1']:.1f}s  {it['desc']}\n" for k, it in enumerate(items, 1)),
            encoding="utf-8")
        res["capcut_clips"] = str(cdir)
        if broll:
            bdir = out / "capcut_broll"
            shutil.rmtree(bdir, ignore_errors=True)
            bdir.mkdir()
            for k, b in enumerate(broll, 1):
                t0 = sec(b["rec"])
                cut_piece(b, bdir / f"B{k:02d}_at_{int(t0 // 60):02d}m{t0 % 60:04.1f}s_{b['id']}.mp4", W, H, a.crf, rate,
                          grades.get(b["id"], ""))
            res["capcut_broll"] = str(bdir)
        if bad:
            res["failed"] = bad
    bed = None
    if a.music:
        clips = {c["id"]: c for c in json.loads((d / "clips.json").read_text())["clips"]}
        speech = []
        for it in items:
            t0 = sec(it["rec"])
            for x, y in ((clips.get(it["id"]) or {}).get("audio") or {}).get("speech_segments") or []:
                if x < it["s1"] and y > it["s0"]:
                    speech.append((t0 + max(x, it["s0"]) - it["s0"], t0 + min(y, it["s1"]) - it["s0"]))
        cuts = [sec(it["rec"]) for it in items if it.get("title")]
        tracks = [t.strip() for t in a.music.split(",") if t.strip()]
        missing = [t for t in tracks if not Path(t).exists()]
        if missing:
            sys.exit(json.dumps({"ok": False, "error": f"music not found: {missing}"}))
        mix = music_bed(tracks, cuts, total, speech, a.duck, a.bed, a.hold, not a.keep_dynamics)
        bed = out / "music_bed.wav"
        subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(SR), "-ac", "2", "-i", "-",
                        "-c:a", "pcm_s16le", str(bed)], input=mix.astype(np.float32).tobytes())
        res.update(music_bed=str(bed), sections=len(cuts) + 1)
    if a.preview and items:
        parts, starts, t = [], [], 0.0
        for k in range(len(items)):
            pt = tmp / f"{k:04d}.ts"
            starts.append(t)
            if piece(k, pt, 1280, 720, 24):
                parts.append(pt)
                t += float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                                           str(pt)], capture_output=True, text=True).stdout)
        (tmp / "l.txt").write_text("".join(f"file '{x}'\n" for x in parts))
        preview = out / "rough_cut_preview.mp4"
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-fflags", "+genpts", "-f", "concat",
               "-safe", "0", "-i", str(tmp / "l.txt")]
        graph, last = [], "0:v"
        for k, b in enumerate(broll, 1):
            bt = tmp / f"b{k:04d}.mp4"
            if cut_piece(b, bt, 1280, 720, 20, rate, grades.get(b["id"], "")):
                cmd += ["-i", str(bt)]
                n = cmd.count("-i") - 1
                at = max(j for j, it in enumerate(items) if it["rec"] <= b["rec"])
                at = starts[at] + sec(b["rec"] - items[at]["rec"])
                graph += [f"[{n}:v]setpts=PTS-STARTPTS+{at:.4f}/TB[b{k}]",
                          f"[{last}][b{k}]overlay=eof_action=pass[v{k}]"]
                last = f"v{k}"
        loud = f"loudnorm=I={a.lufs}:TP=-1.5:LRA=11[a]"
        if bed:
            cmd += ["-i", str(bed)]
            graph.append(f"[0:a][{cmd.count('-i') - 1}:a]amix=inputs=2:duration=first:normalize=0,{loud}")
        else:
            graph.append(f"[0:a]{loud}")
        cmd += ["-filter_complex", ";".join(graph), "-map", "0:v" if last == "0:v" else f"[{last}]", "-map", "[a]"]
        cmd += ["-c:v", "libx264", "-preset", "veryfast", "-crf", "23", "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
                "-movflags", "+faststart", str(preview)]
        subprocess.run(cmd)
        res["preview"] = str(preview)
    shutil.rmtree(tmp, ignore_errors=True)
    print(json.dumps(res, ensure_ascii=False))


if __name__ == "__main__":
    main()
