#!/usr/bin/env python3
"""Turn clips.json (from scan.py) and notes.json (written by Claude after looking
at the contact sheets) into a footage log, a selects list and, on request, a
quick selects reel to watch before editing.

Usage:
  python report.py LOG_DIR [--reel] [--reel-max 4] [--lang tr|en]
LOG_DIR is the _footage_log folder that scan.py wrote. notes.json must be in it.
"""
import argparse, csv, json, subprocess, sys, tempfile
from pathlib import Path

T = {
    "tr": {"title": "Ham görüntü kaydı", "clips": "klip", "total": "toplam", "flagged": "sorunlu",
           "seq": "Önerilen kaba kurgu sırası", "selects": "Seçilenler", "all": "Tüm klipler",
           "skip": "Kullanılmayacaklar", "cols": ["ID", "Dosya", "Süre", "Plan", "Kamera", "Puan", "Rol",
                                                 "Açıklama", "Etiketler", "En iyi giriş", "En iyi çıkış",
                                                 "Kullanılabilir %", "Uyarılar"],
           "reel": "Seçme reel'i", "spoken": "Konuşulanlar (otomatik yazıya döküm, kontrol edin)", "adj": "Kesim noktası düzeltilenler",
           "why": {"trimmed around a sudden camera move": "ani kamera hareketi dışarıda bırakıldı",
                   "in point moved to the start of a sentence": "giriş cümle başına alındı",
                   "half sentence at the start dropped": "baştaki yarım cümle çıkarıldı",
                   "out point moved to the end of a sentence": "çıkış cümle sonuna alındı",
                   "half sentence at the end dropped": "sondaki yarım cümle çıkarıldı",
                   "camera moves throughout: no clean piece": "kamera baştan sona hareketli, temiz parça yok (reel'e alınmadı)",
                   "talking runs through the whole clip": "konuşma klip boyunca sürüyor, kesim temiz görüntüye göre yapıldı",
                   "too shaky overall: left out": "genel olarak titrek, reel'e alınmadı"}},
    "en": {"title": "Footage log", "clips": "clips", "total": "total", "flagged": "flagged",
           "seq": "Suggested rough-cut order", "selects": "Selects", "all": "All clips",
           "skip": "Skip", "cols": ["ID", "File", "Length", "Shot", "Camera", "Rating", "Role",
                                    "Description", "Tags", "Best in", "Best out", "Usable %", "Flags"],
           "reel": "Selects reel"},
}


def srt_ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


def tc(sec):
    sec = float(sec or 0)
    return f"{int(sec // 60):02d}:{sec % 60:04.1f}"



def overlaps(a, b, ranges):
    return [r for r in ranges if r[0] < b and r[1] > a]


def by_sentence(clips, subs):
    for c in clips:
        words = (subs.get(c["id"]) or {}).get("words") or []
        ends = [(w["e"] + n["s"]) / 2 for w, n in zip(words, words[1:]) if w["w"].rstrip().endswith((".", "?", "!"))]
        out = []
        for s0, s1 in (c.get("audio") or {}).get("speech_segments") or []:
            for e in ends:
                if s0 + 0.3 < e < s1 - 0.3:
                    out.append([s0, e]); s0 = e
            out.append([s0, s1])
        if out:
            c["audio"]["speech_segments"] = out


def clean_pieces(a, b, bad):
    pieces, cur = [], a
    for x0, x1 in sorted(bad):
        if x1 <= a or x0 >= b:
            continue
        if x0 > cur:
            pieces.append((cur, x0))
        cur = max(cur, x1)
    if cur < b:
        pieces.append((cur, b))
    return pieces


def get_style(a, notes):
    return (getattr(a, "style", None) or notes.get("style") or "doc").lower()


