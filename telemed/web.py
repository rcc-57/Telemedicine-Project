"""Browser rooms. One event loop owns membership, models run outside it."""

import asyncio
import base64
import hashlib
import io
import json
import re
import secrets
import time
from collections import defaultdict, deque
from contextlib import suppress

from aiohttp import WSMsgType, web
from PIL import Image

from Lab_Work_two import MAX_IMAGE, ROOM_TTL
from telemed.speech import ROOT, Anonymizer
from telemed.web_speech import Speech

WEB = ROOT / "web"
ROLES = ("doctor", "patient")
OTHER = dict(zip(ROLES, reversed(ROLES)))


def picture(value, digest):
    data = base64.b64decode(value, validate=True)
    if not 0 < len(data) <= MAX_IMAGE or hashlib.sha256(data).hexdigest() != digest:
        raise ValueError
    with Image.open(io.BytesIO(data)) as img:
        if (
            img.format not in ("PNG", "JPEG", "WEBP", "GIF", "BMP")
            or img.width * img.height > 20000000
        ):
            raise ValueError
        mime = img.get_format_mimetype()
        img.verify()
    return len(data), "data:" + mime + ";base64," + value


class Room:
    def __init__(self, code):
        self.code = code
        self.created = time.time()
        self.ws, self.tokens, self.reserve, self.address = {}, {}, {}, {}
        self.epoch = 0
        self.reset()

    def reset(self):
        self.epoch += 1
        self.chat, self.rows = {}, []
        self.size = self.images = 0
        self.reset_ai()

    def reset_ai(self, state="off"):
        self.run = secrets.randbits(32)
        self.ai = state
        self.pending = 0
        self.buffers = {}
        self.cleaner = Anonymizer() if state == "on" else None

    async def send(self, kind, to=None, **data):
        payload = json.dumps(dict(type=kind, epoch=self.epoch, **data), ensure_ascii=False)
        for role, ws in list(self.ws.items()):
            if (not to or role == to) and not ws.closed:
                with suppress(ConnectionError, TimeoutError):
                    async with asyncio.timeout(3):
                        await ws.send_str(payload)

    async def status(self):
        await self.send("ai", state=self.ai, run=self.run)

    async def connect(self, role, ws, new):
        if new:
            if role == "patient":
                self.reset()
            self.tokens[role] = secrets.token_urlsafe(32)
        self.reserve.pop(role, None)
        self.ws[role] = ws
        await self.send(
            "joined",
            to=role,
            role=role,
            code=self.code,
            token=self.tokens[role],
            created=int(self.created * 1000),
            ttl=ROOM_TTL,
        )
        if not new:
            for row in list(self.chat.values()):
                await self.send("message", to=role, row=row)
            for row in list(self.rows):
                await self.send("row", to=role, row=row)
        await self.send("pair", ready=len(self.ws) == 2)
        await self.status()


