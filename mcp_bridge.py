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

import main as app  # noqa: E402  (IPv4 yaması burada devreye girer)


def _capture_stdout(func, *a, **kw):
    """main.py içindeki print'leri yakalar; JSON çıktısını bozmasın diye."""
    old = sys.stdout
    buf = io.StringIO()
    sys.stdout = buf
    try:
        result = func(*a, **kw)
    finally:
        sys.stdout = old
    return result, buf.getvalue()


def main() -> int:
    p = argparse.ArgumentParser()
    p.add_argument("--url", default=None)
    p.add_argument("--model", default=app.DEFAULT_MODEL)
    p.add_argument("--language", default=None)
    p.add_argument("--force-stt", action="store_true")
    p.add_argument("--cookies-from-browser", default=None)
    p.add_argument("--wipe-models", action="store_true")
    args = p.parse_args()

    if args.wipe_models and not args.url:
        removed, freed = app.wipe_model_cache()
        print(json.dumps({"removed": removed, "freed_bytes": freed}, ensure_ascii=False))
        return 0

    if not args.url:
        print(json.dumps({"error": "url gerekli"}, ensure_ascii=False))
        return 2

    video_id = app.extract_video_id(args.url)
    if not video_id:
        print(json.dumps({"error": "Geçersiz YouTube URL veya video ID"}, ensure_ascii=False))
        return 2

    video_url = args.url if args.url.startswith("http") else f"https://www.youtube.com/watch?v={video_id}"

    try:
        (transcript, source), logs = _capture_stdout(
            app.get_transcript_hybrid,
            video_url,
            video_id,
            model_size=args.model,
            language=args.language,
            force_stt=args.force_stt,
            cookies_from_browser=args.cookies_from_browser,
        )
    except Exception as e:  # noqa: BLE001
        print(json.dumps({"error": str(e), "logs": ""}, ensure_ascii=False))
        return 1

    print(json.dumps(
        {
            "video_id": video_id,
            "url": video_url,
            "source": source,
            "transcript": transcript,
            "logs": logs.strip(),
        },
        ensure_ascii=False,
    ))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
