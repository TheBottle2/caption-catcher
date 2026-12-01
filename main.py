"""YouTube transcript + local STT fallback (tamamen offline/ücretsiz).

1. Önce YouTube captions dener (hızlı, bedava).
2. Altyazı yoksa/kapalıysa yt-dlp ile sesi /tmp'ye indirip
   faster-whisper (local) ile transcribe eder. Dil otomatik algılanır.
3. Varsayılan olarak KALICI DOSYA OLUŞTURMAZ: ses temp dosyası silinir,
   transcript sadece terminale basılır. --save verilirse proje dizinine
   <video_id>.txt olarak kaydedilir.
"""
from __future__ import annotations

import argparse
import gc
import re
import shutil
import socket as _socket
import ssl as _ssl
import subprocess
import sys
import tempfile
import time
from pathlib import Path

# ---------------------------------------------------------------------------
# Ağ/TLS yamaları (import'lardan önce uygulanmalı)
# ---------------------------------------------------------------------------
# 1) Python 3.12+ sunucunun close_notify göndermeden bağlantıyı kapatması
# durumunda SSLEOFError fırlatır. YouTube (ve birçok sunucu) tam bu şekilde
# davrandığı için requests/urllib3 üzerinden yapılan çağrılarda
# "UNEXPECTED_EOF_WHILE_READING" hatası alınır. OP_IGNORE_UNEXPECTED_EOF ile
# bu durum görmezden gelinir.
try:
    _ssl._create_default_https_context = _ssl._create_default_https_context  # noqa: keep ref
except Exception:
    pass

_ORIGINAL_CREATE_DEFAULT_HTTPS = _ssl.create_default_context


def _patched_create_default_context(*args, **kwargs):
    ctx = _ORIGINAL_CREATE_DEFAULT_HTTPS(*args, **kwargs)
    try:
        ctx.options |= _ssl.OP_IGNORE_UNEXPECTED_EOF
    except Exception:
        pass
    return ctx


_ssl.create_default_context = _patched_create_default_context

try:
    import urllib3.util.ssl_ as _urllib3_ssl

    _ORIGINAL_URllib3_CREATE = _urllib3_ssl.create_urllib3_context

    def _patched_urllib3_create(*args, **kwargs):
        ctx = _ORIGINAL_URllib3_CREATE(*args, **kwargs)
        try:
            ctx.options |= _ssl.OP_IGNORE_UNEXPECTED_EOF
        except Exception:
            pass
        return ctx

    _urllib3_ssl.create_urllib3_context = _patched_urllib3_create
except Exception:
    pass

# 2) Bu makinede IPv6 yoluyla YouTube TLS handshake'i EOF ile kapanıyor.
# Python'un DNS çözümlemesini IPv4 tercih edecek şekilde yamalıyoruz.
_ORIGINAL_GETADDRINFO = _socket.getaddrinfo


def _getaddrinfo_ipv4_preferred(host, port, family=0, type=0, proto=0, flags=0):
    try:
        results = _ORIGINAL_GETADDRINFO(host, port, family, type, proto, flags)
    except Exception:
        return _ORIGINAL_GETADDRINFO(host, port, family, type, proto, flags)
    if family not in (0, _socket.AF_UNSPEC):
        return results
    ipv4 = [r for r in results if r[0] == _socket.AF_INET]
    return ipv4 if ipv4 else results


_socket.getaddrinfo = _getaddrinfo_ipv4_preferred

from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    RequestBlocked,
    AgeRestricted,
    VideoUnplayable,
)

BASE_DIR = Path(__file__).resolve().parent  # kayıt gerekirse buraya yazılır

# i5-10210U + 15GB RAM için dengeli varsayılan. tiny/base daha hızlı,
# medium daha doğru ama çok yavaş. --model ile değiştirilebilir.
DEFAULT_MODEL = "small"


def extract_video_id(url_or_id: str) -> str | None:
    """Farklı YouTube URL formatlarından veya doğrudan ID'den ID çıkarır."""
    if not url_or_id or not url_or_id.strip():
        return None

    url_or_id = url_or_id.strip()

    if re.fullmatch(r"[a-zA-Z0-9_-]{11}", url_or_id):
        return url_or_id

    m = re.search(r"youtu\.be/([a-zA-Z0-9_-]{11})", url_or_id)
    if m:
        return m.group(1)

    m = re.search(r"(?:v=|embed/|v/)([a-zA-Z0-9_-]{11})", url_or_id)
    if m:
        return m.group(1)

    m = re.search(r"shorts/([a-zA-Z0-9_-]{11})", url_or_id)
    if m:
        return m.group(1)

    return None


