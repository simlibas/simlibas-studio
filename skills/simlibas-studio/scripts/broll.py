#!/usr/bin/env python3
"""Lay B-roll over the talking: a second picture track (V2) on top of the interview, whose sound keeps running.

  python broll.py LOG_DIR --list                  # after timeline.py: what is said when, jump cuts, usable shots
  python broll.py LOG_DIR [--pace calm|normal|fast] [--cover-cuts]

Reads "cutaways" in notes.json, chosen by matching what is said with what the shots show:
  "cutaways": [{"over": "C001", "from": 52.4, "to": 58.0, "use": "C013", "in": 2.8}, ...]
from/to are seconds in the ORIGINAL talking clip (as in the transcript); they are moved to where those words land
after the cuts. "in" (optional) is where the shot starts; only its steady part is used. "keep": true allows a
shaky shot. "lead": true lets the voice start under the shot, before the face is seen (J-cut). "hold": 15 keeps a
living shot (an animal, hands finishing a job) up to that many seconds. --cover-cuts also hides the jump cuts still showing, with unused steady shots.
Attention: one picture held too long loses the viewer. Every stretch where the face stays longer than --face-max
seconds is listed in "face_too_long" with the words spoken there and their from/to: add cutaways until it is empty.
A single B-roll shot is never held longer than --shot-max (or its own "hold"). --pace sets these limits together:
calm 15/9 s (observational documentary), normal 10/6, fast 7/4 (social media).

Adds V2 to timeline/rough_cut.fcpxml and rough_cut_premiere.xml (every shot can still be slid and trimmed) and to
items.json for render.py. The B-roll is silent. Run it again after every timeline.py run.
"""
import argparse, json, sys
import xml.etree.ElementTree as ET
from pathlib import Path

import argparse, json, shutil, subprocess, sys
from fractions import Fraction
from xml.sax.saxutils import escape, quoteattr

def frames(sec, rate):
    return int(round(sec * rate[0] / rate[1]))


def rt(nfr, rate):
    f = Fraction(nfr * rate[1], rate[0])
    return f"{f.numerator}/{f.denominator}s" if f.denominator != 1 else f"{f.numerator}s"


PACE = {"calm": (15.0, 9.0), "normal": (10.0, 6.0), "fast": (7.0, 4.0)}
MIN = 1.0


def clock(t):
    return f"{int(t // 60)}:{t % 60:04.1f}"


def to_timeline(items, cid, t, end=False):
    own = [it for it in items if it["id"] == cid]
    for it in own:
        if it["s0"] <= t <= it["s1"]:
            return it["t"] + t - it["s0"]
    if end:
        before = [it for it in own if it["s1"] < t]
        return before[-1]["t"] + before[-1]["s1"] - before[-1]["s0"] if before else None
    after = [it for it in own if it["s0"] > t]
    return after[0]["t"] if after else None


