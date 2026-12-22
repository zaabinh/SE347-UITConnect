"""Provision at build time or before local startup. No runtime downloads."""
import argparse
import hashlib
import os
import shutil
import tempfile
import urllib.request
from pathlib import Path

MODEL = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
REVISION = "e8f8c211226b894fcb81acc59f3b34ba3efd5f42"
WEIGHTS = "model_qint8_avx512_vnni.onnx"
FILES = {
    WEIGHTS: "783fea82d71a58179b830a4dbd2d58447e640609e98eedf9ffa12622d375a672",
    "tokenizer.json": "2c3387be76557bd40970cec13153b3bbf80407865484b209e655e5e4729076b8",
}
DIRECTORY = Path(os.getenv("MODEL_DIR", "models"))


def verify(path: Path, name: str) -> None:
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != FILES[name]:
            raise ValueError("Artifact checksum mismatch")


def provision(source: Path | None, target: Path = DIRECTORY) -> None:
    target.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=target) as temporary:
        for name in FILES:
            path = Path(temporary) / name
            if source:
                shutil.copyfile(source / name, path)
            else:
                filename = f"onnx/{name}" if name == WEIGHTS else name
                url = f"https://huggingface.co/{MODEL}/resolve/{REVISION}/{filename}"
                with urllib.request.urlopen(url, timeout=120) as response, path.open("wb") as output:
                    shutil.copyfileobj(response, output)
            verify(path, name)
        for name in FILES:
            (Path(temporary) / name).replace(target / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--source", type=Path)
    provision(parser.parse_args().source)
