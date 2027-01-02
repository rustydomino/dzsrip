"""Synthetic Surya-shaped CLI, invoked as a real subprocess by executor tests."""

import json
import os
import subprocess
import sys
import time
from pathlib import Path

from PIL import Image


inputs = Path(sys.argv[1])
assert sys.argv[2] == "--output_dir" and len(sys.argv) == 4
output = Path(sys.argv[3]) / inputs.name
mode = os.environ.get("FAKE_SURYA_MODE", "success")
report = Path(os.environ["FAKE_SURYA_REPORT"])
files = sorted(inputs.iterdir())
assert all(item.is_symlink() for item in files)
info = {
    "workspace": str(inputs.parent), "names": [item.name for item in files],
    "targets": [str(item.resolve()) for item in files], "argv": sys.argv[1:],
    "pid": os.getpid(),
}
if mode in ("child_timeout", "orphan_success", "child_ignores_term"):
    if mode == "child_ignores_term":
        ready = inputs.parent / "child.ready"
        child = subprocess.Popen([
            sys.executable, "-c",
            "import signal,time,sys; from pathlib import Path; "
            "signal.signal(signal.SIGTERM, signal.SIG_IGN); "
            "Path(sys.argv[1]).write_text('ready'); time.sleep(120)", str(ready),
        ])
        while not ready.exists():
            time.sleep(0.005)
    else:
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    info["child_pid"] = child.pid
with report.open("a", encoding="utf-8") as stream:
    stream.write(json.dumps(info) + "\n")
print("fake Surya startup", flush=True)
print("synthetic diagnostic", file=sys.stderr, flush=True)
if mode in ("timeout", "child_timeout", "child_ignores_term"):
    time.sleep(120)
if mode == "missing":
    # An unrelated JSON file must never be selected as a fallback.
    output.parent.mkdir(parents=True, exist_ok=True)
    (output.parent / "other.json").write_text("{}")
    sys.exit(0)

payload = {}
for item in reversed(files):
    with Image.open(item) as image:
        width, height = image.size
        marker = image.getpixel((0, 0))[0]
    payload[item.stem] = [{
        "image_bbox": [0, 0, width, height], "page": 99,
        "text_lines": [
            {
                "text": f"  圖 {marker} <b>e\u0301</b>\r\n ",
                "bbox": [1, 10, width, height],
                "polygon": [[1, 10], [width, 10], [width, height], [1, height]],
                "confidence": 0.01, "chars": [], "words": [],
            },
            {"text": "", "bbox": [1, 1, width, 8], "polygon": None, "confidence": None},
            {"text": "   ", "bbox": [1, 8, width, 10]},
        ] if mode != "empty_lines" else [],
    }]
first = next(iter(payload))
if mode == "missing_key":
    del payload[first]
elif mode == "extra_key":
    payload["999999"] = payload[first]
elif mode == "filename_key":
    payload[first + ".png"] = payload.pop(first)
elif mode == "zero_pages":
    payload[first] = []
elif mode == "multiple_pages":
    payload[first] *= 2
elif mode == "bad_entry":
    payload[first] = {}
elif mode == "bad_geometry":
    payload[first][0]["text_lines"][0]["bbox"][2] = 100000
elif mode == "bad_dimensions":
    payload[first][0]["image_bbox"][2] += 1
elif mode == "root_array":
    payload = []
elif mode == "nan":
    payload[first][0]["extra_metadata"] = float("nan")

raw = (" \n" + json.dumps(payload, ensure_ascii=False, indent=1) + " \n\n").encode("utf-8")
if mode == "duplicate_root":
    value = json.dumps(payload[first]).encode("utf-8")
    raw = b'{"' + first.encode() + b'":' + value + b',"' + first.encode() + b'":' + value + b'}'
elif mode == "duplicate_nested":
    raw = raw.replace(b'"text": ', b'"text": "duplicate", "text": ', 1)
elif mode == "overflow":
    raw = raw.replace(b'"confidence": 0.01', b'"confidence": 1e999', 1)
elif mode == "infinity":
    raw = raw.replace(b'"confidence": 0.01', b'"confidence": Infinity', 1)
elif mode == "invalid_utf8":
    raw = b"\xff"
elif mode == "utf16":
    raw = json.dumps(payload).encode("utf-16")
elif mode == "malformed":
    raw = b"{truncated"
output.mkdir(parents=True, exist_ok=True)
destination = output / "results.json"
if mode == "directory_result":
    destination.mkdir()
else:
    destination.write_bytes(raw)
report.with_suffix(".raw").write_bytes(raw)
if mode == "log_flood":
    os.write(1, b"a" * 20000 + b"stdout-end")
    os.write(2, b"b" * 20000 + b"stderr-end")
if mode == "nonzero":
    print("synthetic GPU failure", file=sys.stderr)
    sys.exit(7)
