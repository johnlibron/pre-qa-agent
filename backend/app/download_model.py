"""Download the text classifier's model files: ``python -m app.download_model [target_dir]``.

The model is cross-encoder/nli-deberta-v3-base (Apache-2.0), as the quantized ONNX export
published at Xenova/nli-deberta-v3-base. The revision and checksums are pinned, so every build
classifies with exactly the same model. About 250 MB.
"""

from __future__ import annotations

import hashlib
import sys
import urllib.request
from pathlib import Path

from app.classifier import DEFAULT_MODEL_DIR

REPO = "Xenova/nli-deberta-v3-base"
REVISION = "80a99030ce45a69a39ea2a6f50756d03859ff521"
FILES = {
    "config.json": ("config.json", "cedce9043e58e52f0f6fc31e8c87ec518092a742851e80eddbb651d36a0c754f"),
    "tokenizer.json": ("tokenizer.json", "a86f883318afa11c8c10466f1bf4efaeb6ded28a52cbe57217a8fa0d0a2a87df"),
    "model_quantized.onnx": (
        "onnx/model_quantized.onnx",
        "9d83d9d0ba179cab8b78b942dcc42756da7712b2bbe101a2a4c25fdfa7968e2f",
    ),
}


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download(target: Path = DEFAULT_MODEL_DIR) -> Path:
    target.mkdir(parents=True, exist_ok=True)
    for name, (remote, expected) in FILES.items():
        path = target / name
        if path.is_file() and _sha256(path) == expected:
            print(f"ok       {path}")
            continue
        url = f"https://huggingface.co/{REPO}/resolve/{REVISION}/{remote}"
        print(f"download {url}")
        partial = path.with_suffix(path.suffix + ".part")
        urllib.request.urlretrieve(url, partial)
        actual = _sha256(partial)
        if actual != expected:
            partial.unlink()
            raise SystemExit(f"{name}: checksum {actual} doesn't match the pinned {expected}")
        partial.replace(path)
    return target


if __name__ == "__main__":
    download(Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_MODEL_DIR)