def steady(c, start=None, keep=False):
    dur = float(c["duration"])
    if keep:
        return (start or 0.0, dur)
    segs = [(s["in"], s["out"]) for s in c.get("usable_segments") or []]
    if start is not None:
        segs = [(max(x, start), y) for x, y in segs if y - start >= MIN]
        return segs[0] if segs else None
    return max(segs, key=lambda s: s[1] - s[0], default=None)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--list", action="store_true", help="show the talking with its times, the jump cuts and the shots")
    ap.add_argument("--cover-cuts", action="store_true", help="hide the remaining jump cuts with unused shots")
    ap.add_argument("--cover-len", type=float, default=3.0, help="seconds of a shot placed by --cover-cuts")
    ap.add_argument("--face-first", type=float, default=3.0, help="seconds a person is seen before any B-roll")
    ap.add_argument("--face-max", type=float, help="longest the face may stay without a new picture")
    ap.add_argument("--pace", choices=PACE, default="normal", help="sets --face-max and --shot-max together")
    ap.add_argument("--shot-max", type=float, help="longest a single B-roll shot is held")
    a = ap.parse_args()
    a.face_max, a.shot_max = (v or p for v, p in zip((a.face_max, a.shot_max), PACE[a.pace]))
    d = Path(a.log_dir)
    ij = d / "timeline" / "items.json"
    if not ij.exists():
        sys.exit(json.dumps({"ok": False, "error": "run timeline.py first"}))
    tl = json.loads(ij.read_text())
    rate, items = tuple(tl["rate"]), tl["items"]
    sec = lambda f: f * rate[1] / rate[0]
    for it in items:
        it["t"] = sec(it["rec"])
    byid = {c["id"]: c for c in json.loads((d / "clips.json").read_text())["clips"]}
    notes = json.loads((d / "notes.json").read_text())
    per = notes.get("clips", {})
    ways = notes.get("cutaways", [])
    total = sum(it["s1"] - it["s0"] for it in items)
    jumps = [n["t"] for p, n in zip(items, items[1:]) if p["id"] == n["id"] and abs(n["s0"] - p["s1"]) > 0.05]
    talking = {it["id"] for it in items if (byid[it["id"]].get("audio") or {}).get("speech_segments")
               and per.get(it["id"], {}).get("role") in (None, "talking", "highlight", "people")}
    spine = {it["id"] for it in items}
    shots = [i for i, c in byid.items() if i not in spine and per.get(i, {}).get("role") not in ("skip", "talking")
             and per.get(i, {}).get("rating", 0) >= 3 and steady(c)]

    sj = d / "subs" / "subs.json"
    subs = json.loads(sj.read_text()) if sj.exists() else {}
    if a.list:
        said = []
        for i in sorted(talking):
            for q in (subs.get(i) or {}).get("cues", []):
                mid = (q["start"] + q["end"]) / 2
                if any(it["id"] == i and it["s0"] <= mid <= it["s1"] for it in items):
                    said.append({"at": clock(to_timeline(items, i, mid)), "over": i, "from": round(q["start"], 1),
                                 "to": round(q["end"], 1), "text": q["text"].replace("\n", " ")})
        print(json.dumps({"ok": True, "said": said, "jump_cuts": [clock(j) for j in jumps],
                          "shots": [{"use": i, "desc": per.get(i, {}).get("desc", ""),
                                     "steady": [round(v, 1) for v in steady(byid[i])]} for i in shots]}, ensure_ascii=False))
        return

    first = {}
    for it in items:
        first.setdefault(it["id"], it["t"])
    placed, dropped, want = [], [], []
    floor = lambda w: first[w["over"]] + (0 if w.get("lead") else a.face_first)
    for w in ways:
        i = w.get("use")
        t0 = to_timeline(items, w.get("over"), float(w["from"]))
        t1 = to_timeline(items, w.get("over"), float(w.get("to", w["from"] + 4)), True)
        if i not in byid or t0 is None or t1 is None or t1 - t0 < 0.3:
            dropped.append({"use": i, "why": "unknown clip, or those words are not in the cut"}); continue
        want.append((max(t0, floor(w)), t1, i, w))
    for t0, t1, i, w in sorted(want, key=lambda x: x[0]):
        src = steady(byid[i], w.get("in"), w.get("keep", False))
        if not src:
            dropped.append({"use": i, "why": "no steady part there"}); continue
        x, y = src
        t0 = next((j - 0.4 for j in jumps if 0 <= t0 - j < 0.6 and j - 0.4 >= floor(w)), t0)
        t1 = next((j + 0.4 for j in jumps if -0.3 < j - t1 < 0.8), t1)
        if placed:
            p = placed[-1]
            gap = t0 - p["t1"]
            if gap < MIN:
                t0 = p["t1"]
        t1 = min(t1, t0 + y - x, t0 + float(w.get("hold", a.shot_max)), total)
        if t1 - t0 < MIN:
            dropped.append({"use": i, "why": "less than 1 s left for it"}); continue
        placed.append({"id": i, "t0": t0, "t1": t1, "x": x, "auto": False})
    covered = lambda j: any(p["t0"] < j - 0.05 and p["t1"] > j + 0.05 for p in placed)
    if a.cover_cuts:
        free = sorted((i for i in shots if i not in {p["id"] for p in placed}),
                      key=lambda i: -per.get(i, {}).get("rating", 0))
        for j in jumps:
            if covered(j) or not free:
                continue
            x, y = steady(byid[free[0]])
            t0 = max(j - 1.0, min((first[i] for i in talking), default=0) + a.face_first)
            t1 = min(t0 + min(a.cover_len, y - x), total)
            if t0 > j - 0.2 or t1 < j + 0.4 or any(p["t0"] - MIN < t1 and p["t1"] + MIN > t0 for p in placed):
                continue
            placed.append({"id": free.pop(0), "t0": t0, "t1": t1, "x": x, "auto": True})
        placed.sort(key=lambda p: p["t0"])

    broll = []
    for p in placed:
        c = byid[p["id"]]
        rec, n, fin = frames(p["t0"], rate), frames(p["t1"], rate) - frames(p["t0"], rate), frames(p["x"], rate)
        path = Path(c["path"]).resolve()
        broll.append({"id": p["id"], "path": str(path), "name": path.name, "in": fin, "out": fin + n, "rec": rec,
                      "s0": p["x"], "s1": p["x"] + sec(n), "src_dur": frames(float(c["duration"]), rate), "audio": False,
                      "desc": per.get(p["id"], {}).get("desc", ""), "auto": p["auto"]})
    write_xml(d / "timeline", items, broll, rate, tl["size"])
    tl["broll"] = broll
    tl["items"] = [{k: v for k, v in it.items() if k != "t"} for it in items]
    ij.write_text(json.dumps(tl, ensure_ascii=False, indent=1))

    long_face, runs, prev = [], [], None
    for it in items:
        if it["id"] in talking and it["id"] == prev:
            runs[-1][1] = it["t"] + it["s1"] - it["s0"]
        elif it["id"] in talking:
            runs.append([it["t"], it["t"] + it["s1"] - it["s0"], it["id"]])
        prev = it["id"]
    for r0, r1, cid in runs:
        cur = r0
        for p in [p for p in placed if p["t0"] < r1 and p["t1"] > r0] + [{"t0": r1, "t1": r1}]:
            if p["t0"] - cur > a.face_max:
                src = [(it["s0"] + max(cur, it["t"]) - it["t"], it["s0"] + min(p["t0"], it["t"] + it["s1"] - it["s0"]) - it["t"])
                       for it in items if it["id"] == cid and it["t"] < p["t0"] and it["t"] + it["s1"] - it["s0"] > cur]
                f0, f1 = src[0][0], src[-1][1]
                long_face.append({"at": clock(cur), "s": round(p["t0"] - cur, 1), "over": cid, "from": round(f0, 1), "to": round(f1, 1),
                                  "text": " ".join(q["text"].replace("\n", " ") for q in (subs.get(cid) or {}).get("cues", [])
                                                   if any(x <= (q["start"] + q["end"]) / 2 <= y for x, y in src))})
            cur = max(cur, p["t1"])

    talk_s = sum(it["s1"] - it["s0"] for it in items if it["id"] in talking) or 1
    share = sum(p["t1"] - p["t0"] for p in placed) / talk_s
    warnings = []
    if share > 0.75:
        warnings.append("B-roll covers most of the talking: leave the face on screen for the lines that matter")
    print(json.dumps({"ok": True, "broll": [{"at": clock(sec(b["rec"])), "s": round(b["s1"] - b["s0"], 1), "use": b["id"],
                                             "desc": b["desc"], **({"auto": True} if b["auto"] else {})} for b in broll],
                      "covered_share": round(share, 2), "jump_cuts": len(jumps),
                      "jump_cuts_showing": [clock(j) for j in jumps if not covered(j)],
                      "face_too_long": long_face, "dropped": dropped, "warnings": warnings}, ensure_ascii=False))


