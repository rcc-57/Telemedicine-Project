#!/bin/bash
set -eu
cd "$(dirname "$0")"
mkdir -p runtime
if [ ! -x .venv/bin/python ]; then python3.11 -m venv .venv; fi
py=.venv/bin/python
"$py" -m pip install --cache-dir .cache/pip -r requirements-web.txt
"$py" -m playwright install chromium
npm --prefix web ci --no-fund --no-audit
if [ ! -s runtime/portrait.png ]; then
  curl -fsSL https://raw.githubusercontent.com/scikit-image/scikit-image/v0.24.0/skimage/data/astronaut.png -o runtime/portrait.png
fi
echo '88431cd9653ccd539741b555fb0a46b61558b301d4110412b5bc28b5e3ea6cb5  runtime/portrait.png' | shasum -a 256 -c -
say -v Milena -r 165 -o runtime/doctor.aiff "Добрый день! Скажите, пожалуйста, что вас беспокоит?"
say -v Milena -r 165 -o runtime/patient.aiff "Меня зовут Иван Петров. Уже три дня болит голова."
for voice in doctor patient; do
  afconvert -f WAVE -d LEI16@16000 "runtime/$voice.aiff" "runtime/$voice.wav"
done
if [ ! -s models/whisper/small/model.bin ]; then "$py" scripts/setup_models.py; fi
if [ "$(uname -m)" = arm64 ]; then
  "$py" scripts/setup_turbo.py || echo 'Не удалось установить Whisper Turbo. Используем локальный Whisper small.'
fi
if ! command -v ollama >/dev/null; then echo "Установите Ollama для обработки речи"; exit 1; fi
if [ ! -s models/ollama/manifests/registry.ollama.ai/library/qwen3/4b ]; then "$py" launcher.py --download-model; fi
echo 'Готово. Для проверки запустите bash run-demo.sh'
