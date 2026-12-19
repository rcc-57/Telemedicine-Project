import asyncio
import base64
import hashlib
import unittest
from unittest.mock import patch

from telemed.web import Room, Service, picture


class Socket:
    def __init__(self):
        self.events = []
        self.closed = False

    async def send_str(self, data):
        import json

        self.events.append(json.loads(data))

    async def close(self):
        self.closed = True


class BrowserRoomTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.service = Service(ai_ready=True)
        self.room = self.service.rooms["ABC123"] = Room("ABC123")
        self.a, self.b = Socket(), Socket()
        await self.room.connect("doctor", self.a, True)
        await self.room.connect("patient", self.b, True)

    async def emit(self, role, kind, **data):
        await self.service.handle(self.room, role, dict(epoch=self.room.epoch, type=kind, **data))

    async def test_roles_consent_and_revocation(self):
        await self.emit("patient", "start")
        self.assertEqual(self.room.ai, "off")
        await self.emit("doctor", "start")
        await self.emit("doctor", "allow")
        self.assertEqual(self.room.ai, "ask")
        await self.emit("patient", "allow")
        token = self.room.run
        self.assertEqual(self.room.ai, "on")
        await self.emit("patient", "revoke")
        self.assertNotEqual(token, self.room.run)
        self.assertIsNone(self.room.cleaner)
        self.assertEqual(self.room.ai, "off")

    async def test_old_data_cleared_on_new_patient(self):
        old = self.room.epoch
        for _ in range(2):
            await self.emit("doctor", "chat", text="Привет", id="one")
        self.assertEqual(len(self.room.chat), 1)
        await self.service.leave(self.room, "patient")
        await self.room.connect("patient", Socket(), True)
        await self.service.handle(
            self.room, "doctor", dict(epoch=old, type="chat", text="old", id="two")
        )
        self.assertFalse(self.room.chat)
        self.assertNotEqual(old, self.room.epoch)
        await self.service.leave(self.room, "doctor")
        self.assertFalse(self.service.rooms)

    async def test_anonymizer_failure_hides_source(self):
        await self.emit("doctor", "start")
        await self.emit("patient", "allow")
        worker = self.service.speech
        self.room.pending = 1
        worker.jobs.put_nowait((self.room, self.room.run, "patient", 0, 10**11, b""))
        with (
            patch.object(worker, "decode", return_value="Секрет"),
            patch.object(self.room.cleaner, "clean", side_effect=TimeoutError()),
        ):
            task = asyncio.create_task(worker.process())
            await asyncio.wait_for(worker.jobs.join(), 1)
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        self.assertFalse(self.room.rows)
        self.assertNotIn("Секрет", str(self.a.events + self.b.events))
        self.assertEqual(worker.metrics["errors"], 1)

    def test_invalid_images(self):
        data = b"not a png"
        for digest in ["wrong", hashlib.sha256(data).hexdigest()]:
            with self.assertRaises((ValueError, OSError)):
                picture(base64.b64encode(data), digest)

    async def test_unapproved_or_stale_audio_never_enters_buffer(self):
        import struct

        packet = lambda: struct.pack("<II", self.room.run, 0) + b"\x00\x30" * 1600
        worker = self.service.speech
        await self.emit("doctor", "start")
        await worker.accept(self.room, "patient", packet())
        self.assertFalse(self.room.buffers)
        await self.emit("patient", "allow")
        old = packet()
        await worker.accept(self.room, "patient", old)
        self.assertTrue(self.room.buffers)
        await self.emit("patient", "revoke")
        await self.emit("doctor", "start")
        await self.emit("patient", "allow")
        await worker.accept(self.room, "patient", old)
        self.assertFalse(self.room.buffers)


class WebsocketTests(unittest.IsolatedAsyncioTestCase):
    async def test_origin_third_person_reconnect_and_rotation(self):
        from aiohttp import WSServerHandshakeError
        from aiohttp.test_utils import TestClient, TestServer

        hosts = set()
        service = Service(demo=True)
        async with TestClient(TestServer(service.application(hosts))) as client:
            origin = str(client.make_url("/")).rstrip("/")
            hosts.add(client.make_url("/").authority)

            async def join(**params):
                sock = await client.ws_connect("/ws", origin=origin)
                await sock.send_json(params)
                return sock, await sock.receive_json(timeout=3)

            with self.assertRaises(WSServerHandshakeError):
                await client.ws_connect("/ws", origin="https://invalid.example")
            a, owner = await join(type="create")
            code = owner["code"]
            b, patient = await join(type="join", code=code)
            _, denied = await join(type="join", code=code)
            self.assertEqual(denied["type"], "denied")
            await b.close()
            await asyncio.sleep(0.02)
            _, bad = await join(type="resume", role="patient", code=code, token="bad-token")
            self.assertEqual(bad["type"], "denied")
            c, resumed = await join(
                type="resume", role="patient", code=code, token=patient["token"]
            )
            self.assertEqual(resumed["epoch"], patient["epoch"])
            await c.send_json({"type": "leave"})
            await c.close()
            await asyncio.sleep(0.02)
            d, replaced = await join(type="join", code=code)
            self.assertNotEqual(replaced["epoch"], patient["epoch"])
            await d.close()
            await a.close()
