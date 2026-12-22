#!/usr/bin/env python3
"""Tighten talking clips: cut filler sounds (eee, ııı, um, uh), stutters and long pauses.

  python tighten.py LOG_DIR [--clips C001] [--pause 0.7] [--keep 0.25] [--style vlog] [--no-stutter] [--strong]
                            [--drop-interviewer] [--render]

Needs subtitles.py first (it keeps the fillers in the word list). For each clip writes, in LOG_DIR/tight/:
  <id>_cuts.json     every removed range with its reason (filler, stutter, pause), for checking
  <id>_tight.fcpxml  the tightened clip as a timeline of jump cuts (Final Cut, DaVinci Resolve)
  <id>_tight.edl     the same as an EDL (Premiere, any editor)
  <id>_tight.srt     subtitles moved to the new timing
  <id>_tight.mp4     (with --render) a rendered preview with tiny audio fades on every cut
Fillers are only cut where Whisper heard them as separate words; --strong also cuts "şey", "yani", "like"
when they stand alone. The cut list is a suggestion: an editor may want some pauses back for rhythm.
"""
import argparse, json, re, subprocess, sys
from pathlib import Path

import argparse, json, shutil, subprocess, sys
from fractions import Fraction
from xml.sax.saxutils import escape, quoteattr
import argparse, json, re, sys

RATES = {23.98: (24000, 1001), 23.976: (24000, 1001), 29.97: (30000, 1001), 59.94: (60000, 1001), 47.95: (48000, 1001)}


def rate_of(fps):
    for k, v in RATES.items():
        if abs(fps - k) < 0.02:
            return v
    return (int(round(fps or 25)), 1)


def frames(sec, rate):
    return int(round(sec * rate[0] / rate[1]))


def rt(nfr, rate):
    f = Fraction(nfr * rate[1], rate[0])
    return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


def tcode(nfr, rate):
    fps = round(rate[0] / rate[1])
    s, fr = divmod(nfr, fps)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}:{fr:02d}"


def srt_ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


MAX_CHARS, MAX_LINES, MAX_DUR, MIN_DUR = 42, 2, 6.0, 1.0


