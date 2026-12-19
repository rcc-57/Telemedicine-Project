import base64
import contextlib
import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from cryptography import x509
from cryptography.hazmat.primitives import serialization

from telemed import web_start


class WindowsLaunchTests(unittest.TestCase):
    def test_move_to_another_network_refreshes_key_and_url(self):
        template = (web_start.ROOT / "scripts/patient.cmd.in").read_bytes()
        with tempfile.TemporaryDirectory() as folder, contextlib.redirect_stdout(io.StringIO()):
            root = Path(folder)
            (root / "scripts").mkdir()
            (root / "scripts/patient.cmd.in").write_bytes(template)
            with (
                patch.object(web_start, "ROOT", root),
                patch.object(web_start, "RUNTIME", root / "runtime"),
            ):
                prior = None
                for ip in ("192.168.12.45", "10.0.0.9"):
                    web_start.cert(ip)
                    web_start.windows_launcher(ip, 8443)
                    raw = (root / "Patient-Windows.cmd").read_bytes()
                    self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
                    text = raw.decode("utf-8")
                    cert = x509.load_pem_x509_certificate(
                        (root / "runtime/tls" / ip / "site.pem").read_bytes()
                    )
                    der = cert.public_key().public_bytes(
                        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
                    )
                    key = base64.b64encode(hashlib.sha256(der).digest()).decode()
                    self.assertIn(f'set "url=https://{ip}:8443/#patient"', text)
                    self.assertIn(f'set "key={key}"', text)
                    self.assertIn('--ignore-certificate-errors-spki-list="%key%"', text)
                    self.assertIn('--user-data-dir="%profile%"', text)
                    for item in ("PRIVATE KEY", "@@", "--ignore-certificate-errors ", "certutil"):
                        self.assertNotIn(item, text)
                    if prior:
                        self.assertNotIn(prior, text)
                    prior = key
