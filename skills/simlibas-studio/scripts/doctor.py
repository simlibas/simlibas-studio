#!/usr/bin/env python3
"""Checks that everything the skill needs is installed, and says exactly how to fix what is missing.

  python doctor.py                              # check; lists what it would install or download
  python doctor.py --install --yes              # install missing Python packages (fixed versions), after the user agrees
  python doctor.py --models core,whisper-small --yes   # download the models, after the user agrees

Nothing is installed or downloaded without --yes. Show the user 'ask_user_first' and wait for a yes.

Prints JSON: ok, and for each problem a 'fix' line for this operating system.
"""
import argparse, importlib, json, os, platform, shutil, subprocess, sys
from pathlib import Path

import hashlib
import os
import sys
import urllib.request

GH = "https://raw.githubusercontent.com"


HF = "https://huggingface.co/Systran"


WHISPER_REV = {"base": "ebe41f70d5b6dfa9166e2c581c45c9c0cfc57b66", "small": "536b0662742c02347bc0e980a01041f333bce120",
               "medium": "08e178d48790749d25932bbc082711ddcfdfbc4f", "large-v3": "edaa852ec7e145841d8ffdb056a99866b5f0a478"}


MODEL_FILES = {
    "silero_vad.onnx": (GH + "/snakers4/silero-vad/446da2ad95fc90d67a3b12e12ea3f5410b9b3ec4/src/silero_vad/data/silero_vad.onnx",
                        "f6f4407b41e05e277e7f5cfd9b9ae957b1dfe763c6076a934734c0b448e09b31", 2204103),
    "sh.rnnn": (GH + "/GregorR/rnnoise-models/3eee541a283fd3b8f81b85b1748e3b9ccbefa04d/somnolent-hogwash-2018-09-01/sh.rnnn",
                "70bb6685eb0c2a1d18e2918dca3fbfbd39317010b1802eb1b6ea73a92f3fdec0", 297646),
    "yunet.onnx": ("https://media.githubusercontent.com/media/opencv/opencv_zoo/48b10fa505aeb51fbd127fc60a5c660040e823b7"
                   "/models/face_detection_yunet/face_detection_yunet_2023mar.onnx",
                   "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4", 232589),
    "whisper-base/config.json": (f"{HF}/faster-whisper-base/resolve/{WHISPER_REV['base']}/config.json",
                                 "56a6d8110d311f19c8f0471e562832c7527f146b567275bfca59fcf7c184da9a", 2309),
    "whisper-base/model.bin": (f"{HF}/faster-whisper-base/resolve/{WHISPER_REV['base']}/model.bin",
                               "d01c3014881c9c6f3133c182f3d2887eb6ca1c789a7538c5c007196857a0a6a9", 145217532),
    "whisper-base/tokenizer.json": (f"{HF}/faster-whisper-base/resolve/{WHISPER_REV['base']}/tokenizer.json",
                                    "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab", 2203239),
    "whisper-base/vocabulary.txt": (f"{HF}/faster-whisper-base/resolve/{WHISPER_REV['base']}/vocabulary.txt",
                                    "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913", 459861),
    "whisper-small/config.json": (f"{HF}/faster-whisper-small/resolve/{WHISPER_REV['small']}/config.json",
                                  "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828", 2370),
    "whisper-small/model.bin": (f"{HF}/faster-whisper-small/resolve/{WHISPER_REV['small']}/model.bin",
                                "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671", 483546902),
    "whisper-small/tokenizer.json": (f"{HF}/faster-whisper-small/resolve/{WHISPER_REV['small']}/tokenizer.json",
                                     "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab", 2203239),
    "whisper-small/vocabulary.txt": (f"{HF}/faster-whisper-small/resolve/{WHISPER_REV['small']}/vocabulary.txt",
                                     "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913", 459861),
    "whisper-medium/config.json": (f"{HF}/faster-whisper-medium/resolve/{WHISPER_REV['medium']}/config.json",
        "3622a2ddc41ec0e0fd4e68c13c6830f03b90c38d89aaad184de02c8c642cf807", 2257),
    "whisper-medium/model.bin": (f"{HF}/faster-whisper-medium/resolve/{WHISPER_REV['medium']}/model.bin",
        "9b45e1009dcc4ab601eff815b61d80e60ce3fd8c74c1a14f4a282258286b51ae", 1527906378),
    "whisper-medium/tokenizer.json": (f"{HF}/faster-whisper-medium/resolve/{WHISPER_REV['medium']}/tokenizer.json",
        "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab", 2203239),
    "whisper-medium/vocabulary.txt": (f"{HF}/faster-whisper-medium/resolve/{WHISPER_REV['medium']}/vocabulary.txt",
        "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913", 459861),
    "whisper-large-v3/config.json": (f"{HF}/faster-whisper-large-v3/resolve/{WHISPER_REV['large-v3']}/config.json",
        "a9306624f5ec14270a014b647e5c316b6e03a662c369758d1b90697a7b0655b9", 2394),
    "whisper-large-v3/model.bin": (f"{HF}/faster-whisper-large-v3/resolve/{WHISPER_REV['large-v3']}/model.bin",
        "69f74147e3334731bc3a76048724833325d2ec74642fb52620eda87352e3d4f1", 3087284237),
    "whisper-large-v3/preprocessor_config.json": (f"{HF}/faster-whisper-large-v3/resolve/{WHISPER_REV['large-v3']}/preprocessor_config.json",
        "7ccc62c6f2765af1f3b46c00c9b5894426835a05021c8b9c01eecb6dfb542711", 340),
    "whisper-large-v3/tokenizer.json": (f"{HF}/faster-whisper-large-v3/resolve/{WHISPER_REV['large-v3']}/tokenizer.json",
        "6d8cbd7cd0d8d5815e478dac67b85a26bbe77c1f5e0c6d76d1ce2abc0e5f21ca", 2480617),
    "whisper-large-v3/vocabulary.json": (f"{HF}/faster-whisper-large-v3/resolve/{WHISPER_REV['large-v3']}/vocabulary.json",
        "c69260f2ab26d659b7c398f9a2b2b48ed0df16c3b47d7326782fd9cba71690c1", 1068114),
}


