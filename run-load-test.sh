#!/bin/bash
set -eu
cd "$(dirname "$0")"
py=.venv/bin/python
export MPLCONFIGDIR="$PWD/.cache/matplotlib"
export LOAD_OUT="${LOAD_OUT:-reports/retest-$(date +%Y%m%d-%H%M%S)}"
bash run-demo.sh --no-open > runtime/load-server.log 2>&1 &
server=$!
cleanup() {
  if kill -0 "$server" 2>/dev/null; then
    kill -TERM "$server"
    wait "$server" || true
  fi
}
trap cleanup EXIT
for i in {1..30}; do
  if ! kill -0 "$server" 2>/dev/null; then cat runtime/load-server.log; exit 1; fi
  if grep -q 'Остановка:' runtime/load-server.log; then break; fi
  sleep 1
done
grep -q 'Остановка:' runtime/load-server.log || exit 1
"$py" scripts/load_web.py full 1 2 3 4
"$py" scripts/load_web.py chat 1 16 64 256 512 1000
"$py" scripts/load_web.py call 1 2 4
"$py" scripts/load_web.py face 1 2 4
if grep -q 'Whisper Large v3 Turbo готов' runtime/load-server.log; then
  echo 'Whisper Large v3 Turbo (MLX)' > "$LOAD_OUT/engine.txt"
  if grep -q 'using small' runtime/load-server.log; then
    echo 'Whisper Large v3 Turbo и резервный Whisper small' > "$LOAD_OUT/engine.txt"
  fi
fi
"$py" scripts/plot_load.py
echo "Готово: $LOAD_OUT"