def snap_cut(c, a, b, keep_shaky=False):
    dur = float(c.get("duration") or b)
    speech = [tuple(x) for x in ((c.get("audio") or {}).get("speech_segments") or [])]
    bad = [(x[0], x[1]) for x in c.get("bad_ranges", []) if x[2] in ("sudden move", "shake")]
    notes = []
    a, b = max(0.0, float(a)), min(dur, float(b))
    if keep_shaky:
        if overlaps(a, b, bad):
            notes.append("handheld while talking: kept whole, shake is only a warning")
        bad = []
    clean_ok = True
    if bad and (c.get("quality") or {}).get("shaky_share", 0) > 0.25:
        best = max(clean_pieces(a, b, bad), key=lambda p: p[1] - p[0], default=None)
        if not best or best[1] - best[0] < 2.0:
            notes.append("too shaky: no steady moment of 2 s, left out")
            return round(a, 2), round(b, 2), notes, False
        if best != (a, b):
            a, b = best
            notes.append("shaky clip: kept its steady moment")
    if overlaps(a, b, bad):
        best = max(clean_pieces(a, b, bad), key=lambda p: p[1] - p[0], default=None)
        if best and best[1] - best[0] >= 1.0:
            a, b = best
            notes.append("trimmed around a sudden camera move")
        else:
            clean_ok = False
            notes.append("camera moves throughout: no clean piece")
    for s0, s1 in speech:
        if s0 < a < s1:
            na = max(0.0, s0 - 0.15)
            if not overlaps(na, a, bad) and a - na <= 4.0:
                a = na; notes.append("in point moved to the start of a sentence")
            elif min(s1 + 0.1, b) <= b - 1.0:
                a = min(s1 + 0.1, b); notes.append("half sentence at the start dropped")
            else:
                notes.append("talking runs through the whole clip")
        if s0 < b < s1:
            nb = min(dur, s1 + 0.15)
            if not overlaps(b, nb, bad) and nb - b <= 6.0:
                b = nb; notes.append("out point moved to the end of a sentence")
            elif max(s0 - 0.1, a) >= a + 1.0:
                b = max(s0 - 0.1, a); notes.append("half sentence at the end dropped")
            else:
                notes.append("talking runs through the whole clip")
    return round(a, 2), round(b, 2), notes, clean_ok