def _fetch_captions_once(video_id: str, languages: tuple) -> tuple[str | None, bool, BaseException | None]:
    """Tek bir altyazı denemesi. (metin, kalıcı_başarısız, hata) döner."""
    api = YouTubeTranscriptApi()

    # İstenen dillerde dene
    try:
        fetched = api.fetch(video_id, languages=languages)
        text = " ".join(s.text for s in fetched).strip()
        if text:
            return text, False, None
    except NoTranscriptFound:
        pass
    except TranscriptsDisabled:
        pass
    except (VideoUnavailable, RequestBlocked, AgeRestricted, VideoUnplayable) as e:
        print(f"Video hatası ({type(e).__name__}): {e}")
        if isinstance(e, AgeRestricted):
            print("Not: altyazı API'si bu sürümde cookie desteklemiyor; "
                  "--force-stt --cookies-from-browser chrome ile STT dene.")
        return None, True, e
    except Exception as e:  # ağ/SSL/geçici hatalar -> yeniden denenebilir
        return None, False, e

    # İstenen dillerde yoksa herhangi bir dilde dene
    try:
        transcript_list = api.list(video_id)
        for transcript in transcript_list:
            try:
                fetched = transcript.fetch()
                text = " ".join(s.text for s in fetched).strip()
                if text:
                    print(f"Bulunan altyazı dili kullanılıyor: {transcript.language_code}")
                    return text, False, None
            except Exception:
                continue
    except Exception as e:
        return None, False, e

    return None, True, None  # altyazı gerçekten yok


def get_captions(video_id: str, languages: tuple = ("tr", "en"), retries: int = 3) -> str | None:
    """YouTube altyazısını dener. Geçici ağ/SSL hatalarında yeniden dener.

    Yoksa None döner (raise etmez).
    """
    for attempt in range(1, retries + 1):
        text, fatal, err = _fetch_captions_once(video_id, languages)
        if text:
            return text
        if fatal:
            return None
        if err is not None:
            print(f"Altyazı çekme hatası (deneme {attempt}/{retries}): {err}")
            if attempt < retries:
                time.sleep(1.5 * attempt)
                continue
            return None
        # altyazı yok
        return None
    return None


