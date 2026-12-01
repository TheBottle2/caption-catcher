#!/usr/bin/env bash
# CaptionCatcher — tek satırlık çalıştırıcı.
# venv'i activate etmeye gerek yok; doğrudan venv'in Python'ını kullanır.
#
# Kullanım:
#   ./run.sh <youtube-url|video_id>   [ek seçenekler]
#   ./run.sh --help
#
# Örnekler:
#   ./run.sh dQw4w9WgXcQ
#   ./run.sh "https://youtu.be/dQw4w9WgXcQ" --model tiny
#   ./run.sh dQw4w9WgXcQ --language tr --save
set -euo pipefail

DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PY="$DIR/venv/bin/python"

if [[ ! -x "$PY" ]]; then
  echo "HATA: venv bulunamadi: $PY" >&2
  echo "Kurulum:  cd '$DIR' && /usr/bin/python3 -m venv venv && venv/bin/python -m pip install -r requirements.txt" >&2
  exit 1
fi

# ffmpeg yalnızca Whisper STT yolunda gerekir; altyazı varsa gerekmez.
if [[ "${1:-}" != "--help" && "${1:-}" != "-h" ]] && ! command -v ffmpeg >/dev/null 2>&1; then
  echo "UYARI: ffmpeg yok. Altyazı bulunamazsa STT yolu calismaz." >&2
  echo "       Kurulum: sudo apt install ffmpeg" >&2
  echo >&2
fi

exec "$PY" "$DIR/main.py" "$@"