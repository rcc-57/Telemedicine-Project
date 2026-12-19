"""Local-only demo and LAN entry point. Never install certificates on the host."""

import argparse
import asyncio
import base64
import datetime as dt
import hashlib
import ipaddress
import json
import os
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import time
from urllib.request import urlopen

from aiohttp import ClientError, ClientSession, web

from telemed.speech import OLLAMA_MODEL, ROOT, WHISPER_PATH
from telemed.web import Service

RUNTIME = ROOT / "runtime"


def local_ip():
    import psutil

    for name, entries in sorted(psutil.net_if_addrs().items(), key=lambda p: p[0] != "en0"):
        if name.startswith("en"):
            for e in entries:
                if e.family == socket.AF_INET and ipaddress.ip_address(e.address).is_private:
                    return e.address
    raise RuntimeError("Подключите Wi-Fi или укажите --ip 192.168.x.x")


def cert(ip):
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives import serialization as ser
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

    folder = RUNTIME / "tls" / ip
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    public = folder / "Svyaz.cer"
    pem, private = folder / "site.pem", folder / "site.key"
    now = dt.datetime.now(dt.timezone.utc)
    if not (
        public.exists()
        and pem.exists()
        and private.exists()
        and x509.load_pem_x509_certificate(pem.read_bytes()).not_valid_after_utc
        > now + dt.timedelta(hours=3)
    ):

        def name(title):
            return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, title)])

        root = name("Svyaz Local Demo " + ip)
        ca = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)

        def builder(title, key, is_ca):
            return (
                x509.CertificateBuilder()
                .subject_name(title)
                .issuer_name(root)
                .serial_number(x509.random_serial_number())
                .public_key(key.public_key())
                .not_valid_before(now - dt.timedelta(minutes=15))
                .not_valid_after(now + dt.timedelta(days=7))
                .add_extension(
                    x509.BasicConstraints(ca=is_ca, path_length=0 if is_ca else None), critical=True
                )
                .add_extension(
                    x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
                )
                .add_extension(
                    x509.AuthorityKeyIdentifier.from_issuer_public_key(ca.public_key()),
                    critical=False,
                )
                .add_extension(
                    x509.KeyUsage(True, False, not is_ca, False, False, is_ca, is_ca, False, False),
                    critical=True,
                )
            )

        root_cert = builder(root, ca, True).sign(ca, hashes.SHA256())
        leaf = (
            builder(name(ip), key, False)
            .add_extension(
                x509.SubjectAlternativeName([x509.IPAddress(ipaddress.ip_address(ip))]),
                critical=False,
            )
            .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
            .sign(ca, hashes.SHA256())
        )
        # The CA signing key is never persisted. Only the server keeps its own key.
        public.write_bytes(root_cert.public_bytes(ser.Encoding.DER))
        private.touch(mode=0o600)
        private.write_bytes(
            key.private_bytes(ser.Encoding.PEM, ser.PrivateFormat.PKCS8, ser.NoEncryption())
        )
        pem.write_bytes(leaf.public_bytes(ser.Encoding.PEM))
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    ctx.load_cert_chain(pem, private)
    return ctx


def windows_launcher(ip, port):
    """Create one portable launcher containing only a LAN URL and public SPKI hash."""
    from cryptography import x509
    from cryptography.hazmat.primitives import serialization

    ip = str(ipaddress.IPv4Address(ip))
    pem = RUNTIME / "tls" / ip / "site.pem"
    key = x509.load_pem_x509_certificate(pem.read_bytes()).public_key()
    spki = key.public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    pin = base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")
    template = (ROOT / "scripts/patient.cmd.in").read_text(encoding="utf-8")
    content = template.replace("@@URL@@", f"https://{ip}:{int(port)}/").replace("@@SPKI@@", pin)
    target = ROOT / "Patient-Windows.cmd"
    temp = RUNTIME / "Patient-Windows.tmp"
    temp.write_text(content, encoding="utf-8", newline="\r\n")
    temp.replace(target)
    print(f"Передайте пациенту один файл\n{target}")
    print("SHA-256 файла", hashlib.sha256(target.read_bytes()).hexdigest().upper())
    print("При смене Wi-Fi перезапустите сервер и передайте обновлённый файл.")
    print(f"Резервный сертификат {pem.with_name('Svyaz.cer')}")
    print(
        "SHA-256 сертификата",
        hashlib.sha256(pem.with_name("Svyaz.cer").read_bytes()).hexdigest().upper(),
    )