def format_duration(sec: int | None) -> str:
    """Saniyeyi 1:23:45 formatına çevirir."""
    if not sec:
        return "süre bilinmiyor"
    h, r = divmod(int(sec), 3600)
    m, s = divmod(r, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def get_video_meta(video_url: str, cookies_from_browser: str | None) -> dict:
    """İndirmeden önce hafif metadata çeker (başlık, süre)."""
    import yt_dlp

    opts: dict = {
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "force_ipv4": True,
    }
    if cookies_from_browser:
        opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(video_url, download=False) or {}


def download_audio(video_url: str, tmpdir: str, cookies_from_browser: str | None) -> str:
    """yt-dlp ile sesi 16kHz mono WAV olarak /tmp'ye indirir, dosya yolunu döner."""
    import yt_dlp

    outtmpl = str(Path(tmpdir) / "%(id)s.%(ext)s")
    ydl_opts: dict = {
        "format": "bestaudio/best",
        "outtmpl": outtmpl,
        "quiet": True,
        "no_warnings": True,
        "noplaylist": True,
        "socket_timeout": 30,
        "retries": 3,
        "fragment_retries": 3,
        "force_ipv4": True,
        "postprocessors": [
            {
                "key": "FFmpegExtractAudio",
                "preferredcodec": "wav",
                "preferredquality": "0",
            }
        ],
        "postprocessor_args": ["-ar", "16000", "-ac", "1"],
    }
    if cookies_from_browser:
        ydl_opts["cookiesfrombrowser"] = (cookies_from_browser,)
    with yt_dlp.YoutubeDL(ydl_opts) as ydl:
        info = ydl.extract_info(video_url, download=True)
        video_id = info.get("id", "audio")
        return str(Path(tmpdir) / f"{video_id}.wav")


def wipe_model_cache() -> tuple[int, int]:
    """İndirilmiş Whisper modellerini disk cache'inden siler. (adet, byte) döner."""
    import os

    roots = []
    env_cache = os.environ.get("HF_HUB_CACHE") or os.environ.get("HUGGINGFACE_HUB_CACHE")
    if env_cache:
        roots.append(Path(env_cache))
    roots.append(Path.home() / ".cache" / "huggingface" / "hub")
    removed, freed = 0, 0
    for root in roots:
        if not root.is_dir():
            continue
        for d in root.glob("models--*whisper*"):
            try:
                size = sum(f.stat().st_size for f in d.rglob("*") if f.is_file())
                shutil.rmtree(d)
                removed += 1
                freed += size
            except OSError as e:
                print(f"Silinemedi {d}: {e}")
    return removed, freed


def transcribe_local(audio_path: str, model_size: str = DEFAULT_MODEL,
                     language: str | None = None) -> tuple[str, str]:
    """faster-whisper ile local transcribe. Dil None ise otomatik algılanır."""
    from faster_whisper import WhisperModel

    # CPU + int8: i5 gibi işlemcilerde en verimli ayar
    model = None
    try:
        model = WhisperModel(model_size, device="cpu", compute_type="int8")
        segments, info = model.transcribe(
            audio_path,
            language=language,  # None = otomatik algıla (herhangi bir dil)
            beam_size=5,
            vad_filter=True,
        )
        text = " ".join(seg.text.strip() for seg in segments).strip()
        detected = getattr(info, "language", language or "auto")
        return text, detected
    finally:
        # Modeli RAM'den düşür (disk cache'i korunur, tekrar indirilmez)
        del model
        gc.collect()


def copy_to_clipboard(text: str) -> str:
    """Metni panoya kopyalar. Kullanılan aracın adını döner, hata olursa raise eder."""
    # Wayland (wl-copy) tercih edilir, X11 için xclip yedek
    for cmd in (["wl-copy"], ["xclip", "-selection", "clipboard"],
                ["clip"], ["powershell", "-NoProfile", "-Command",
                          "Set-Clipboard -Value ([Console]::In.ReadToEnd())"]):
        if shutil.which(cmd[0]) is None:
            continue
        try:
            # NOT: pano aracı arka planda çalışmayı sürdürür ve süreç çıktısını
            # devralır. Bu yüzden PIPE kullanmak stderr'ı bekletir; DEVNULL şart.
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
        except OSError as e:
            print(f"{cmd[0]} başlatılamadı: {e}")
            continue

        try:
            # Büyük transkriptlerde argv sınırına takılmamak için stdin'den geçirilir
            proc.stdin.write(text.encode("utf-8"))
            proc.stdin.close()
        except OSError as e:
            proc.kill()
            print(f"{cmd[0]} çalışmadı: {e}")
            continue

        try:
            rc = proc.wait(timeout=3)
        except subprocess.TimeoutExpired:
            # Hâlâ ayakta = pano sunucusu olarak görevini yapıyor, başarılı
            return f"{cmd[0]} (arka planda)"

        if rc == 0:
            return cmd[0]
        print(f"{cmd[0]} başarısız (çıkış kodu {rc})")

    raise RuntimeError("Panoya kopyalanamadı (wl-copy/xclip bulunamadı veya çalışmadı).")


def get_transcript_hybrid(video_url: str, video_id: str,
                          model_size: str = DEFAULT_MODEL,
                          language: str | None = None,
                          force_stt: bool = False,
                          cookies_from_browser: str | None = None) -> tuple[str, str]:
    """Captions -> yoksa local STT. (metin, kaynak) döner."""
    if not force_stt:
        print("1/2 Altyazı deneniyor...")
        captions = get_captions(video_id)
        if captions:
            return captions, "youtube-captions"

        print("Altyazı bulunamadı/kapalı. 2/2 Local STT'ye geçiliyor...")

    if shutil.which("ffmpeg") is None:
        raise RuntimeError("ffmpeg bulunamadı. STT için gerekli: sudo apt install ffmpeg")

    print("Video bilgisi alınıyor...")
    try:
        meta = get_video_meta(video_url, cookies_from_browser)
        title = meta.get("title")
        dur = meta.get("duration")
        if title:
            print(f"Başlık: {title} ({format_duration(dur)})")
        if dur and dur > 20 * 60 and model_size != "tiny":
            print(f"Uyarı: video {format_duration(dur)} uzun; bu CPU'da "
                  f"'{model_size}' çok yavaş kalabilir. Hız için --model tiny önerilir.")
    except Exception as e:
        print(f"Video bilgisi alınamadı (devam ediliyor): {e}")

    with tempfile.TemporaryDirectory(prefix="vt_") as tmpdir:
        print("Ses indiriliyor (yt-dlp, temp dosyaya)...")
        audio_path = download_audio(video_url, tmpdir, cookies_from_browser)
        print(f"Ses indirildi, transcribe ediliyor (model={model_size}, "
              f"dil={'oto' if language is None else language})...")
        print("Not: ilk çalışmada model indirilir (~500MB-1GB, ~/.cache'e, bir kerelik).")
        text, detected = transcribe_local(audio_path, model_size, language)
        # tmpdir buradan çıkınca otomatik silinir -> kalıcı dosya kalmaz
    if not text:
        raise RuntimeError("STT sonuç üretemedi.")
    return text, f"local-whisper-{model_size} (dil: {detected})"


def main() -> int:
    p = argparse.ArgumentParser(description="YouTube transcript (altyazı yoksa local Whisper STT).")
    p.add_argument("url", nargs="?", help="YouTube URL veya video ID")
    p.add_argument("--model", default=DEFAULT_MODEL,
                   choices=["tiny", "base", "small", "medium"],
                   help=f"Whisper modeli (varsayılan: {DEFAULT_MODEL}). tiny en hızlı, medium en doğru/yavaş.")
    p.add_argument("--language", default=None,
                   help="Zorla dil kodu (örn. tr, en, de). Varsayılan: otomatik algıla.")
    p.add_argument("--force-stt", action="store_true",
                   help="Altyazı olsa bile STT kullan.")
    p.add_argument("--cookies-from-browser", default=None, metavar="TARAYICI",
                   help="STT yolunda giriş gerektiren videolar için yt-dlp'ye "
                        "tarayıcı çerezlerini kullandırır (örn. chrome, firefox). "
                        "Not: altyazı API'si bu sürümde cookie desteklemez.")
    p.add_argument("--wipe-models", action="store_true",
                   help="İndirilmiş Whisper modellerini disk cache'inden sil "
                        "(~1GB geri kazandırır; sonraki STT tekrar indirir).")
    p.add_argument("--save", action="store_true",
                   help=f"Transkripti {BASE_DIR}/<video_id>.txt olarak kaydet. "
                        "Varsayılan: kaydetme, sadece terminale bas.")
    p.add_argument("-c", "--copy", action="store_true",
                   help="Transkripti panoya kopyalar (wl-copy, yoksa xclip). "
                        "Dosya oluşturmaz.")
    args = p.parse_args()

    if args.wipe_models and not args.url:
        removed, freed = wipe_model_cache()
        print(f"{removed} model dizini silindi (~{freed / 1e9:.2f} GB geri kazanıldı).")
        return 0

    url = args.url or input("Url Girin: ")
    video_id = extract_video_id(url)
    if not video_id:
        print("Geçersiz YouTube URL veya video ID.")
        return 1

    # ID verildiyse tam URL kur (yt-dlp için)
    video_url = url if url.startswith("http") else f"https://www.youtube.com/watch?v={video_id}"
    print(f"Video ID: {video_id}")

    try:
        transcript, source = get_transcript_hybrid(
            video_url, video_id,
            model_size=args.model,
            language=args.language,
            force_stt=args.force_stt,
            cookies_from_browser=args.cookies_from_browser,
        )
    except Exception as e:
        print(f"Transkript alınamadı: {e}")
        return 1

    print(f"\n--- TRANSKRİPT (kaynak: {source}) ---")
    print(transcript)

    if args.save:
        out = BASE_DIR / f"{video_id}.txt"
        out.write_text(f"Kaynak: {source}\nURL: {video_url}\n\n{transcript}\n", encoding="utf-8")
        print(f"\nKaydedildi: {out}")

    if args.copy:
        try:
            tool = copy_to_clipboard(transcript)
            print(f"\nPanoya kopyalandı ({tool}, {len(transcript)} karakter).")
        except Exception as e:
            print(f"\nPanoya kopyalanamadı: {e}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