def reel_window(c, a, b, cap_quiet, cap_talk):
    speech = [tuple(x) for x in ((c.get("audio") or {}).get("speech_segments") or [])]
    talk = [x for x in speech if x[0] < b and x[1] > a]
    if not talk:
        return a, min(b, a + cap_quiet)
    if b - a <= cap_talk:
        return a, b
    ends = [x[1] + 0.15 for x in talk if x[1] + 0.15 <= a + cap_talk]
    return a, min(b, max(ends) if ends else talk[0][1] + 0.15)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--reel", action="store_true", help="also render selects_reel.mp4 (720p)")
    ap.add_argument("--reel-max", type=float, default=4.0, help="max seconds per quiet clip in the reel")
    ap.add_argument("--reel-max-talk", type=float, default=12.0, help="max seconds per clip with speech (whole sentences)")
    ap.add_argument("--clean", action="store_true", help="use the cleaned audio from clean_audio.py in the reel")
    ap.add_argument("--stabilize", action="store_true", help="smooth out handheld micro-shake in the reel (ffmpeg vidstab)")
    ap.add_argument("--grade", action="store_true", help="apply the colour match / look from grade.py in the reel")
    ap.add_argument("--subs", action="store_true", help="burn subtitles from subtitles.py into the reel and write selects_reel.srt")
    ap.add_argument("--subs-lang", default="", help="language to burn (e.g. en, de); default: the spoken language")
    ap.add_argument("--subs-min-conf", type=float, default=0.75,
                    help="burn only clips whose transcript confidence is at least this (others stay in the .srt for checking)")
    ap.add_argument("--lang", default="tr", choices=["tr", "en"])
    ap.add_argument("--style", choices=["doc", "vlog"], help="vlog: handheld talking is kept (default: notes.json style)")
    a = ap.parse_args()
    t = T[a.lang]
    d = Path(a.log_dir)
    data = json.loads((d / "clips.json").read_text())
    npath = d / "notes.json"
    if not npath.exists():
        sys.exit(json.dumps({"ok": False, "error": "notes.json missing: write it after viewing the contact sheets"}))
    notes = json.loads(npath.read_text())
    per = notes.get("clips", {})
    style = get_style(a, notes)
    if (d / "subs" / "subs.json").exists():
        by_sentence(data["clips"], json.loads((d / "subs" / "subs.json").read_text()))
    clips = data["clips"]
    byid = {c["id"]: c for c in clips}

    subs = {}
    sj = d / "subs" / "subs.json"
    if sj.exists():
        subs = json.loads(sj.read_text())
    rows, adjusted = [], {}
    for c in clips:
        n = per.get(c["id"], {})
        q = c.get("quality", {})
        seg = (c.get("usable_segments") or [{}])[0]
        rows.append({
            "id": c["id"], "file": c["file"], "dur": c.get("duration", 0),
            "shot": n.get("shot", ""), "camera": c.get("camera", ""), "rating": n.get("rating", ""),
            "role": n.get("role", ""), "desc": n.get("desc", ""), "tags": ", ".join(n.get("tags", [])),
            "in": 0, "out": 0,
            "usable": int(round(100 * q.get("usable_share", 0))), "flags": "; ".join(c.get("flags", [])),
        })
        a0 = n.get("best_in", seg.get("in", 0)); b0 = n.get("best_out", seg.get("out", c.get("duration", 0)))
        talking = any(x[0] < b0 and x[1] > a0 for x in ((c.get("audio") or {}).get("speech_segments") or []))
        to_cam = n.get("role") in (None, "talking") or n.get("shot") == "selfie"
        keep = bool(n.get("segments")) or (style == "vlog" and talking and to_cam)
        rows[-1]["in"], rows[-1]["out"], why, rows[-1]["clean_ok"] = snap_cut(c, a0, b0, keep)
        if why:
            adjusted[c["id"]] = sorted(set(why))

    with open(d / "footage_log.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.writer(f)
        w.writerow(t["cols"])
        for r in rows:
            w.writerow([r["id"], r["file"], tc(r["dur"]), r["shot"], r["camera"], r["rating"], r["role"],
                        r["desc"], r["tags"], tc(r["in"]), tc(r["out"]), r["usable"], r["flags"]])

    s = data["summary"]
    seq = [i for i in notes.get("sequence", []) if i in byid]
    lines = [f"# {notes.get('title') or t['title']}", "",
             f"{s['clips']} {t['clips']} · {t['total']} {tc(s['total_seconds'])} · {t['flagged']}: {s['flagged']}", ""]
    if notes.get("summary"):
        lines += [notes["summary"], ""]
    if seq:
        lines += [f"## {t['seq']}", ""]
        for k, i in enumerate(seq, 1):
            r = next(x for x in rows if x["id"] == i)
            lines.append(f"{k}. **{i}** {r['file']} [{tc(r['in'])}–{tc(r['out'])}] {r['role']} · {r['desc']}")
        lines.append("")
    sel = [r for r in rows if str(r["rating"]).isdigit() and int(r["rating"]) >= 4]
    if sel:
        lines += [f"## {t['selects']}", ""]
        for r in sorted(sel, key=lambda r: -int(r["rating"])):
            lines.append(f"- **{r['id']}** ({'★' * int(r['rating'])}) {r['file']} [{tc(r['in'])}–{tc(r['out'])}] {r['desc']}")
        lines.append("")
    lines += [f"## {t['all']}", "", "| " + " | ".join(t["cols"][:9]) + " |", "|" + "---|" * 9]
    for r in rows:
        lines.append(f"| {r['id']} | {r['file']} | {tc(r['dur'])} | {r['shot']} | {r['camera']} | {r['rating']} | "
                     f"{r['role']} | {r['desc'].replace('|', '/')} | {r['tags']} |")
    skip = [r for r in rows if r["role"] == "skip"]
    if skip:
        lines += ["", f"## {t['skip']}", ""] + [f"- {r['id']} {r['file']}: {r['flags'] or r['desc']}" for r in skip]
    (d / "footage_log.md").write_text("\n".join(lines) + "\n", encoding="utf-8")

    spoken = [(k, v) for k, v in subs.items() if v.get("text")]
    if spoken:
        with open(d / "footage_log.md", "a", encoding="utf-8") as f:
            f.write("\n".join(["", f"## {t.get('spoken', 'Spoken words')}", ""] +
                               [f"- **{k}** ({v.get('language', '?')}, %{int(100 * (v.get('confidence') or 0))}): {v['text']}" for k, v in spoken]) + "\n")
    if adjusted:
        lines_adj = ["", f"## {t.get('adj', 'Cut points adjusted')}", ""] + [f"- {k}: {', '.join(t.get('why', {}).get(x, x) for x in v)}" for k, v in adjusted.items()]
        with open(d / "footage_log.md", "a", encoding="utf-8") as f:
            f.write("\n".join(lines_adj) + "\n")
    out = {"ok": True, "adjusted": adjusted, "log_md": str(d / "footage_log.md"), "log_csv": str(d / "footage_log.csv")}

    if a.reel:
        order = seq or [r["id"] for r in sorted(sel, key=lambda r: -int(r["rating"]))]
        if not order:
            out["reel"] = "skipped: no sequence and no 4-5 star clips"
        else:
            cleaned = {}
            cj = d / "clean" / "clean.json"
            if a.clean and cj.exists():
                cleaned = {k: v["file"] for k, v in json.loads(cj.read_text()).items() if v.get("ok")}
            grades = {}
            gj = d / "grade" / "grade.json"
            if a.grade and gj.exists():
                grades = {k: v["filter"] for k, v in json.loads(gj.read_text())["clips"].items()}
            tmp = Path(tempfile.mkdtemp())
            parts, reel_cues, t0 = [], [], 0.0
            left_out = [i for i in order if not next(x for x in rows if x["id"] == i)["clean_ok"]]
            order = [i for i in order if i not in left_out]
            out["left_out_of_reel"] = left_out
            for k, i in enumerate(order):
                c = byid[i]; r = next(x for x in rows if x["id"] == i)
                start, end = reel_window(c, float(r["in"] or 0), float(r["out"] or c["duration"]), a.reel_max, a.reel_max_talk)
                dur = max(0.5, end - start)
                part = tmp / f"{k:03d}.mp4"
                label = f"{i}  {tc(start)}".replace(":", r"\:")
                pre = []
                if a.stabilize:
                    trf = tmp / f"{k:03d}.trf"
                    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.2f}",
                                    "-t", f"{dur:.2f}", "-i", c["path"], "-vf",
                                    f"vidstabdetect=shakiness=6:accuracy=15:result={trf.as_posix()}", "-f", "null", "-"])
                    if trf.exists():
                        pre.append(f"vidstabtransform=input={trf.as_posix()}:smoothing=15:zoom=0:optzoom=1:interpol=bicubic,"
                                   "unsharp=5:5:0.5")
                if grades.get(i):
                    pre.append(grades[i])
                vf = ",".join(pre + [
                    "scale=1280:720:force_original_aspect_ratio=decrease,pad=1280:720:(ow-iw)/2:(oh-ih)/2,setsar=1",
                    f"drawtext=text='{label}':x=20:y=20:fontsize=28:fontcolor=white:box=1:boxcolor=black@0.6:boxborderw=8",
                    "fps=30"])
                src_a = cleaned.get(i) if a.clean else None
                cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start:.2f}", "-t", f"{dur:.2f}",
                       "-i", c["path"], "-f", "lavfi", "-t", f"{dur:.2f}", "-i", "anullsrc=r=48000:cl=stereo"]
                if src_a:
                    cmd += ["-ss", f"{start:.2f}", "-t", f"{dur:.2f}", "-i", src_a]
                cmd += ["-vf", vf, "-map", "0:v:0",
                        "-map", "2:a:0" if src_a else ("0:a:0?" if c.get("has_audio") else "1:a:0"),
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "26", "-c:a", "aac", "-ar", "48000", "-ac", "2",
                        "-shortest", str(part)]
                if subprocess.run(cmd).returncode == 0:
                    parts.append(part)
                    sconf = (subs.get(i) or {}).get("confidence") or 0
                    trs = (subs.get(i) or {}).get("translations", {})
                    for j, q in enumerate((subs.get(i) or {}).get("cues", [])):
                        s0, s1 = max(q["start"], start), min(q["end"], end)
                        if s1 - s0 >= 0.4:
                            texts = {"src": q["text"]}
                            for lg, cl in trs.items():
                                if j < len(cl):
                                    texts[lg] = cl[j]["text"]
                            reel_cues.append({"start": round(t0 + s0 - start, 2), "end": round(t0 + s1 - start, 2),
                                              "text": texts.get(a.subs_lang or "src", q["text"]), "texts": texts,
                                              "burn": sconf >= a.subs_min_conf})
                    t0 += float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of",
                                                "csv=p=0", str(part)], capture_output=True, text=True).stdout.strip() or dur)
            lst = tmp / "list.txt"
            lst.write_text("".join(f"file '{p}'\n" for p in parts))
            reel = d / "selects_reel.mp4"
            burn = [q for q in reel_cues if q["burn"]]
            joined = tmp / "joined.mp4" if (a.subs and burn) else reel
            subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0",
                            "-i", str(lst), "-c", "copy", str(joined)])
            if a.subs and reel_cues:
                srt = d / "selects_reel.srt"
                srt.write_text("".join(f"{n}\n{srt_ts(q['start'])} --> {srt_ts(q['end'])}\n{q['text']}\n\n"
                                       for n, q in enumerate(reel_cues, 1)), encoding="utf-8")
                out["reel_srt"] = str(srt)
                out["subs_not_burned_low_confidence"] = len(reel_cues) - len(burn)
                langs = sorted({lg for q in reel_cues for lg in q["texts"] if lg != "src"})
                for lg in langs:
                    f = d / f"selects_reel.{lg}.srt"
                    f.write_text("".join(f"{n}\n{srt_ts(q['start'])} --> {srt_ts(q['end'])}\n{q['texts'].get(lg, q['texts']['src'])}\n\n"
                                         for n, q in enumerate(reel_cues, 1)), encoding="utf-8")
                out["reel_srt_languages"] = langs
            if a.subs and burn:
                bsrt = tmp / "burn.srt"
                bsrt.write_text("".join(f"{n}\n{srt_ts(q['start'])} --> {srt_ts(q['end'])}\n{q['text']}\n\n"
                                        for n, q in enumerate(burn, 1)), encoding="utf-8")
                style = "FontName=DejaVu Sans,FontSize=20,PrimaryColour=&H00FFFFFF,OutlineColour=&H80000000,BorderStyle=1,Outline=2,Shadow=0,MarginV=36"
                subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(joined), "-vf",
                                f"subtitles={bsrt.as_posix()}:force_style='{style}'", "-c:v", "libx264", "-preset",
                                "veryfast", "-crf", "24", "-c:a", "copy", str(reel)])
            out["reel"] = str(reel) if reel.exists() else "failed"
    print(json.dumps(out, ensure_ascii=False))


if __name__ == "__main__":
    main()
