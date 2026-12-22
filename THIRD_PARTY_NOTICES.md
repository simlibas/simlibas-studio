# Third-party notices

None of these files ship inside the skill. `doctor.py` downloads them once, at fixed versions and only after the
user agrees, and checks each against its SHA-256. They are model weights only; nothing downloaded is run or imported.

## Silero VAD (silero_vad.onnx)

Silero VAD by the Silero Team, MIT License. Used to find where people talk.

## RNNoise speech model (sh.rnnn)

The "somnolent-hogwash" model (2018-09-01) from GregorR's rnnoise-models project, used through ffmpeg's `arnndn`
filter. That project states that the models are not creative works and are not subject to copyright.
RNNoise itself is © Xiph.Org Foundation and Jean-Marc Valin, BSD-3-Clause License.

## YuNet face detector (yunet.onnx)

face_detection_yunet_2023mar.onnx from the OpenCV Zoo project, MIT License, Copyright (c) 2020 Shiqi Yu.

## Whisper speech model (whisper-base, -small, -medium or -large-v3)

OpenAI Whisper model weights (MIT License), in the CTranslate2 format converted by SYSTRAN, run with
faster-whisper by SYSTRAN (MIT License).
