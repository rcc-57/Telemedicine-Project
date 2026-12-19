import asyncio
import struct
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import numpy as np

from telemed.web_speech import Buffer, Speech, UnclearSpeech


def tone(peak):
    return (np.sin(2 * np.pi * 220 * np.arange(1600) / 16000) * peak).astype("<i2").tobytes()


class AudioTests(unittest.TestCase):
    def test_quiet_short_vowel_and_preroll(self):
        buf = Buffer()
        for i in range(6):
            buf.add(bytes(3200), i / 10)
        # One voiced 20 ms frame is enough to start recording a candidate.
        buf.add(tone(100)[:640] + bytes(2560), 0.6)
        self.assertEqual(len(buf.data), 5)
        for i in range(7):
            self.assertFalse(buf.add(bytes(3200), 0.7 + i / 10))
        self.assertTrue(buf.add(bytes(3200), 1.4))

    def test_moderate_pause_is_not_a_boundary(self):
        buf = Buffer()
        for block in [tone(2000)] * 4 + [bytes(3200)] * 6 + [tone(240)] * 4:
            self.assertFalse(buf.add(block, 0))
        self.assertEqual(buf.silence, 0)

    def test_normalization_and_padding_without_vad_trimming(self):
        worker = Speech()
        worker.turbo = True
        with (
            patch(
                "faster_whisper.vad.get_speech_timestamps", return_value=[dict(start=600, end=1500)]
            ),
            patch.object(worker, "decode_turbo", return_value="Тест") as decode,
        ):
            self.assertEqual(worker.decode(tone(250)), "Тест")
            wave = decode.call_args.args[0]
            self.assertEqual(len(wave), 1600 + 8000)
            self.assertGreater(np.max(wave), 0.2)
            self.assertLessEqual(np.max(abs(wave)), 1.0)

    def test_noise_is_not_sent_to_whisper(self):
        worker = Speech()
        worker.turbo = True
        with (
            patch("faster_whisper.vad.get_speech_timestamps", return_value=[]),
            patch.object(worker, "decode_turbo") as decode,
        ):
            self.assertFalse(worker.decode(bytes(3200)))
            decode.assert_not_called()

    def test_second_local_attempt_for_empty_turbo_result(self):
        worker = Speech()
        worker.turbo = True
        worker.model = Mock()
        segment = SimpleNamespace(text="Ответ", avg_logprob=-0.4, compression_ratio=1.1)
        worker.model.transcribe.return_value = ([segment], None)
        with (
            patch("faster_whisper.vad.get_speech_timestamps", return_value=[{}]),
            patch.object(worker, "decode_turbo", return_value=""),
        ):
            self.assertEqual(worker.decode(tone(300)), "Ответ")
            self.assertFalse(worker.model.transcribe.call_args.kwargs["vad_filter"])
            worker.model.transcribe.return_value = ([], None)
            with self.assertRaises(UnclearSpeech):
                worker.decode(tone(300))


class StreamTests(unittest.IsolatedAsyncioTestCase):
    async def test_roles_adapt_independently_and_reject_duplicate_after_pause(self):
        room = SimpleNamespace(run=7, ai="on", buffers={}, pending=0, send=AsyncMock())
        worker = Speech()
        for i in range(30):
            for role, amp in (("doctor", 120), ("patient", 0)):
                packet = struct.pack("<II", 7, i) + tone(amp)
                await worker.accept(room, role, packet)
        # Only the initial noise candidate is submitted for further VAD.
        self.assertEqual(worker.jobs.qsize(), 1)
        for i in range(30, 39):
            packet = struct.pack("<II", 7, i) + tone(100 if i == 30 else 0)
            await worker.accept(room, "patient", packet)
        self.assertEqual(worker.jobs.qsize(), 2)
        await worker.accept(room, "patient", struct.pack("<II", 7, 38) + tone(500))
        self.assertFalse(room.buffers["patient"].data)
        self.assertEqual(worker.metrics["received"], 69)

    async def test_unclear_speech_notifies_and_releases_queue(self):
        room = SimpleNamespace(run=7, ai="on", pending=1, send=AsyncMock())
        worker = Speech()
        worker.jobs.put_nowait((room, 7, "doctor", 0, 10**11, tone(280)))
        with patch.object(worker, "decode", side_effect=UnclearSpeech):
            task = asyncio.create_task(worker.process())
            try:
                await asyncio.wait_for(worker.jobs.join(), 2)
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
        self.assertEqual(room.pending, 0)
        self.assertEqual(worker.metrics["unclear"], 1)
        self.assertTrue(worker.redactions.empty())
        self.assertIn("Повторите", str(room.send.await_args_list))