MODEL_SETS = {"core": ["silero_vad.onnx", "sh.rnnn", "yunet.onnx"],
              "whisper-base": [k for k in MODEL_FILES if k.startswith("whisper-base/")],
              "whisper-small": [k for k in MODEL_FILES if k.startswith("whisper-small/")],
              "whisper-medium": [k for k in MODEL_FILES if k.startswith("whisper-medium/")],
              "whisper-large-v3": [k for k in MODEL_FILES if k.startswith("whisper-large-v3/")]}


def model_dir():
    return Path(os.environ.get("SIMLIBAS_STUDIO_MODELS") or Path.home() / ".cache" / "simlibas-studio")


def download_model(name):
    url, sha, _ = MODEL_FILES[name]
    p = model_dir() / name
    if p.exists():
        return p
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(p.name + ".part")
    print(f"downloading {name}", file=sys.stderr)
    urllib.request.urlretrieve(url, tmp)
    h = hashlib.sha256()
    with open(tmp, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    if h.hexdigest() != sha:
        tmp.unlink(missing_ok=True)
        raise RuntimeError(f"{name} failed its SHA-256 check and was deleted; nothing was used. Try again later.")
    tmp.replace(p)
    return p


NEW = sys.version_info >= (3, 12)
PKGS = {"cv2": "opencv-python-headless==" + ("5.0.0.93" if NEW else "4.12.0.88"),
        "numpy": "numpy==" + ("2.5.3" if NEW else "2.2.6"),
        "onnxruntime": "onnxruntime==" + ("1.29.0" if NEW else "1.22.1"),
        "faster_whisper": "faster-whisper==1.2.1"}
OPTIONAL = {"faster_whisper"}
HOSTS = {"raw.githubusercontent.com": "GitHub", "media.githubusercontent.com": "GitHub", "huggingface.co": "Hugging Face"}
WHAT = {"silero_vad.onnx": "Silero VAD voice detector (MIT)", "sh.rnnn": "RNNoise speech-cleaning weights (BSD)",
        "yunet.onnx": "YuNet face detector for vertical reframing (MIT)",
        "whisper-base": "Whisper base speech-to-text, CTranslate2 format (MIT)",
        "whisper-small": "Whisper small speech-to-text, CTranslate2 format (MIT)",
        "whisper-medium": "Whisper medium speech-to-text, CTranslate2 format (MIT)",
        "whisper-large-v3": "Whisper large-v3 speech-to-text, CTranslate2 format (MIT)"}


def model_plan(sets):
    items, total = [], 0
    for s in sets:
        names = [n for n in MODEL_SETS[s] if not (model_dir() / n).exists()]
        if not names:
            continue
        size = sum(MODEL_FILES[n][2] for n in names)
        total += size
        groups = [n for n in names] if s == "core" else [s]
        for g in groups:
            files = [g] if s == "core" else names
            host = MODEL_FILES[files[0]][0].split("/")[2]
            items.append({"model": WHAT[g], "from": f"{host} ({HOSTS[host]}), fixed version",
                          "size_mb": round(sum(MODEL_FILES[f][2] for f in files) / 1e6, 1)})
    return items, total


FILTERS = {"subtitles": "burning subtitles (libass)", "vidstabdetect": "stabilisation (vid.stab)",
           "arnndn": "noise cleaning (RNNoise)", "lut3d": "looks / LUTs", "afftdn": "noise cleaning"}


def ffmpeg_fix():
    s = platform.system()
    if s == "Windows":
        return "winget install Gyan.FFmpeg   (full build; then open a new terminal)"
    if s == "Darwin":
        return "brew install ffmpeg"
    return "sudo apt install ffmpeg   (or your distribution's package manager)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--install", action="store_true", help="install the missing Python packages (fixed versions)")
    ap.add_argument("--models", default="", help="comma list of model sets to download: core, whisper-base, whisper-small, whisper-medium, whisper-large-v3")
    ap.add_argument("--yes", action="store_true", help="the user has agreed; without it nothing is installed or downloaded")
    a = ap.parse_args()
    problems, notes = [], []
    if sys.version_info < (3, 10):
        problems.append({"what": f"Python {platform.python_version()} is too old", "fix": "install Python 3.10 or newer from python.org"})
    for tool in ("ffmpeg", "ffprobe"):
        if not shutil.which(tool):
            problems.append({"what": f"{tool} not found", "fix": ffmpeg_fix()})
    if shutil.which("ffmpeg"):
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True).stdout
        for f, why in FILTERS.items():
            if f" {f} " not in out:
                problems.append({"what": f"ffmpeg has no '{f}' filter: {why} will not work",
                                 "fix": "install a full ffmpeg build: " + ffmpeg_fix()})
    missing = []
    for mod, pkg in PKGS.items():
        try:
            importlib.import_module(mod)
        except Exception:
            missing.append(pkg)
            (notes if mod in OPTIONAL else problems).append(
                {"what": f"Python package {pkg} missing" + (" (needed only for subtitles)" if mod in OPTIONAL else "")})
    ask = {}
    if missing:
        if a.install and a.yes:
            r = subprocess.run([sys.executable, "-m", "pip", "install", *missing], capture_output=True, text=True)
            notes.append({"what": "pip install " + " ".join(missing), "result": "ok" if r.returncode == 0 else r.stderr[-400:]})
        else:
            ask["install_packages"] = {"packages": missing, "from": "PyPI (pip), fixed versions",
                                       "then_run": "doctor.py --install --yes"}
    sets = [s.strip() for s in (a.models or "core,whisper-small").split(",") if s.strip()]
    bad = [s for s in sets if s not in MODEL_SETS]
    if bad:
        sys.exit(json.dumps({"ok": False, "error": f"unknown model set {bad}; use one of {list(MODEL_SETS)}"}))
    items, total = model_plan(sets)
    if items and a.models and a.yes:
        for s in sets:
            for n in MODEL_SETS[s]:
                try:
                    download_model(n)
                except Exception as e:
                    problems.append({"what": f"{n}: {e}"})
                    break
        items, total = model_plan(sets)
        if not items:
            notes.append({"what": f"models ready in {model_dir()}"})
    if items:
        ask["download_models"] = {"items": items, "total_mb": round(total / 1e6, 1), "saved_in": str(model_dir()),
                                  "note": "weights only, checked against SHA-256 before use",
                                  "then_run": f"doctor.py --models {','.join(sets)} --yes"}
    free = shutil.disk_usage(Path.home()).free / 1e9
    if free < 3:
        notes.append({"what": f"only {free:.1f} GB free; cleaned copies, graded copies and the subtitle model need space"})
    res = {"ok": not problems, "system": f"{platform.system()} {platform.machine()}, Python {platform.python_version()}",
           "problems": problems, "notes": notes}
    if ask:
        res["ask_user_first"] = ask
    print(json.dumps(res, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
