"""Download and verify the local MLX model once, during setup only."""

import hashlib
from pathlib import Path
import subprocess

BASE = "https://huggingface.co/mlx-community/whisper-large-v3-turbo/resolve/a4aaeec0636e6fef84abdcbe3544cb2bf7e9f6fb"
DEST = Path(__file__).resolve().parents[1] / "models/whisper/turbo"
FILES = {
    "config.json": "b34fc29e4e11e0a25e812775dd67f4dd16fc2c8eb43d28ae25ff7d660ecb6379",
    "weights.safetensors": "951ed3fc1203e6a62467abb2144a96ce7eafca8fa77e3704fdb8635ff3e7f8a6",
}


def valid(path, digest):
    if not path.is_file():
        return False
    with path.open("rb") as src:
        return hashlib.file_digest(src, "sha256").hexdigest() == digest


def main():
    DEST.mkdir(parents=True, exist_ok=True)
    for name, digest in FILES.items():
        dest = DEST / name
        if valid(dest, digest):
            continue
        temp = dest.with_suffix(".part")
        subprocess.run(
            ["curl", "-fL", "--retry", "2", "-o", str(temp), f"{BASE}/{name}"], check=True
        )
        if not valid(temp, digest):
            raise RuntimeError(f"Ошибка проверки SHA-256 для {name}")
        temp.replace(dest)


if __name__ == "__main__":
    main()