def wrap(words):
    lines, cur = [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > MAX_CHARS:
            lines.append(cur); cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return lines


FILLER_WORDS = {"e", "ee", "eee", "eeee", "eh", "ı", "ıı", "ııı", "ıııı", "ıh", "ıhm", "ım", "ımm", "hm", "hmm",
                "mm", "um", "umm", "uh", "uhh", "uhm", "er", "erm", "ehm", "äh", "ähm", "euh"}


def _plain(w):
    return "".join(ch for ch in w.lower() if ch.isalnum())


def _fits(ws):
    return len(wrap([x["w"] for x in ws])) <= MAX_LINES and (ws[-1]["e"] - ws[0]["s"]) <= MAX_DUR


def _split(ws):
    if len(ws) < 2 or _fits(ws):
        return [ws]
    n = len(ws)
    best, score = None, 1e9
    for i in range(1, n):
        left = " ".join(x["w"] for x in ws[:i]); right = " ".join(x["w"] for x in ws[i:])
        sc = abs(len(left) - len(right))
        if ws[i - 1]["w"].endswith((",", ";", ":", "…", "-")):
            sc -= 25
        gap = ws[i]["s"] - ws[i - 1]["e"]
        sc -= min(gap, 0.6) * 30
        if len(ws[i]["w"]) <= 2 and not ws[i - 1]["w"].endswith(","):
            sc += 6
        if sc < score:
            best, score = i, sc
    return _split(ws[:best]) + _split(ws[best:])


def cues_from_words(words):
    shown = [w for w in words if _plain(w["w"]) not in FILLER_WORDS]
    sentences, cur = [], []
    for i, w in enumerate(shown):
        cur.append(w)
        nxt = shown[i + 1] if i + 1 < len(shown) else None
        if w["w"].endswith((".", "?", "!", "…")) or not nxt or nxt["s"] - w["e"] > 1.2:
            sentences.append(cur); cur = []
    pieces = [pc for sent in sentences for pc in _split(sent)]
    merged = []
    for pc in pieces:
        if merged and ((pc[-1]["e"] - pc[0]["s"]) < 1.0 or (merged[-1][-1]["e"] - merged[-1][0]["s"]) < 1.0) \
                and pc[0]["s"] - merged[-1][-1]["e"] < 0.5 and _fits(merged[-1] + pc):
            merged[-1] = merged[-1] + pc
        else:
            merged.append(pc)
    out = []
    for sent in [merged]:
        for piece in sent:
            s0, e0 = piece[0]["s"], piece[-1]["e"]
            if e0 - s0 < MIN_DUR:
                e0 = s0 + MIN_DUR
            out.append({"start": round(s0, 2), "end": round(e0 + 0.15, 2), "text": "\n".join(wrap([x["w"] for x in piece]))})
    for a, b in zip(out, out[1:]):
        a["end"] = min(a["end"], round(b["start"] - 0.04, 2))
    return out


FILLERS = {"e", "ee", "eee", "eeee", "eh", "ı", "ıı", "ııı", "ıııı", "ıh", "ıhm", "ım", "ımm", "hm", "hmm", "hmmm",
           "mm", "mmm", "a", "aa", "aaa", "ah", "um", "umm", "uh", "uhh", "uhm", "er", "erm", "ehm", "äh", "ähm", "euh"}
SOFT = {"şey", "yani", "işte", "like", "basically"}


def norm(w):
    return re.sub(r"[^\wçğıöşüâîû]", "", w.lower())


def protect(a, b, r, words, meant):
    for i, w in enumerate(words):
        if i in meant or w["e"] <= a or w["s"] >= b:
            continue
        if w["s"] <= a and w["e"] >= b:
            return a, a, r
        if a < w["s"] < b and w["e"] >= b:
            b = w["s"] - 0.02
        elif a < w["e"] < b and w["s"] <= a:
            a = w["e"] + 0.04
        else:
            return a, a, r
    return a, b, r


def touching(cuts, words, meant):
    return sum(1 for a, b, _ in cuts for i, w in enumerate(words) if i not in meant and w["s"] < b and w["e"] > a)


def plan(words, dur, pause, keep, stutter, strong, extra=(), min_piece=0.5):
    cut = list(extra)
    meant = set()
    for i, w in enumerate(words):
        n = norm(w["w"])
        if n in FILLERS or (strong and n in SOFT and not w["w"].rstrip().endswith((".", "?", "!"))):
            cut.append((w["s"] - 0.03, w["e"] + 0.05, "filler")); meant.add(i)
        elif stutter and i + 1 < len(words) and n and n == norm(words[i + 1]["w"]) and words[i + 1]["s"] - w["e"] < 0.5:
            cut.append((w["s"] - 0.02, words[i + 1]["s"] - 0.02, "stutter")); meant.add(i)
    spoken = [w for w in words if norm(w["w"]) not in FILLERS]
    for a, b in zip(spoken, spoken[1:]):
        if b["s"] - a["e"] > pause:
            cut.append((a["e"] + keep / 2, b["s"] - keep / 2, "pause"))
    if spoken:
        if spoken[0]["s"] > keep + 0.3:
            cut.append((0.0, spoken[0]["s"] - keep, "pause"))
        if dur - spoken[-1]["e"] > keep + 0.3:
            cut.append((spoken[-1]["e"] + keep, dur, "pause"))
    cut = [protect(a, b, r, words, meant) for a, b, r in cut]
    cut = sorted((max(0.0, a), min(dur, b), r) for a, b, r in cut if b - a > 0.15)
    merged = []
    for a, b, r in cut:
        if merged and a <= merged[-1][1] + 0.05:
            pa, pb, pr = merged[-1]
            merged[-1] = (pa, max(pb, b), pr if pr == r else f"{pr}+{r}")
        else:
            merged.append((a, b, r))
    def keeps_of(cuts):
        out, cur = [], 0.0
        for a, b, _ in cuts:
            if a - cur > 0.05:
                out.append((cur, a))
            cur = max(cur, b)
        if dur - cur > 0.05:
            out.append((cur, dur))
        return out
    for _ in range(len(merged) + 1):
        crumb = next(((x, y) for x, y in keeps_of(merged) if y - x < min_piece and 0 < x and y < dur), None)
        if not crumb:
            break
        x, y = crumb
        if not any(w["s"] < y and w["e"] > x and norm(w["w"]) not in FILLERS for w in words):
            i = next(k for k, m in enumerate(merged) if abs(m[1] - x) < 1e-6)
            m0, m1 = merged[i], merged[i + 1]
            merged[i:i + 2] = [(m0[0], m1[1], f"{m0[2]}+short gap")]
        else:
            nb = [m for m in merged if abs(m[1] - x) < 1e-6 or abs(m[0] - y) < 1e-6]
            merged.remove(min(nb, key=lambda m: (m[2] == "interviewer", m[1] - m[0])))
    plan.touching = touching(merged, words, meant)
    return merged, keeps_of(merged)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--clips", default="")
    ap.add_argument("--pause", type=float, help="pauses longer than this are shortened (0.7; vlog 2.5)")
    ap.add_argument("--keep", type=float, help="how much of a shortened pause stays (0.25; vlog 1.0)")
    ap.add_argument("--min-piece", type=float, default=0.5, help="shortest piece left between two cuts")
    ap.add_argument("--style", choices=["doc", "vlog"], help="vlog: walking and showing things, keep longer pauses")
    ap.add_argument("--no-stutter", action="store_true")
    ap.add_argument("--strong", action="store_true", help="also cut stand-alone şey / yani / like")
    ap.add_argument("--drop-interviewer", action="store_true",
                    help="also cut the interviewer's sentences (questions), found by speakers.py")
    ap.add_argument("--render", action="store_true")
    ap.add_argument("--clean", action="store_true", help="render with the cleaned sound from clean_audio.py")
    ap.add_argument("--grade", action="store_true", help="render with the colour from grade.py")
    ap.add_argument("--subs-burn", action="store_true", help="burn the retimed subtitles into the rendered video")
    ap.add_argument("--punch-in", type=float, default=0, help="hide jump cuts: every other piece zoomed, e.g. 1.15")
    a = ap.parse_args()
    d = Path(a.log_dir)
    clips = {c["id"]: c for c in json.loads((d / "clips.json").read_text())["clips"]}
    sj = d / "subs" / "subs.json"
    if not sj.exists():
        sys.exit(json.dumps({"ok": False, "error": "run subtitles.py first"}))
    subs = json.loads(sj.read_text())
    nj = d / "notes.json"
    style = (a.style or (json.loads(nj.read_text()).get("style") if nj.exists() else None) or "doc").lower()
    if a.pause is None:
        a.pause = 2.5 if style == "vlog" else 0.7
    if a.keep is None:
        a.keep = 1.0 if style == "vlog" else 0.25
    want = {x.strip() for x in a.clips.split(",") if x.strip()} or {k for k, v in subs.items() if v.get("words")}
    cleaned, grades = {}, {}
    if (d / "clean" / "clean.json").exists():
        cleaned = {k: v["file"] for k, v in json.loads((d / "clean" / "clean.json").read_text()).items() if v.get("ok")}
    if (d / "grade" / "grade.json").exists():
        grades = {k: v["filter"] for k, v in json.loads((d / "grade" / "grade.json").read_text())["clips"].items()}
    out = d / "tight"
    out.mkdir(exist_ok=True)
    report = {}
    for cid in sorted(want):
        c, s = clips.get(cid), subs.get(cid) or {}
        words = s.get("words") or []
        if not c or not words:
            report[cid] = {"skipped": "no words (run subtitles.py on this clip)"}; continue
        dur = float(c["duration"])
        extra, inter = [], 0
        spk = d / "subs" / "speakers.json"
        sp_c = (json.loads(spk.read_text()).get(cid) or {}) if spk.exists() else {}
        spk_rows = sp_c.get("segments", []) if sp_c.get("separable") and not a.drop_interviewer else []
        if a.drop_interviewer and spk.exists():
            sp = json.loads(spk.read_text()).get(cid) or {}
            if sp.get("separable"):
                for r in sp.get("segments", []):
                    if r.get("speaker") == "interviewer":
                        extra.append((max(0.0, r["start"] - 0.05), min(dur, r["end"] + 0.1), "interviewer"))
                        inter += 1
            else:
                print(f"{cid}: voices not separable, questions kept", file=sys.stderr)
            words = [w for w in words if not any(x <= w["s"] and w["e"] <= y + 0.05 for x, y, _ in extra)]
        cuts, keeps = plan(words, dur, a.pause, a.keep, not a.no_stutter, a.strong, extra, a.min_piece)
        (out / f"{cid}_cuts.json").write_text(json.dumps(
            [{"from": round(x, 2), "to": round(y, 2), "reason": r} for x, y, r in cuts], ensure_ascii=False, indent=1))
        rate = rate_of(c.get("fps") or 25)
        src = Path(c["path"]).resolve()
        spine, edl, t = [], [f"TITLE: {cid} tightened", "FCM: NON-DROP FRAME", ""], 0
        for k, (x, y) in enumerate(keeps, 1):
            fi, fo = frames(x, rate), frames(y, rate)
            if fo <= fi:
                continue
            spine.append(f'          <asset-clip ref="a1" name="{cid} {k}" offset="{rt(t, rate)}" start="{rt(fi, rate)}" '
                         f'duration="{rt(fo - fi, rate)}" format="r0" tcFormat="NDF"/>')
            edl += [f"{k:03d}  AX       AA/V  C        {tcode(fi, rate)} {tcode(fo, rate)} {tcode(t, rate)} {tcode(t + fo - fi, rate)}",
                    f"* FROM CLIP NAME: {src.name}", ""]
            t += fo - fi
        W, H = c["width"], c["height"]
        (out / f"{cid}_tight.fcpxml").write_text(
            '<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n  <resources>\n'
            f'    <format id="r0" frameDuration="{rt(1, rate)}" width="{W}" height="{H}"/>\n'
            f'    <asset id="a1" name="{src.name}" start="0s" duration="{rt(frames(dur, rate), rate)}" hasVideo="1" hasAudio="1" format="r0">\n'
            f'      <media-rep kind="original-media" src="{src.as_uri()}"/>\n    </asset>\n  </resources>\n'
            f'  <library>\n    <event name="{cid} tightened">\n      <project name="{cid} tightened">\n'
            f'        <sequence format="r0" duration="{rt(t, rate)}" tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">\n'
            "          <spine>\n" + "\n".join(spine) + "\n          </spine>\n        </sequence>\n      </project>\n"
            "    </event>\n  </library>\n</fcpxml>\n", encoding="utf-8")
        (out / f"{cid}_tight.edl").write_text("\n".join(edl), encoding="utf-8")
        def remap(tt):
            acc = 0.0
            for x, y in keeps:
                if tt < x:
                    return acc
                if tt <= y:
                    return acc + tt - x
                acc += y - x
            return acc
        kept = []
        for w in s.get("words") or []:
            mid = (w["s"] + w["e"]) / 2
            if any(x <= mid <= y for x, y in keeps):
                kept.append({"w": w["w"], "s": remap(max(w["s"], 0)), "e": remap(w["e"]), "p": w.get("p", 1)})
        (out / f"{cid}_tight_words.json").write_text(json.dumps(kept, ensure_ascii=False))
        other = [(remap(r["start"]), remap(r["end"])) for r in spk_rows if r.get("speaker") == "interviewer"]
        srt = []
        for k, q in enumerate(cues_from_words(kept), 1):
            txt, mid = q["text"], (q["start"] + q["end"]) / 2
            if any(x <= mid <= y for x, y in other):
                txt = f'<font color="#FFD645"><i>– {txt}</i></font>'
            srt.append(f"{k}\n{srt_ts(q['start'])} --> {srt_ts(q['end'])}\n{txt}\n")
        (out / f"{cid}_tight.srt").write_text("\n".join(srt), encoding="utf-8")
        new_len = sum(y - x for x, y in keeps)
        rec = {"original_s": round(dur, 1), "tightened_s": round(new_len, 1), "saved_s": round(dur - new_len, 1),
               "cuts": len(cuts), "fillers": sum("filler" in r for _, _, r in cuts),
               "stutters": sum("stutter" in r for _, _, r in cuts), "pauses": sum("pause" in r for _, _, r in cuts),
               "interviewer_sentences": inter, "words_touched": plan.touching}
        if a.render:
            aud = cleaned.get(cid) if a.clean else None
            vpre = grades.get(cid, "") if a.grade else ""
            fps = round(rate[0] / rate[1], 3)
            sel = "+".join(f"between(t,{x:.3f},{y:.3f})" for x, y in keeps)
            ramp = "+".join(f"between(t,{x:.3f},{y:.3f})*min(1,(t-{x:.3f})/0.02)*min(1,({y:.3f}-t)/0.02)" for x, y in keeps)
            ai = 1 if aud else 0
            post = ",".join(f for f in (vpre, "scale=-2:1080", f"fps={fps}", "format=yuv420p") if f)
            if a.subs_burn:
                srtp = (out / f"{cid}_tight.srt").resolve().as_posix()
                post += (f",subtitles={srtp}:force_style='FontName=DejaVu Sans,FontSize=18,PrimaryColour=&H00FFFFFF,"
                         "OutlineColour=&H80000000,BorderStyle=1,Outline=2,Shadow=0,MarginV=30'")
            vin = f"[0:v]select='{sel}',setpts=N/FRAME_RATE/TB"
            if a.punch_in > 1:
                tt, odd = 0.0, []
                for k, (x, y) in enumerate(keeps):
                    if k % 2:
                        odd.append(f"between(t,{tt:.3f},{tt + y - x:.3f})")
                    tt += y - x
                z = a.punch_in
                vin += (f",split[pa][pb];[pb]crop=iw/{z}:ih/{z},scale={c['width']}:{c['height']}[pz];"
                        f"[pa][pz]overlay=enable='{'+'.join(odd) or 0}'")
            g = [f"{vin},{post}[vo]",
                 f"[{ai}:a]aresample=48000,volume='{ramp}':eval=frame,aselect='{sel}',asetpts=N/SR/TB[ac]"]
            graph = out / f"{cid}_graph.txt"
            graph.write_text(";\n".join(g))
            dst = out / f"{cid}_tight.mp4"
            cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", str(src)]
            if aud:
                cmd += ["-i", aud]
            cmd += ["-filter_complex_script", str(graph), "-map", "[vo]", "-map", "[ac]", "-c:v", "libx264",
                    "-preset", "veryfast", "-crf", "22", "-c:a", "aac", "-b:a", "192k", "-movflags", "+faststart", str(dst)]
            ok = subprocess.run(cmd).returncode == 0
            graph.unlink(missing_ok=True)
            rec["video"] = str(dst) if ok else "failed"
        report[cid] = rec
    (out / "tight.json").write_text(json.dumps(report, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "clips": report}, ensure_ascii=False))


if __name__ == "__main__":
    main()