class Service:
    def __init__(self, patient_url="", ai_ready=False, demo=False):
        self.rooms = {}
        self.attempts = defaultdict(deque)
        self.speech = Speech()
        self.patient_url = patient_url
        self.ai_ready = ai_ready
        self.demo = demo

    async def leave(self, room, role):
        if self.rooms.get(room.code) is not room:
            return
        room.ws.pop(role, None)
        room.tokens.pop(role, None)
        room.reserve.pop(role, None)
        room.reset()
        if role == "doctor":
            self.rooms.pop(room.code)
            await room.send("ended")
            for peer in list(room.ws.values()):
                await peer.close()
        else:
            await room.send("pair", ready=False)
            await room.status()

    async def sweep(self):
        while True:
            await asyncio.sleep(0.5)
            now = time.time()
            for room in list(self.rooms.values()):
                if now - room.created >= ROOM_TTL:
                    await self.leave(room, "doctor")
                    continue
                for role, deadline in list(room.reserve.items()):
                    if deadline < now:
                        await self.leave(room, role)
                for role, buf in list(room.buffers.items()):
                    if buf.data and now - buf.last > 0.8:
                        await self.speech.flush(room, role)

    async def handle(self, room, role, msg):
        kind = msg.get("type")
        if msg.get("epoch") != room.epoch or len(room.ws) != 2:
            return
        if kind in ("offer", "answer", "ice", "devices", "restart", "calibrate"):
            if kind in ("offer", "answer") and (role == "doctor") != (kind == "offer"):
                return
            data = msg.get("data")
            if kind == "ice":
                data["lan"] = (
                    "127.0.0.1"
                    if self.demo
                    else self.patient_url.split("/")[2].split(":")[0]
                    if role == "doctor"
                    else room.address[role]
                )
            await room.send(kind, to=OTHER[role], data=data)
        elif kind == "chat":
            key = msg["id"]
            if not isinstance(key, str) or not re.fullmatch("[a-zA-Z0-9-]{1,64}", key):
                raise ValueError
            if (role, key) in room.chat:
                return await room.send("message", to=role, row=room.chat[role, key])
            if len(room.chat) >= 1000:
                return await room.send(
                    "notice", to=role, text="Чат заполнен. Создайте новую комнату."
                )
            row = dict(id=key, at=int(time.time() * 1000), role=role)
            if "image" in msg:
                size, src = await asyncio.to_thread(picture, msg["image"], msg["sha"])
                if msg["epoch"] != room.epoch:
                    return
                if room.images >= 20 or room.size + size > 20 * 1024**2:
                    return await room.send("notice", to=role, text="Лимит изображений исчерпан.")
                room.images += 1
                room.size += size
                row.update(image=src)
            else:
                value = msg["text"].strip()
                if not value or len(value.encode()) > 4000:
                    raise ValueError
                row.update(text=value)
            room.chat[role, key] = row
            await room.send("message", row=row)
        elif kind == "start" and role == "doctor" and room.ai == "off":
            if not self.ai_ready:
                return await room.send(
                    "notice", to=role, text="Модели недоступны. Проверьте Ollama и Whisper."
                )
            room.reset_ai("ask")
            await room.status()
        elif kind == "allow" and role == "patient" and room.ai == "ask":
            room.reset_ai("on")
            await room.status()
        elif (kind == "stop" and role == "doctor") or (kind == "revoke" and role == "patient"):
            room.reset_ai()
            await room.status()
        elif kind == "flush":
            await self.speech.flush(room, role)

    async def channel(self, request):
        if request.headers.get("Origin") != request.scheme + "://" + request.host:
            raise web.HTTPForbidden()
        ws = web.WebSocketResponse(heartbeat=10, max_msg_size=7 * 1024**2, compress=False)
        await ws.prepare(request)
        room = role = None
        intentional = False
        try:
            hello = await ws.receive_json(timeout=8)
            action = hello.get("type")
            if action == "create" and request.remote == "127.0.0.1":
                if len(self.rooms) >= 1000:
                    raise ValueError("Лимит комнат")
                code = secrets.token_hex(3).upper()
                while code in self.rooms:
                    code = secrets.token_hex(3).upper()
                room = self.rooms[code] = Room(code)
                role = "doctor"
            else:
                code = str(hello.get("code", "")).strip().upper()
                room = self.rooms.get(code)
                if action == "resume":
                    role = hello.get("role")
                    if (
                        not room
                        or role not in room.reserve
                        or not secrets.compare_digest(
                            room.tokens[role], str(hello.get("token", ""))
                        )
                    ):
                        raise ValueError("Не удалось восстановить участие. Войдите заново.")
                elif action == "join":
                    attempts = self.attempts[request.remote]
                    now = time.time()
                    while attempts and attempts[0] < now - 60:
                        attempts.popleft()
                    if len(attempts) >= 5:
                        raise ValueError("Слишком много попыток. Подождите минуту.")
                    if not room or "doctor" not in room.ws or room.ws["doctor"].closed:
                        attempts.append(now)
                        raise ValueError("Комната не найдена. Проверьте код.")
                    if "patient" in room.tokens:
                        raise ValueError("Место пациента уже занято.")
                    role = "patient"
                else:
                    raise ValueError("Создание доступно только на компьютере врача.")
            room.address[role] = request.remote
            await room.connect(role, ws, action != "resume")
            window, count = time.monotonic(), 0
            async for event in ws:
                if room.ws.get(role) is not ws:
                    break
                if time.monotonic() - window > 1:
                    window, count = time.monotonic(), 0
                count += 1
                if count > 100:
                    break
                if event.type == WSMsgType.BINARY:
                    await self.speech.accept(room, role, event.data)
                elif event.type == WSMsgType.TEXT:
                    try:
                        msg = event.json()
                        if msg.get("type") == "leave":
                            intentional = True
                            break
                        if len(event.data) > 65536 and msg.get("type") != "chat":
                            raise ValueError
                        await self.handle(room, role, msg)
                    except (
                        ValueError,
                        KeyError,
                        TypeError,
                        AttributeError,
                        OSError,
                        Image.DecompressionBombError,
                    ):
                        await room.send(
                            "notice", to=role, text="Не удалось принять сообщение или файл."
                        )
        except (ValueError, AttributeError, TimeoutError, TypeError, ConnectionError) as exc:
            with suppress(ConnectionError):
                reason = (
                    str(exc)
                    if type(exc) is ValueError and str(exc)[:1].isupper()
                    else "Ошибка соединения"
                )
                await ws.send_json(dict(type="denied", text=reason))
        finally:
            if room and isinstance(role, str) and room.ws.get(role) is ws:
                if intentional:
                    await self.leave(room, role)
                else:
                    room.ws.pop(role)
                    room.reserve[role] = time.time() + 30
                    room.reset_ai()
                    await room.send("pair", ready=False, reconnect=True)
                    await room.status()
            await ws.close()
        return ws

    async def lifetime(self, app):
        tasks = [
            asyncio.create_task(self.sweep()),
            asyncio.create_task(self.speech.process(warmup=self.ai_ready)),
        ]
        yield
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    async def shutdown(self, app):
        for room in list(self.rooms.values()):
            for ws in list(room.ws.values()):
                await ws.close(code=1001)

    async def config(self, request):
        local = request.remote == "127.0.0.1"
        return web.json_response(
            dict(
                local=local,
                ai=self.ai_ready,
                demo=self.demo,
                address=self.patient_url if local else "",
            )
        )

    def application(self, hosts):
        @web.middleware
        async def security(request, handler):
            if request.host not in hosts:
                raise web.HTTPForbidden()
            res = await handler(request)
            if not res.prepared:
                res.headers.update(
                    {
                        "X-Content-Type-Options": "nosniff",
                        "Referrer-Policy": "no-referrer",
                        "Cache-Control": "no-store"
                        if request.path in ("/", "/config")
                        else "no-cache",
                        "Content-Security-Policy": "default-src 'self'; script-src 'self' 'wasm-unsafe-eval'; "
                        "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; worker-src 'self' blob:; "
                        "frame-ancestors 'none'; object-src 'none'; base-uri 'none'",
                    }
                )
            return res

        app = web.Application(middlewares=[security])
        app.cleanup_ctx.append(self.lifetime)
        app.on_shutdown.append(self.shutdown)
        app.router.add_get("/ws", self.channel)
        app.router.add_get("/config", self.config)
        paths = {
            "/": WEB / "index.html",
            "/style.css": WEB / "style.css",
            "/audio.js": WEB / "audio.js",
            "/face.task": ROOT / "models/face_landmarker.task",
        }
        for name in ("app.js", "tracker.js"):
            paths["/" + name] = ROOT / "runtime/web" / name
        for key in ("cyrillic", "latin"):
            paths["/" + key + ".woff2"] = (
                WEB
                / f"node_modules/@fontsource-variable/manrope/files/manrope-{key}-wght-normal.woff2"
            )
        if self.demo:
            for role in ROLES:
                paths["/" + role + ".wav"] = ROOT / f"runtime/{role}.wav"
            paths["/portrait.png"] = ROOT / "runtime/portrait.png"

        async def static(request):
            return web.FileResponse(paths[request.path])

        for path in paths:
            app.router.add_get(path, static)
        app.router.add_static("/wasm", WEB / "node_modules/@mediapipe/tasks-vision/wasm")
        return app
