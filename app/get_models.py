"""Downloads the face models for People into the image (run by the Dockerfile).

OpenCV Zoo (Apache 2.0): YuNet finds faces, SFace tells them apart. Each is checked against its
known checksum, and the build stops if either ever differs.
"""
import hashlib
import os
import sys
import urllib.request

BASE = "https://media.githubusercontent.com/media/opencv/opencv_zoo/main/models/"
MODELS = (("face_detection_yunet/face_detection_yunet_2023mar.onnx", "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4"),
          ("face_recognition_sface/face_recognition_sface_2021dec.onnx", "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79"))

out = sys.argv[1] if len(sys.argv) > 1 else "models"
os.makedirs(out, exist_ok=True)
for path, want in MODELS:
    data = urllib.request.urlopen(BASE + path, timeout=300).read()
    got = hashlib.sha256(data).hexdigest()
    if got != want:
        raise SystemExit(f"{path}: checksum {got}, expected {want}")
    with open(os.path.join(out, path.split("/")[1]), "wb") as f:
        f.write(data)
    print(f"{path}: {len(data):,} bytes, checksum ok")
