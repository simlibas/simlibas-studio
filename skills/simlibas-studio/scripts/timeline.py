#!/usr/bin/env python3
"""Rough cut as a timeline for the user's editor (see --help for options).

Writes LOG_DIR/timeline/: rough_cut.fcpxml (Final Cut, Resolve), rough_cut_premiere.xml (Premiere, Resolve),
rough_cut.srt (+ one per translated language), rough_cut.cube (the look), items.json for render.py;
broll.py adds B-roll over it, render.py makes the files. Originals are referenced, never copied.
"""
import argparse, json, shutil, subprocess, sys
from fractions import Fraction
from pathlib import Path
from xml.sax.saxutils import escape, quoteattr

import argparse, csv, json, subprocess, sys, tempfile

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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--quiet-max", type=float, default=6.0, help="per quiet clip")
    ap.add_argument("--talk-max", type=float, default=900.0, help="per talking clip")
    ap.add_argument("--tight", action="store_true", help="apply the cuts from tighten.py")
    ap.add_argument("--clean", action="store_true", help="use the sound cleaned by clean_audio.py")
    ap.add_argument("--name", default="Rough cut")
    ap.add_argument("--target", type=float, default=0, help="length in minutes, e.g. 15")
    ap.add_argument("--min-shot", type=float, default=2.5, help="shortest B-roll")
    ap.add_argument("--style", choices=["doc", "vlog"], help="vlog keeps handheld talking")
    ap.add_argument("--talk-share", type=float, default=0, help="talking share of --target (0.75; vlog 0.9)")
    ap.add_argument("--size", default="", help="e.g. 1920x1080 (default: most common)")
    ap.add_argument("--cold-open", type=float, default=0, help="seconds of best shots up front, e.g. 15")
    ap.add_argument("--fps", type=float, default=0, help="e.g. 25 (default: most common)")
    a = ap.parse_args()

    d = Path(a.log_dir)
    data = json.loads((d / "clips.json").read_text())
    notes = json.loads((d / "notes.json").read_text())
    byid = {c["id"]: c for c in data["clips"]}
    per = notes.get("clips", {})
    seq = [i for i in notes.get("sequence", []) if i in byid]
    style = get_style(a, notes)
    warnings = []
    if not seq:
        sys.exit(json.dumps({"ok": False, "error": "notes.json has no sequence"}))
    cleaned = {}
    cj = d / "clean" / "clean.json"
    if a.clean and cj.exists():
        cleaned = {k: v["file"] for k, v in json.loads(cj.read_text()).items() if v.get("ok")}
    subs = {}
    sj = d / "subs" / "subs.json"
    if sj.exists():
        subs = json.loads(sj.read_text())
        by_sentence(data["clips"], subs)

    fpss = [round(byid[i].get("fps") or 25, 2) for i in seq]
    rate = rate_of(a.fps or max(set(fpss), key=fpss.count))
    if len(set(fpss)) > 1:
        warnings.append(f"mixed frame rates {sorted(set(fpss))}: timeline uses {round(rate[0] / rate[1], 3)}; "
                        "use the same in the editor")
    sizes = [(byid[i]["width"], byid[i]["height"]) for i in seq]
    W, H = max(set(sizes), key=sizes.count)
    if a.size:
        W, H = (int(x) for x in a.size.lower().split("x"))

    pool = list(seq)
    over = [x["use"] for x in notes.get("cutaways", [])]
    if a.target:
        extra = [c["id"] for c in data["clips"] if c["id"] not in pool + over and per.get(c["id"], {}).get("rating", 0) >= 3
                 and per.get(c["id"], {}).get("role") != "skip"]
        tail = [pool.pop()] if pool and per.get(pool[-1], {}).get("role") == "ending" else []
        pool += extra + tail
    plans, left_out = [], []
    for i in pool:
        c = byid[i]; n = per.get(i, {})
        seg = (c.get("usable_segments") or [{}])[0]
        a0 = n.get("best_in", seg.get("in", 0)); b0 = n.get("best_out", seg.get("out", c.get("duration", 0)))
        sp_all = (c.get("audio") or {}).get("speech_segments") or []
        talking = any(x[0] < b0 and x[1] > a0 for x in sp_all)
        chosen = []
        for seg2 in n.get("segments") or []:
            x0, x1, _w, ok2 = snap_cut(c, seg2[0], seg2[1], True)
            if x1 - x0 >= 0.5:
                chosen.append((x0, x1))
        if chosen:
            s0, s1 = chosen[0][0], chosen[-1][1]
        else:
            to_cam = n.get("role") in (None, "talking") or n.get("shot") == "selfie"
            s0, s1, why, ok = snap_cut(c, a0, b0, style == "vlog" and talking and to_cam)
            if not ok or s1 - s0 < 0.5:
                left_out.append(i); continue
        speech = [x for x in ((c.get("audio") or {}).get("speech_segments") or []) if x[0] < s1 and x[1] > s0]
        talk = bool(speech) and n.get("role") in (None, "talking", "highlight", "people")
        if not chosen and (not a.target or talk):
            s0, s1 = reel_window(c, s0, s1, a.quiet_max, a.talk_max)
        pieces = chosen or [(s0, s1)]
        cf = d / "tight" / f"{i}_cuts.json"
        if a.tight and talk and cf.exists():
            for cut in json.loads(cf.read_text()):
                nxt = []
                for x, y in pieces:
                    if cut["to"] <= x or cut["from"] >= y:
                        nxt.append((x, y)); continue
                    if cut["from"] > x:
                        nxt.append((x, cut["from"]))
                    if cut["to"] < y:
                        nxt.append((cut["to"], y))
                pieces = [(x, y) for x, y in nxt if y - x >= 0.5]
        if not pieces:
            left_out.append(i); continue
        plans.append({"id": i, "talk": talk, "pieces": pieces, "rating": n.get("rating", 3), "locked": bool(chosen),
                      "avail": sum(y - x for x, y in pieces), "speech": speech})

    fit = None
    if a.target:
        goal = a.target * 60 - a.cold_open
        possible = sum(p["avail"] for p in plans)
        talks = [p for p in plans if p["talk"]]
        has_broll = any(not p["talk"] for p in plans)
        share = a.talk_share or (0.9 if style == "vlog" else 0.75)
        locked = sum(p["avail"] for p in talks if p["locked"])
        budget = max(goal * (share if has_broll else 1.0), locked)
        if locked > goal:
            warnings.append(f"the chosen quotes alone run {locked / 60:.1f} min, longer than the target")
        while sum(p["avail"] for p in talks) > budget and any(not p["locked"] for p in talks):
            weakest = min((p for p in talks if not p["locked"]), key=lambda p: (p["rating"], -p["avail"]))
            if sum(p["avail"] for p in talks) - weakest["avail"] < budget * 0.5:
                break
            talks.remove(weakest); plans.remove(weakest); left_out.append(weakest["id"])
        total_talk = sum(p["avail"] for p in talks)
        free = [p for p in talks if not p["locked"]]
        free_talk = sum(p["avail"] for p in free)
        if total_talk > budget and free_talk:
            for p in free:
                allot, keep, used = (budget - locked) * p["avail"] / free_talk, [], 0.0
                for x, y in p["pieces"]:
                    if used + (y - x) <= allot:
                        keep.append((x, y)); used += y - x; continue
                    room = allot - used
                    ends = [e + 0.15 for st, e in p["speech"] if x < e + 0.15 <= x + room]
                    if ends:
                        keep.append((x, max(ends))); used += max(ends) - x
                    break
                p["pieces"] = keep or p["pieces"][:1]
                p["avail"] = sum(y - x for x, y in p["pieces"])
        quiet = [p for p in plans if not p["talk"]]
        room = goal - sum(p["avail"] for p in talks)

        def fill(qs, room):
            lo, hi = 0.0, max([p["avail"] for p in qs] + [0.0])
            for _ in range(50):
                mid = (lo + hi) / 2
                if sum(min(p["avail"], mid) for p in qs) < room:
                    lo = mid
                else:
                    hi = mid
            return hi
        while quiet:
            L = fill(quiet, room)
            if L >= a.min_shot or len(quiet) == 1:
                break
            weakest = min(quiet, key=lambda p: (p["rating"], p["avail"]))
            quiet.remove(weakest); plans.remove(weakest); left_out.append(weakest["id"])
        if quiet:
            L = fill(quiet, room) if room > 0 else 0
            for p in list(quiet):
                want = min(p["avail"], L)
                if want < min(1.0, p["avail"]):
                    plans.remove(p); left_out.append(p["id"]); continue
                x, y = p["pieces"][0]
                p["pieces"] = [(x, x + want)]
                p["avail"] = want
        got = sum(p["avail"] for p in plans)
        fit = {"target_s": round(goal, 1), "result_s": round(got, 1),
               "note": ("fits" if abs(got - goal) <= max(3, goal * 0.02) else
                        "a little shorter: ends on a whole sentence" if got < goal <= possible else
                        "not enough usable footage for this length" if got < goal else
                        "talking alone is longer than the target")}

    opening = []
    for p in sorted((p for p in plans if not p["talk"] and p["rating"] >= 4), key=lambda p: (-p["rating"], -p["avail"])):
        if sum(y - x for _, x, y in opening) >= a.cold_open - 0.5:
            break
        x, y = max(p["pieces"], key=lambda q: q[1] - q[0])
        m = (x + y) / 2
        opening.append((p, max(x, m - 1.0), min(y, m + 1.0)))
    plans = [dict(p, pieces=[(x, y)], cold=True) for p, x, y in opening] + plans
    marks = {ch["at"]: ch["title"] for ch in notes.get("chapters", []) if ch.get("at")}

    items, t, chapters = [], 0, []
    for p in plans:
        i = p["id"]; c = byid[i]; n = per.get(i, {})
        path = Path(cleaned.get(i, c["path"])).resolve()
        for x, y in p["pieces"]:
            fin, fout = frames(x, rate), frames(y, rate)
            if fout - fin < 6:
                continue
            if not p.get("cold") and i in marks:
                chapters.append((t, marks.pop(i)))
                items_title = chapters[-1][1]
            else:
                items_title = None
            items.append({"id": i, "path": path, "name": path.name, "in": fin, "out": fout, "rec": t, "title": items_title,
                          "src_dur": frames(float(c["duration"]), rate), "audio": bool(c.get("has_audio")),
                          "desc": n.get("desc", ""), "s0": x, "s1": y, "src": c["path"]})
            t += fout - fin
    total = t
    out = d / "timeline"
    out.mkdir(exist_ok=True)
    fd = rt(1, rate)
    if chapters:
        if chapters[0][0] > 0:
            chapters.insert(0, (0, notes.get("intro_title", "Intro")))
        sec = lambda f: int(f * rate[1] / rate[0])
        (out / "youtube_chapters.txt").write_text("".join(
            f"{sec(f) // 60}:{sec(f) % 60:02d} {name}\n" for f, name in chapters), encoding="utf-8")

    res, spine = [f'    <format id="r0" name="FFVideoFormat{H}p" frameDuration="{fd}" width="{W}" height="{H}"/>'], []
    aid = {}
    for k, it in enumerate(items, 1):
        if it["path"] not in aid:
            aid[it["path"]] = f"a{len(aid) + 1}"
            res.append(f'    <asset id="{aid[it["path"]]}" name={quoteattr(it["name"])} start="0s" duration="{rt(it["src_dur"], rate)}" '
                       f'hasVideo="1" hasAudio="{1 if it["audio"] else 0}" format="r0">\n'
                       f'      <media-rep kind="original-media" src={quoteattr(it["path"].as_uri())}/>\n    </asset>')
        spine.append(f'          <asset-clip ref="{aid[it["path"]]}" name={quoteattr(it["id"] + " " + it["desc"][:60])} '
                     f'offset="{rt(it["rec"], rate)}" start="{rt(it["in"], rate)}" duration="{rt(it["out"] - it["in"], rate)}" '
                     f'format="r0" tcFormat="NDF"/>')
    fcpxml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n<fcpxml version="1.9">\n  <resources>\n'
              + "\n".join(res) + f'\n  </resources>\n  <library>\n    <event name={quoteattr(a.name)}>\n'
              f'      <project name={quoteattr(a.name)}>\n        <sequence format="r0" duration="{rt(total, rate)}" '
              f'tcStart="0s" tcFormat="NDF" audioLayout="stereo" audioRate="48k">\n          <spine>\n'
              + "\n".join(spine) + "\n          </spine>\n        </sequence>\n      </project>\n    </event>\n"
              "  </library>\n</fcpxml>\n")
    (out / "rough_cut.fcpxml").write_text(fcpxml, encoding="utf-8")

    tb = round(rate[0] / rate[1]); ntsc = "TRUE" if rate[1] == 1001 else "FALSE"
    rate_x = f"<rate><timebase>{tb}</timebase><ntsc>{ntsc}</ntsc></rate>"
    v_items, a_items = [], []
    for k, it in enumerate(items, 1):
        fdef = (f'<file id="file-{k}"><name>{escape(it["name"])}</name><pathurl>{escape(it["path"].as_uri())}</pathurl>'
                f'{rate_x}<duration>{it["src_dur"]}</duration><media><video><samplecharacteristics>{rate_x}'
                f'<width>{W}</width><height>{H}</height></samplecharacteristics></video>'
                + ('<audio><channelcount>2</channelcount></audio>' if it["audio"] else "") + "</media></file>")
        common = (f"<name>{escape(it['id'])}</name><enabled>TRUE</enabled><duration>{it['src_dur']}</duration>{rate_x}"
                  f"<start>{it['rec']}</start><end>{it['rec'] + it['out'] - it['in']}</end>"
                  f"<in>{it['in']}</in><out>{it['out']}</out>")
        v_items.append(f'<clipitem id="v{k}">{common}{fdef}</clipitem>')
        if it["audio"]:
            a_items.append(f'<clipitem id="a{k}">{common}<file id="file-{k}"/><sourcetrack><mediatype>audio</mediatype>'
                           f'<trackindex>1</trackindex></sourcetrack></clipitem>')
    xmeml = ('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n<xmeml version="4"><sequence id="seq-1">'
             f"<name>{escape(a.name)}</name><duration>{total}</duration>{rate_x}<media><video><format>"
             f"<samplecharacteristics>{rate_x}<width>{W}</width><height>{H}</height></samplecharacteristics></format>"
             f"<track>{''.join(v_items)}</track></video><audio><track>{''.join(a_items)}</track></audio></media>"
             "</sequence></xmeml>\n")
    (out / "rough_cut_premiere.xml").write_text(xmeml, encoding="utf-8")

    langs = {"": "src"}
    for v in subs.values():
        for lg in (v.get("translations") or {}):
            langs[f".{lg}"] = lg
    srt_files = []
    for suffix, lg in langs.items():
        cues = []
        for it in items:
            s = subs.get(it["id"]) or {}
            src = s.get("cues", []) if lg == "src" else (s.get("translations") or {}).get(lg, [])
            for q in src:
                q0, q1 = max(q["start"], it["s0"]), min(q["end"], it["s1"])
                if q1 - q0 >= 0.4:
                    base = it["rec"] * rate[1] / rate[0]
                    cues.append((base + q0 - it["s0"], base + q1 - it["s0"], q["text"]))
        if cues:
            f = out / f"rough_cut{suffix}.srt"
            f.write_text("".join(f"{n}\n{srt_ts(x)} --> {srt_ts(y)}\n{txt}\n\n" for n, (x, y, txt) in enumerate(cues, 1)),
                         encoding="utf-8")
            srt_files.append(str(f))

    gj = d / "grade" / "grade.json"
    cube = None
    if gj.exists():
        lc = next((v.get("editor_cube") or v.get("look_cube") for v in json.loads(gj.read_text())["clips"].values()
                   if v.get("editor_cube") or v.get("look_cube")), None)
        if lc and Path(lc).exists():
            cube = str(shutil.copy(lc, out / "rough_cut.cube"))

    (out / "items.json").write_text(json.dumps(
        {"rate": rate, "size": [W, H], "items": [dict(it, path=str(it["path"])) for it in items]},
        ensure_ascii=False, indent=1))

    print(json.dumps({"ok": True, "folder": str(out), "clips": len(items), "left_out": left_out, "fit": fit,
                      "length_seconds": round(total * rate[1] / rate[0], 1), "fps": round(rate[0] / rate[1], 3),
                      "size": f"{W}x{H}", "style": style, "warnings": warnings, "chapters": len(chapters), "srt": srt_files, "cube": cube}, ensure_ascii=False))


if __name__ == "__main__":
    main()
