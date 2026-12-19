"""Feed two different synthetic microphones through Chromium and check both transcripts."""

import asyncio
import subprocess
import tempfile
import wave
from pathlib import Path

import numpy as np
from faster_whisper.audio import decode_audio
from playwright.async_api import async_playwright

URL = "http://127.0.0.1:8090/"
CASES = {"doctor": "Как дела", "patient": "Здравствуйте"}


def microphone(folder, role, phrase):
    source = folder / f"{role}.aiff"
    target = source.with_suffix(".wav")
    subprocess.run(["say", "-v", "Milena", "-r", "165", "-o", str(source), phrase], check=True)
    data = decode_audio(str(source))
    # Lead-in for getUserMedia startup. Prevent replay during the assertion.
    pcm = np.pad(data / np.max(abs(data)) * 6500, (20000, 16000 * 45))
    with wave.open(str(target), "wb") as file:
        file.setparams((1, 2, 16000, 0, "NONE", "NONE"))
        file.writeframes(pcm.astype("<i2").tobytes())
    return target


async def main():
    with tempfile.TemporaryDirectory() as temp:
        sources = [microphone(Path(temp), role, text) for role, text in CASES.items()]
        async with async_playwright() as pw:
            pages = []
            for source in sources:
                browser = await pw.chromium.launch(
                    args=[
                        "--use-fake-device-for-media-stream",
                        "--use-fake-ui-for-media-stream",
                        f"--use-file-for-fake-audio-capture={source}",
                        "--autoplay-policy=no-user-gesture-required",
                    ]
                )
                page = await browser.new_page(viewport={"width": 1366, "height": 768})
                page.set_default_timeout(12000)
                pages.append(page)
            doctor, patient = pages
            await doctor.goto(URL + "#doctor")
            await doctor.wait_for_selector("#code:not(:empty)")
            await patient.goto(URL + "#patient-" + await doctor.inner_text("#code"))
            await doctor.wait_for_selector("#connection.online")
            await doctor.click("#textTab")
            await doctor.click("#start")
            await patient.click("#allow")
            await patient.click("#textTab")
            await asyncio.gather(*(page.click("#mic") for page in pages))
            for page in pages:
                await page.wait_for_selector("#rows .bubble:nth-child(2)", timeout=35000)
                print(await page.inner_text("#rows"))
                for role, text in CASES.items():
                    line = await page.inner_text("#rows ." + role)
                    assert text.casefold() in line.casefold(), line
            await doctor.click("#hangup")
            print("PASS")


if __name__ == "__main__":
    asyncio.run(main())