def ollama():
    if not shutil.which("ollama") or not (WHISPER_PATH / "model.bin").exists():
        return None, False
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            test.bind(("127.0.0.1", 11435))
        except OSError:
            print("Порт 11435 занят. Чужой процесс использовать не будем.")
            return None, False
    env = dict(
        os.environ,
        OLLAMA_HOST="127.0.0.1:11435",
        OLLAMA_MODELS=str(ROOT / "models/ollama"),
        OLLAMA_NO_CLOUD="1",
    )
    child = subprocess.Popen(
        ["ollama", "serve"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    for _ in range(60):
        if child.poll() is not None:
            break
        try:
            with urlopen("http://127.0.0.1:11435/api/tags", timeout=0.5) as r:
                return child, any(m["name"] == OLLAMA_MODEL for m in json.load(r)["models"])
        except OSError:
            time.sleep(0.2)
    return child, False


async def warm_ollama():
    # Load weights while the two windows open. No user audio or text is needed.
    try:
        async with ClientSession() as session:
            async with session.post(
                "http://127.0.0.1:11435/api/generate",
                json={"model": OLLAMA_MODEL, "keep_alive": "10m", "options": {"num_ctx": 4096}},
                timeout=30,
            ) as response:
                response.raise_for_status()
                await response.read()
    except (ClientError, TimeoutError):
        print("Ollama загрузит модель при первой реплике.")


async def open_windows(url, demo):
    from playwright.async_api import async_playwright

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(
            headless=False,
            handle_sigint=False,
            handle_sigterm=False,
            args=[
                "--disable-background-timer-throttling",
                "--disable-backgrounding-occluded-windows",
                "--disable-renderer-backgrounding",
                "--autoplay-policy=no-user-gesture-required",
            ],
        )
        try:
            doctor = await browser.new_page(no_viewport=True)
            await doctor.goto(url + "#doctor", wait_until="domcontentloaded")
            await doctor.wait_for_selector("#code:not(:empty)", timeout=10000)
            code = await doctor.locator("#code").inner_text()
            print("Код первой комнаты", code, flush=True)
            if demo:
                patient = await browser.new_page(no_viewport=True)
                await patient.goto(url + "#patient-" + code, wait_until="domcontentloaded")
                await doctor.bring_to_front()
                await patient.wait_for_selector("#code:not(:empty)", timeout=10000)
                print("Оба окна открыты. В каждом есть кнопка «Демо».", flush=True)
            while browser.is_connected() and any(c.pages for c in browser.contexts):
                await asyncio.sleep(1)
        finally:
            await browser.close()


async def main(args):
    local = f"127.0.0.1:{args.port}"
    address = ""
    hosts = [local, f"localhost:{args.port}"]
    if args.lan:
        ip = str(ipaddress.IPv4Address(args.ip or local_ip()))
        if not ipaddress.ip_address(ip).is_private or ipaddress.ip_address(ip).is_loopback:
            raise RuntimeError("Требуется частный IPv4-адрес Wi-Fi")
        ctx = cert(ip)
        hosts.append(f"{ip}:{args.https_port}")
        address = "https://" + hosts[-1] + "/"
    with socket.socket() as test:
        test.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            test.bind(("127.0.0.1", args.port))
        except OSError:
            raise RuntimeError(
                f"Порт {args.port} занят. Закройте прошлое демо или остановите сервер через Ctrl+C."
            )
    stop = asyncio.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        asyncio.get_running_loop().add_signal_handler(sig, stop.set)
    child, ready = ollama()
    service = Service(address, ready, not args.lan)
    runner = web.AppRunner(service.application(hosts), access_log=None, shutdown_timeout=2)
    windows = None
    warmup = asyncio.create_task(warm_ollama()) if ready else None
    try:
        await runner.setup()
        await web.TCPSite(runner, "127.0.0.1", args.port).start()
        if args.lan:
            await web.TCPSite(runner, ip, args.https_port, ssl_context=ctx).start()
            windows_launcher(ip, args.https_port)
        url = "http://" + local + "/"
        print(
            "СВЯЗЬ •",
            "Whisper и Ollama доступны" if ready else "ИИ недоступен. Чат и связь работают.",
        )
        print(
            "Врач:",
            url,
            "\nПациент:",
            address or url + "#patient",
            "\nОстановка: Ctrl+C",
            flush=True,
        )
        if not args.no_open:
            windows = asyncio.create_task(open_windows(url, not args.lan))

            def report(t):
                if t.cancelled():
                    return
                if t.exception():
                    print("Откройте ссылку вручную. Ошибка запуска окон:", t.exception())
                elif not args.lan:
                    stop.set()

            windows.add_done_callback(report)
        await stop.wait()
    finally:
        if warmup:
            warmup.cancel()
            await asyncio.gather(warmup, return_exceptions=True)
        if windows:
            windows.cancel()
            await asyncio.gather(windows, return_exceptions=True)
        if child and child.poll() is None:
            os.killpg(child.pid, signal.SIGTERM)
            try:
                child.wait(4)
            except subprocess.TimeoutExpired:
                os.killpg(child.pid, signal.SIGKILL)
                child.wait()
        await runner.cleanup()
        print("Сервис остановлен.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--lan", action="store_true")
    parser.add_argument("--no-open", action="store_true")
    parser.add_argument("--ip")
    parser.add_argument("--port", type=int, default=8090)
    parser.add_argument("--https-port", type=int, default=8443)
    try:
        asyncio.run(main(parser.parse_args()))
    except (OSError, RuntimeError) as error:
        sys.exit(f"Ошибка запуска: {error}")
