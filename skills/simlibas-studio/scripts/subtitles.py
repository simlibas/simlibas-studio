#!/usr/bin/env python3
"""Subtitles and a searchable transcript for the clips where people talk.

  python subtitles.py LOG_DIR [--lang tr|en|auto] [--model small] [--clips C002,C005 | --all] [--translate]

Speech-to-text runs locally with faster-whisper (Whisper, MIT). The model (small ≈ 490 MB, or base
≈ 150 MB, faster but less accurate) must be downloaded once with doctor.py --models whisper-small --yes,
after the user agrees; this script never downloads anything.
Uses the cleaned sound from clean_audio.py when it exists, which helps with wind.

Writes LOG_DIR/subs/<id>.srt per clip (lines of at most 42 characters, 2 lines, 1–6 s on screen)
and LOG_DIR/subs/subs.json. report.py adds the spoken words to the log (searchable) and, with
--subs, burns them into the selects reel and writes selects_reel.srt for the edit.
--translate writes English subtitles from any language.
"""
import argparse, json, re, sys
from pathlib import Path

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


MAX_CHARS, MAX_LINES, MAX_DUR, MIN_DUR = 42, 2, 6.0, 1.0


def load_audio(path, sr=16000):
    import subprocess
    import numpy as np
    raw = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-i", str(path), "-vn", "-ac", "1",
                          "-ar", str(sr), "-f", "s16le", "-"], capture_output=True).stdout
    return np.frombuffer(raw, np.int16).astype(np.float32) / 32768.0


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


def write_srt(cues, path):
    path.write_text("".join(f"{i}\n{ts(c['start'])} --> {ts(c['end'])}\n{c['text']}\n\n"
                            for i, c in enumerate(cues, 1)), encoding="utf-8")


def fix_pairs(spec):
    return [tuple(x.split("=", 1)) for x in spec.split(",") if "=" in x]


def fix_text(s, spec):
    for wrong, right in fix_pairs(spec):
        s = re.sub(rf"\b{re.escape(wrong.strip())}\b", right.strip(), s, flags=re.I)
    return s


def fix_words(words, spec):
    return [dict(w, w=fix_text(w["w"], spec)) for w in words] if spec else words


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("log_dir")
    ap.add_argument("--lang", default="auto", help="tr, en, ... or auto")
    ap.add_argument("--model", default="small", choices=["base", "small", "medium", "large-v3"],
                    help="bigger is more accurate and slower")
    ap.add_argument("--clips", default="")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--translate", action="store_true", help="English subtitles from any language")
    ap.add_argument("--recue", action="store_true", help="rebuild subtitle lines from the saved words, no new transcription")
    ap.add_argument("--words", default="", help="names Whisper should know, comma separated: Kapadokya,Göreme,Ihlara")
    ap.add_argument("--fix", default="", help="replacements after transcription: Göremi=Göreme")
    a = ap.parse_args()
    if a.recue:
        d = Path(a.log_dir); sj = d / "subs" / "subs.json"
        subs = json.loads(sj.read_text())
        for k, v in subs.items():
            if v.get("words"):
                v["words"] = fix_words(v["words"], a.fix)
                v["cues"] = cues_from_words(v["words"])
                v["text"] = " ".join(q["text"].replace("\n", " ") for q in v["cues"])
                write_srt(v["cues"], d / "subs" / f"{k}.srt")
        sj.write_text(json.dumps(subs, ensure_ascii=False, indent=1))
        print(json.dumps({"ok": True, "recued": {k: len(v.get("cues", [])) for k, v in subs.items()}})); return
    try:
        from faster_whisper import WhisperModel
    except ImportError:
        sys.exit(json.dumps({"ok": False, "error": "faster-whisper is not installed: run doctor.py, ask the user, then doctor.py --install --yes"}))
    try:
        wdir = model_path(f"whisper-{a.model}/model.bin").parent
        for f in ("config.json", "tokenizer.json", "vocabulary." + ("json" if a.model == "large-v3" else "txt")):
            model_path(f"whisper-{a.model}/{f}")
    except ModelMissing as e:
        sys.exit(json.dumps({"ok": False, "error": str(e)}))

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
        sys.exit(json.dumps({"ok": False, "error": "no clips with voices (use --all or --clips)"}))

    cleaned = {}
    cj = d / "clean" / "clean.json"
    if cj.exists():
        cleaned = {k: v["file"] for k, v in json.loads(cj.read_text()).items() if v.get("ok")}
    model = WhisperModel(str(wdir), device="cpu", compute_type="int8", local_files_only=True)
    out_dir = d / "subs"
    out_dir.mkdir(exist_ok=True)
    res = {}
    for c in todo:
        src = cleaned.get(c["id"], c["path"])
        print(f"transcribing {c['id']}", file=sys.stderr)
        prompt = {"tr": "Eee, ııı, şey, yani... Hmm, işte.", "en": "Um, uh, like, you know... Hmm."}.get(a.lang)
        if a.words:
            prompt = f"{prompt or ''} {', '.join(x.strip() for x in a.words.split(','))}.".strip()
        segs, info = model.transcribe(load_audio(src), initial_prompt=prompt, language=None if a.lang == "auto" else a.lang, vad_filter=True,
                                      hotwords=a.words.replace(",", " ") or None,
                                      word_timestamps=True, beam_size=5, condition_on_previous_text=False,
                                      task="translate" if a.translate else "transcribe")
        words, text = [], []
        for s in segs:
            if s.no_speech_prob > 0.6 or s.avg_logprob < -1.0 or s.compression_ratio > 2.4:
                continue
            text.append(s.text.strip())
            for w in (s.words or []):
                if w.word.strip():
                    words.append({"w": w.word.strip(), "s": float(w.start), "e": float(w.end), "p": float(w.probability)})
        words, text = fix_words(words, a.fix), [fix_text(x, a.fix) for x in text]
        cues = cues_from_words(words)
        conf = round(sum(w["p"] for w in words) / len(words), 2) if words else None
        srt = out_dir / f"{c['id']}.srt"
        if cues:
            write_srt(cues, srt)
        res[c["id"]] = {"language": info.language, "text": " ".join(text), "cues": cues,
                        "confidence": conf, "srt": str(srt) if cues else None, "source": src, "words": words}
    (out_dir / "subs.json").write_text(json.dumps(res, ensure_ascii=False, indent=1))
    print(json.dumps({"ok": True, "json": str(out_dir / "subs.json"),
                      "clips": {k: {"lang": v["language"], "cues": len(v["cues"]), "confidence": v["confidence"],
                                    "text": v["text"][:120]} for k, v in res.items()}}, ensure_ascii=False))


if __name__ == "__main__":
    main()
