"""Local Mac microphone simulation. No recordings from actual calls."""

import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from telemed.web_speech import Buffer, Speech

PHRASES = [
    "Как дела?",
    "Здравствуйте!",
    "Да.",
    "Нет.",
    "Спасибо.",
    "Доброе утро.",
    "У меня болит голова.",
    "Сколько вам лет?",
    "Где болит?",
    "Уже три дня.",
    "Меня хорошо слышно?",
    "Температуры нет.",
]


def examples(rate=165):
    rng = np.random.default_rng(42)
    with tempfile.TemporaryDirectory() as folder:
        for i, phrase in enumerate(PHRASES):
            dst = str(Path(folder) / f"{i}.aiff")
            subprocess.run(["say", "-v", "Milena", "-r", str(rate), "-o", dst, phrase], check=True)
            audio = decode_audio(dst)
            audio = audio / np.max(np.abs(audio))
            audio = np.pad(audio, (8000, 16000 - len(audio) % 1600))
            if rate == 165:
                for peak in (10000, 380):
                    yield phrase, f"peak={peak}", (audio * peak).round().astype("<i2").tobytes()
            else:
                noisy = (audio * 5000).round() + rng.normal(0, 95, len(audio))
                yield phrase, "fast+noise", noisy.astype("<i2").tobytes()


def stream(engine, pcm):
    buf = Buffer()
    lines = []
    for i in range(0, len(pcm), 3200):
        if buf.add(pcm[i : i + 3200], i / 32000):
            lines.append(engine.decode(b"".join(buf.data)))
            buf = Buffer(levels=buf.levels)
    if buf.data:
        lines.append(engine.decode(b"".join(buf.data)))
    return " ".join(lines).strip()


def words(s):
    return re.findall("[а-я]+", s.lower().replace("ё", "е"))


def main():
    engine = Speech()
    results = {}
    for rate in (165, 230):
        for phrase, profile, pcm in examples(rate):
            start = time.monotonic()
            result = stream(engine, pcm)
            ok = words(result) == words(phrase)
            results.setdefault(profile, []).append(ok)
            print(
                "+" if ok else "-",
                profile,
                phrase,
                "→",
                result or "∅",
                round(time.monotonic() - start, 2),
                flush=True,
            )
    for profile, hits in results.items():
        print(f"{profile}: {sum(hits)}/{len(hits)}")
    print("Model:", "Turbo (MLX)" if engine.turbo else "small (CPU)")
    noise = np.random.default_rng(42).normal(0, 120, 48000).astype("<i2")
    assert not stream(engine, noise.tobytes()), "Noise produced text"
    assert not stream(engine, bytes(64000)), "Silence produced text"
    if not all(all(hits) for hits in results.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
