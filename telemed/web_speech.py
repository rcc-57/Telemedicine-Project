"""Per-call audio buffers, shared local inference, mandatory filtering."""

import asyncio
import logging
import struct
import time
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

import numpy as np

from telemed.speech import WHISPER_PATH

TURBO_PATH = WHISPER_PATH.parent / "turbo"
LOG = logging.getLogger(__name__)


class UnclearSpeech(Exception):
    """Speech was detected but the recognizer could not produce a reliable line."""


@dataclass
class Buffer:
    sequence: int = -1
    data: list = field(default_factory=list)
    pre: deque = field(default_factory=lambda: deque(maxlen=4))
    levels: deque = field(default_factory=lambda: deque(maxlen=20))
    silence: int = 0
    start: float = 0
    last: float = 0

    def add(self, data, now):
        # A vowel can occupy only a fraction of a 100 ms network packet.
        frames = np.frombuffer(data, "<i2").astype("f").reshape(5, 320)
        rms = np.sqrt(np.mean(frames**2, axis=1))
        peak = rms.max()
        # Track the quieter parts of the last two seconds, separately per mic.
        self.levels.append(float(rms.min()))
        floor = sorted(self.levels)[len(self.levels) // 5] if len(self.levels) >= 5 else 0
        if not self.data:
            if peak < max(32, floor * 2.5):
                self.pre.append(data)
                return
            self.start = now - 0.1 * (1 + len(self.pre))
            self.data.extend(self.pre)
            self.pre.clear()
        self.last = now
        self.data.append(data)
        self.silence = self.silence + 1 if peak < max(24, floor * 1.8) else 0
        return len(self.data) >= 200 or self.silence >= (2 if len(self.data) >= 150 else 8)


class Speech:
    def __init__(self):
        self.model = None
        self.turbo = all((TURBO_PATH / f).is_file() for f in ("weights.safetensors", "config.json"))
        self.jobs = asyncio.Queue(32)
        self.redactions = asyncio.Queue(3)
        self.metrics = dict(received=0, dropped=0, completed=0, errors=0, unclear=0)

    def decode_turbo(self, wave):
        try:
            import mlx_whisper

            result = mlx_whisper.transcribe(
                wave,
                path_or_hf_repo=str(TURBO_PATH),
                language="ru",
                temperature=0.0,
                condition_on_previous_text=False,
                without_timestamps=True,
            )
            return " ".join(
                s["text"].strip()
                for s in result["segments"]
                if s["avg_logprob"] > -1.2 and s["compression_ratio"] < 2.4
            ).strip()
        except Exception as exc:
            # Never log audio, plaintext, or exception messages containing it.
            LOG.warning("Whisper Turbo unavailable (%s), using small", type(exc).__name__)
            self.turbo = False
            return ""

    def decode(self, pcm):
        from faster_whisper.vad import get_speech_timestamps

        wave = np.frombuffer(pcm, "<i2").astype("f") / 32768
        wave -= wave.mean()
        wave *= min(40, 0.8 / max(float(np.max(np.abs(wave))), 1e-6))
        wave = np.pad(wave, (3200, 4800))
        # Check for speech once. Feed the original context to Whisper, without
        # trimming quiet consonants or stitching syllables across pauses.
        if not get_speech_timestamps(wave, threshold=0.25, min_speech_duration_ms=64):
            return ""
        if self.turbo:
            text = self.decode_turbo(wave)
            if text:
                return text
        if self.model is None:
            from faster_whisper import WhisperModel

            self.model = WhisperModel(
                str(WHISPER_PATH),
                device="cpu",
                compute_type="int8",
                cpu_threads=4,
                local_files_only=True,
            )
        segments, _ = self.model.transcribe(
            wave,
            language="ru",
            beam_size=5,
            temperature=0,
            condition_on_previous_text=False,
            vad_filter=False,
            without_timestamps=True,
        )
        text = " ".join(
            s.text.strip() for s in segments if s.avg_logprob > -1.2 and s.compression_ratio < 2.4
        ).strip()
        if not text:
            raise UnclearSpeech
        return text

    async def accept(self, room, role, packet):
        if room.ai != "on" or len(packet) != 3208:
            return
        run, seq = struct.unpack_from("<II", packet)
        if run != room.run:
            return
        buf = room.buffers.setdefault(role, Buffer())
        if seq <= buf.sequence:
            return
        gap = seq - buf.sequence - 1
        if gap and buf.sequence >= 0:
            if gap > 2:
                await self.flush(room, role)
                buf = room.buffers.setdefault(role, Buffer())
                await self.lost(room)
            else:
                for _ in range(gap):
                    buf.add(bytes(3200), time.time())
        buf.sequence = seq
        self.metrics["received"] += 1
        if buf.add(packet[8:], time.time()):
            await self.flush(room, role, continuous=True)

    async def lost(self, room):
        self.metrics["dropped"] += 1
        await room.send("notice", text="Пропуск в расшифровке. Проверьте сеть и нагрузку.")

    async def flush(self, room, role, continuous=False):
        buf = room.buffers.pop(role, None)
        if not buf or not buf.data or room.ai != "on":
            return
        if continuous:
            # Remember the background level between phrases on the same mic.
            room.buffers[role] = Buffer(sequence=buf.sequence, levels=buf.levels)
        if self.jobs.full() or room.pending >= 6:
            await self.lost(room)
            return
        room.pending += 1
        self.jobs.put_nowait((room, room.run, role, buf.start, buf.last, b"".join(buf.data)))
        await room.send("progress", text="Распознавание речи…")

    async def process(self, warmup=False):
        # At most one Whisper call and one redaction at a time. Never queue
        # unbounded plaintext or load another copy of the models per room.
        with ThreadPoolExecutor(max_workers=1, thread_name_prefix="whisper") as executor:
            if warmup and self.turbo:
                await asyncio.get_running_loop().run_in_executor(
                    executor, self.decode_turbo, np.zeros(16000, dtype="f")
                )
                if self.turbo:
                    print("Whisper Large v3 Turbo готов (MLX)", flush=True)
            async with asyncio.TaskGroup() as group:
                group.create_task(self.recognize(executor))
                group.create_task(self.redact())

    async def recognize(self, executor):
        while True:
            room, run, role, start, end, pcm = await self.jobs.get()
            handed_off = False
            try:
                if room.ai != "on" or room.run != run:
                    continue
                if time.time() - end > 30:
                    await self.lost(room)
                    continue
                text = await asyncio.get_running_loop().run_in_executor(executor, self.decode, pcm)
                if text and room.run == run:
                    await self.redactions.put((room, run, role, start, text))
                    handed_off = True
            except UnclearSpeech:
                self.metrics["unclear"] += 1
                if room.run == run:
                    await room.send("notice", text="Не удалось разобрать речь. Повторите фразу.")
            except Exception:
                await self.error(room, run, "Ошибка распознавания речи. Повторите фразу.")
            finally:
                if not handed_off:
                    await self.finish(room, run)
                pcm = text = room = None

    async def error(self, room, run, message):
        self.metrics["errors"] += 1
        if room.run == run:
            await room.send("notice", text=message)

    async def finish(self, room, run):
        try:
            if room.run == run:
                room.pending -= 1
                if not room.pending:
                    await room.send("progress", text="Слушаем участников")
        finally:
            self.jobs.task_done()

    async def redact(self):
        while True:
            room, run, role, start, text = await self.redactions.get()
            try:
                if room.run != run:
                    continue
                await room.send("progress", text="Скрываем личные данные…")
                if room.run != run:
                    continue
                # With prior raw text Qwen may return a name from the wrong turn.
                # Retain label numbering, but submit only the current utterance.
                cleaner = room.cleaner
                cleaner.context = ""
                cleaned = await asyncio.to_thread(cleaner.clean, text)
                cleaner.context = ""
                if room.run == run and room.ai == "on":
                    if len(room.rows) >= 2000:
                        await self.lost(room)
                        continue
                    row = dict(role=role, at=int(start * 1000), text=cleaned, id=len(room.rows) + 1)
                    room.rows.append(row)
                    self.metrics["completed"] += 1
                    await room.send("row", row=row)
            except Exception:
                await self.error(room, run, "Ошибка обезличивания. Фрагмент скрыт.")
            finally:
                self.redactions.task_done()
                await self.finish(room, run)
                text = cleaned = cleaner = room = row = None
