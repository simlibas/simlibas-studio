#!/usr/bin/env python3
"""Write the rough cut as a real, editable CapCut project (experimental: CapCut's project format is not official).

  python capcut.py LOG_DIR --drafts DRAFTS_DIR [--template PROJECT] [--name "Rough cut"] [--map map.json] [-o OUT_DIR]

DRAFTS_DIR is CapCut's project folder: on Windows C:/Users/NAME/AppData/Local/CapCut/User Data/Projects/com.lveditor.draft,
on a Mac ~/Movies/CapCut/User Data/Projects/com.lveditor.draft. One of the user's own projects with at least one video in it
serves as the pattern (--template NAME; default: the newest that fits). It is only read. A NEW project folder is written;
an existing one is never touched. CapCut must be closed while this runs.

The talking is on the main track with its sound, the B-roll of broll.py on a track above it, silent; every piece can be
moved and extended, because the project points at the original files.
--map: when the media is somewhere else for CapCut (another computer, originals instead of proxies):
  {"/path/here.mov": {"path": "D:/shoot/clip.MP4", "offset": 0, "duration": 12.0, "width": 3840, "height": 2160}, ...}
  offset = seconds into the new file where the old one starts. -o writes the folder elsewhere, to be copied over by hand.
"""
import argparse, copy, json, shutil, sys, time, uuid
from pathlib import Path


def uid():
    return str(uuid.uuid4()).upper()


def read(p):
    return json.loads(p.read_text(encoding="utf-8"))


