"""JSON köprüsü: MCP (Node) sunucusunun main.py fonksiyonlarını çağırması için.
stdout'a yalnızca tek satır JSON yazar; ilerleme logları yakalanır.
"""
from __future__ import annotations

import argparse
import io
import json
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

import main as app  # noqa: E402  (IPv4/TLS yamaları burada devreye girer)


def _capture_stdout(func, *a, **kw):
    """main.py içindeki print'leri yakalar; hata olsa bile logları döndürür.
    (sonuç, loglar, hata) üçlüsü döner.
    """
    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        result = func(*a, **kw)
        return result, buf.getvalue(), None
    except Exception as e:  # noqa: BLE001
        return None, buf.getvalue(), e
    finally:
        sys.stdout = old


def _emit(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False))


def main() -> int:
    # Node spawn ortamında stdout kodlaması ne olursa olsun UTF-8 bas
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass

    p = argparse.ArgumentParser()
    p.add_argument("--url", default=None)
    p.add_argument("--model", default=app.DEFAULT_MODEL,
                   choices=["tiny", "base", "small", "medium"])
    p.add_argument("--language", default=None)
    p.add_argument("--force-stt", action="store_true")
    p.add_argument("--cookies-from-browser", default=None)
    p.add_argument("--wipe-models", action="store_true")
    args = p.parse_args()

    if args.wipe_models and not args.url:
        (removed, freed), logs, err = _capture_stdout(app.wipe_model_cache)
        if err is not None:
            _emit({"error": str(err), "logs": logs.strip()})
            return 1
        _emit({"removed": removed, "freed_bytes": freed, "logs": logs.strip()})
        return 0

    if not args.url:
        _emit({"error": "url gerekli"})
        return 2

    video_id = app.extract_video_id(args.url)
    if not video_id:
        _emit({"error": "Geçersiz YouTube URL veya video ID"})
        return 2

    video_url = args.url if args.url.startswith("http") else f"https://www.youtube.com/watch?v={video_id}"

    result, logs, err = _capture_stdout(
        app.get_transcript_hybrid,
        video_url,
        video_id,
        model_size=args.model,
        language=args.language,
        force_stt=args.force_stt,
        cookies_from_browser=args.cookies_from_browser,
    )
    if err is not None:
        _emit({"error": str(err), "video_id": video_id, "url": video_url, "logs": logs.strip()})
        return 1

    transcript, source = result
    _emit({
        "video_id": video_id,
        "url": video_url,
        "source": source,
        "transcript": transcript,
        "logs": logs.strip(),
    })
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