def write_xml(out, items, broll, rate, size):
    f = out / "rough_cut_premiere.xml"
    root = ET.fromstring(f.read_text(encoding="utf-8"))
    video = root.find("./sequence/media/video")
    for old in video.findall("track")[1:]:
        video.remove(old)
    if broll:
        rx = root.find("./sequence/rate")
        track = ET.SubElement(video, "track")

        def add(parent, tag, text=None):
            e = ET.SubElement(parent, tag)
            e.text = None if text is None else str(text)
            return e
        for k, b in enumerate(broll, 1):
            ci = ET.SubElement(track, "clipitem", id=f"b{k}")
            add(ci, "name", b["id"]); add(ci, "enabled", "TRUE"); add(ci, "duration", b["src_dur"]); ci.append(rx)
            add(ci, "start", b["rec"]); add(ci, "end", b["rec"] + b["out"] - b["in"])
            add(ci, "in", b["in"]); add(ci, "out", b["out"])
            fe = ET.SubElement(ci, "file", id=f"bfile-{k}")
            add(fe, "name", b["name"]); add(fe, "pathurl", Path(b["path"]).as_uri()); fe.append(rx)
            add(fe, "duration", b["src_dur"])
            sc = add(add(add(fe, "media"), "video"), "samplecharacteristics")
            sc.append(rx); add(sc, "width", size[0]); add(sc, "height", size[1])
    f.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE xmeml>\n' + ET.tostring(root, encoding="unicode") + "\n",
                 encoding="utf-8")
    f = out / "rough_cut.fcpxml"
    root = ET.fromstring(f.read_text(encoding="utf-8"))
    res, spine = root.find("resources"), root.find(".//spine")
    for old in [x for x in res.findall("asset") if x.get("id", "").startswith("b")]:
        res.remove(old)
    clips = spine.findall("asset-clip")
    for c in clips:
        for old in c.findall("asset-clip"):
            c.remove(old)
    ids = {}
    for b in broll:
        if b["path"] not in ids:
            ids[b["path"]] = f"b{len(ids) + 1}"
            asset = ET.SubElement(res, "asset", id=ids[b["path"]], name=b["name"], start="0s", duration=rt(b["src_dur"], rate),
                                  hasVideo="1", format="r0")
            ET.SubElement(asset, "media-rep", kind="original-media", src=Path(b["path"]).as_uri())
        k = max(n for n, it in enumerate(items) if it["rec"] <= b["rec"])
        ET.SubElement(clips[k], "asset-clip", ref=ids[b["path"]], lane="1", name=f"{b['id']} {b['desc'][:60]}".strip(),
                      offset=rt(items[k]["in"] + b["rec"] - items[k]["rec"], rate), start=rt(b["in"], rate),
                      duration=rt(b["out"] - b["in"], rate), format="r0", tcFormat="NDF", srcEnable="video")
    f.write_text('<?xml version="1.0" encoding="UTF-8"?>\n<!DOCTYPE fcpxml>\n' + ET.tostring(root, encoding="unicode") + "\n",
                 encoding="utf-8")


if __name__ == "__main__":
    main()
