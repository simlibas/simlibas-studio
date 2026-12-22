#!/usr/bin/env python3
"""Subtitles in other languages, with the original timing kept.

Speech is first transcribed in its own language by subtitles.py (any of Whisper's ~99 languages).
The translation is written by Claude itself, in two steps:

  python translate_subs.py LOG_DIR --prepare en,de,ar
      -> LOG_DIR/subs/to_translate.json : every subtitle line, numbered, plus the target languages
  (Claude translates every line into each language and writes LOG_DIR/subs/translated_<lang>.json
   as {"C005": ["line 1", "line 2", ...], ...} - same clips, same number of lines, same order)
  python translate_subs.py LOG_DIR --apply en,de,ar
      -> LOG_DIR/subs/<id>.<lang>.srt for every clip, and the translations stored in subs.json

report.py --subs --subs-lang de then burns German into the reel and writes selects_reel.<lang>.srt for
every language available.
"""
import argparse, json, sys
from pathlib import Path

import argparse, json, re, sys

MAX_CHARS, MAX_LINES, MAX_DUR, MIN_DUR = 42, 2, 6.0, 1.0


def ts(t):
    ms = int(round(t * 1000))
    return f"{ms // 3600000:02d}:{ms // 60000 % 60:02d}:{ms // 1000 % 60:02d},{ms % 1000:03d}"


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


def write_srt(cues, path):
    path.write_text("".join(f"{i}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text']}\n\n"
                            for i, c in enumerate(cues, 1)), encoding="utf-8")


RTL = {"ar", "fa", "he", "ur"}


def rewrap(text):
    words = text.replace("\n", " ").split()
    lines = wrap(words)
    if len(lines) > MAX_LINES:
        half = (len(words) + 1) // 2
        lines = [" ".join(words[:half]), " ".join(words[half:])]
    return "\n".join(lines)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--prepare", default="", help="comma separated language codes, e.g. en,de,fr,es,ar,ru")
    ap.add_argument("--apply", default="", help="comma separated language codes whose translated_<lang>.json exist")
    a = ap.parse_args()
    d = Path(a.log_dir) / "subs"
    sj = d / "subs.json"
    if not sj.exists():
        sys.exit(json.dumps({"ok": False, "error": "run subtitles.py first"}))
    subs = json.loads(sj.read_text())

    if a.prepare:
        langs = [x.strip() for x in a.prepare.split(",") if x.strip()]
        lines = {k: [q["text"].replace("\n", " ") for q in v.get("cues", [])] for k, v in subs.items() if v.get("cues")}
        src = {k: v.get("language") for k, v in subs.items() if v.get("cues")}
        (d / "to_translate.json").write_text(json.dumps(
            {"target_languages": langs, "source_language": src, "lines": lines,
             "write_to": {l: str(d / f"translated_{l}.json") for l in langs},
             "rules": "Translate each line on its own, keep the count and order, keep it short enough to read "
                      "in the same time (subtitle style, not literal), keep names and place names, no notes."},
            ensure_ascii=False, indent=1))
        print(json.dumps({"ok": True, "to_translate": str(d / "to_translate.json"),
                          "lines": sum(len(v) for v in lines.values()), "languages": langs}, ensure_ascii=False))
        return

    if a.apply:
        done, problems = {}, []
        for lang in [x.strip() for x in a.apply.split(",") if x.strip()]:
            tf = d / f"translated_{lang}.json"
            if not tf.exists():
                problems.append(f"{lang}: {tf.name} missing"); continue
            tr = json.loads(tf.read_text())
            n = 0
            for k, v in subs.items():
                cues = v.get("cues") or []
                if not cues:
                    continue
                t = tr.get(k)
                if not isinstance(t, list) or len(t) != len(cues):
                    problems.append(f"{lang}/{k}: expected {len(cues)} lines, got {len(t) if isinstance(t, list) else 0}")
                    continue
                new = [{"start": q["start"], "end": q["end"], "text": rewrap(str(x))} for q, x in zip(cues, t)]
                if lang in RTL:
                    for q in new:
                        q["text"] = "\n".join("\u202b" + ln + "\u202c" for ln in q["text"].split("\n"))
                write_srt(new, d / f"{k}.{lang}.srt")
                v.setdefault("translations", {})[lang] = new
                n += 1
            done[lang] = n
        sj.write_text(json.dumps(subs, ensure_ascii=False, indent=1))
        print(json.dumps({"ok": not problems, "written": done, "problems": problems}, ensure_ascii=False))
        return
    ap.print_help()


if __name__ == "__main__":
    main()