def pattern(drafts, name):
    dirs = [drafts / name] if name else sorted((p for p in drafts.iterdir() if p.is_dir() and not p.name.startswith(".")),
                                               key=lambda p: -p.stat().st_mtime)
    for p in dirs:
        try:
            c = read(p / "draft_content.json")
            for tr in c["tracks"]:
                for s in tr["segments"] if tr["type"] == "video" else []:
                    m = next((m for m in c["materials"]["videos"] if m["id"] == s["material_id"] and m["type"] == "video"), None)
                    if m and s.get("speed", 1) == 1:
                        return p, c, tr, s, m
        except (OSError, ValueError, KeyError):
            continue
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--drafts", required=True, help="CapCut's project folder")
    ap.add_argument("--template", default="", help="name of the project to use as the pattern")
    ap.add_argument("--name", default="Rough cut")
    ap.add_argument("--map", default="", help="json: where CapCut finds each file")
    ap.add_argument("-o", "--out", default="", help="write the project folder here instead of into --drafts")
    ap.add_argument("--drafts-as", default="", help="the drafts folder's path on the computer that runs CapCut, if different")
    a = ap.parse_args()
    d, drafts = Path(a.log_dir), Path(a.drafts).expanduser()
    fail = lambda e: sys.exit(json.dumps({"ok": False, "error": e}))
    ij = d / "timeline" / "items.json"
    if not ij.exists():
        fail("run timeline.py first (and broll.py for the B-roll)")
    found = pattern(drafts, a.template)
    if not found:
        fail("no usable project found: make one in CapCut with any video on the timeline, close CapCut, try again")
    tdir, content, track0, seg0, mat0 = found
    dst = (Path(a.out) if a.out else drafts) / a.name
    if dst.exists():
        fail(f"{dst} exists already; choose another --name")
    tl, moved = read(ij), read(Path(a.map)) if a.map else {}
    clips = {c["id"]: c for c in read(d / "clips.json")["clips"]}
    num, den = tl["rate"]
    us = lambda f: round(f * 1_000_000 * den / num)
    old = content["materials"]
    kind = {m["id"]: (k, m) for k, v in old.items() if isinstance(v, list) for m in v if isinstance(m, dict) and "id" in m}
    mats = {k: ([] if isinstance(v, list) else v) for k, v in old.items()}
    media = {}

    def segment(it, layer):
        c = clips[it["id"]]
        m = moved.get(it["path"], {})
        path = m.get("path", it["path"]).replace("\\", "/")
        off, dur = m.get("offset", 0), m.get("duration", c["duration"])
        w, h = m.get("width", c["width"]), m.get("height", c["height"])
        e = media.setdefault(path, {"id": str(uuid.uuid4()), "duration": round(dur * 1e6), "width": w, "height": h})
        mat = copy.deepcopy(mat0)
        mat.update(id=uid(), unique_id="", duration=round(dur * 1e6), path=path, material_name=path.split("/")[-1], width=w,
                   height=h, has_audio=bool(c.get("has_audio")), local_material_id=e["id"])
        mats["videos"].append(mat)
        s = copy.deepcopy(seg0)
        n = us(it["rec"] + it["out"] - it["in"]) - us(it["rec"])
        s.update(id=uid(), material_id=mat["id"], render_index=layer, track_render_index=layer, volume=0.0 if layer else 1.0,
                 source_timerange={"start": us(it["in"]) + round(off * 1e6), "duration": n},
                 target_timerange={"start": us(it["rec"]), "duration": n}, common_keyframes=[], keyframe_refs=[], group_id="")
        s["extra_material_refs"] = []
        for ref in seg0["extra_material_refs"]:
            if ref in kind and kind[ref][0] not in ("effects", "video_effects", "transitions", "audio_fades"):
                k, x = kind[ref]
                x = dict(copy.deepcopy(x), id=uid())
                mats[k].append(x)
                s["extra_material_refs"].append(x["id"])
        s["clip"].update(alpha=1.0, rotation=0.0, scale={"x": 1.0, "y": 1.0}, transform={"x": 0.0, "y": 0.0})
        return s

    tracks = [dict(copy.deepcopy(track0), id=uid(), segments=[segment(it, 0) for it in tl["items"]])]
    if tl.get("broll"):
        tracks.append(dict(copy.deepcopy(track0), id=uid(), segments=[segment(b, 1) for b in tl["broll"]]))
    tid, now = uid(), time.time()
    total = us(sum(it["out"] - it["in"] for it in tl["items"]))
    W, H = tl["size"]
    content.update(id=tid, duration=total, fps=num / den, tracks=tracks, materials=mats)
    content["canvas_config"].update(width=W, height=H, ratio="original")
    for k in ("keyframes",):
        if isinstance(content.get(k), dict):
            content[k] = {x: [] for x in content[k]}
    if "cover" in content:
        content["cover"] = None

    root = a.drafts_as.rstrip("/\\") if a.drafts_as else str(drafts.resolve())
    meta = read(tdir / "draft_meta_info.json")
    known = [v for g in meta["draft_materials"] if g["type"] == 0 for v in g["value"] if v.get("metetype") == "video"]
    base = known[0] if known else {}
    entries = []
    for path, e in media.items():
        entries.append(dict(base, id=e["id"], file_Path=path, extra_info=path.split("/")[-1], metetype="video", type=0,
                            duration=e["duration"], width=e["width"], height=e["height"], create_time=int(now),
                            import_time=int(now), import_time_ms=int(now * 1e6), item_source=1, md5="",
                            roughcut_time_range={"start": 0, "duration": e["duration"]}, sub_time_range={"start": -1, "duration": -1}))
    meta.update(draft_id=uid(), draft_name=a.name, draft_fold_path=f"{root}/{a.name}".replace("\\", "/"), draft_root_path=root,
                draft_materials=[dict(g, value=entries if g["type"] == 0 else []) for g in meta["draft_materials"]],
                tm_draft_create=int(now * 1e6), tm_draft_modified=int(now * 1e6), tm_duration=total, draft_timeline_materials_size_=0)

    text = json.dumps(content, ensure_ascii=False, separators=(",", ":"))
    line = dst / "Timelines" / tid
    line.mkdir(parents=True)
    save = lambda p, o: p.write_text(o if isinstance(o, str) else json.dumps(o, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    for p in (dst, line):
        save(p / "draft_content.json", text)
    save(dst / "draft_meta_info.json", meta)
    if (tdir / "Timelines" / "project.json").exists():
        pj = read(tdir / "Timelines" / "project.json")
        t0 = dict(pj["timelines"][0], id=tid, create_time=int(now * 1e6), update_time=int(now * 1e6), is_marked_delete=False)
        pj.update(id=uid(), main_timeline_id=tid, timelines=[t0], create_time=int(now * 1e6), update_time=int(now * 1e6))
        save(dst / "Timelines" / "project.json", pj)
        save(dst / "timeline_layout.json", {"dockItems": [{"dockIndex": 0, "ratio": 1, "timelineIds": [tid],
                                                           "timelineNames": [t0.get("name", "")]}], "layoutOrientation": 1})
    save(dst / "draft_virtual_store.json", {"draft_materials": [], "draft_virtual_store": [
        {"type": 0, "value": [{"creation_time": 0, "display_name": "", "filter_type": 0, "id": "", "import_time": 0,
                               "import_time_us": 0, "sort_sub_type": 0, "sort_type": 0}]},
        {"type": 1, "value": [{"child_id": e["id"], "parent_id": ""} for e in media.values()]}, {"type": 2, "value": []}]})
    for f in ("draft_agency_config.json", "attachment_pc_common.json"):
        if (tdir / f).exists():
            shutil.copy(tdir / f, dst / f)
    print(json.dumps({"ok": True, "project": str(dst), "pattern": tdir.name, "main_track": len(tracks[0]["segments"]),
                      "overlay_track": len(tracks[1]["segments"]) if len(tracks) > 1 else 0, "seconds": round(total / 1e6, 1),
                      "media": sorted(media)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
