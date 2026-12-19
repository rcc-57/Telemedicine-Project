#!/bin/bash
set -eu
cd "$(dirname "$0")"
if [ ! -x web/node_modules/.bin/esbuild ] || [ ! -x .venv/bin/python ]; then
  echo 'Сначала выполните bash setup-web.sh'; exit 1
fi
mkdir -p runtime/web
web/node_modules/.bin/esbuild web/app.js web/tracker.js --bundle --format=iife --outdir=runtime/web
export TELEMED_OLLAMA_URL=http://127.0.0.1:11435
export HF_HOME="$PWD/.cache/huggingface"
export MPLCONFIGDIR="$PWD/.cache/matplotlib"
if [ "${1:-}" = --demo ]; then shift; else set -- --lan "$@"; fi
exec .venv/bin/python -u -m telemed.web_start "$@"
