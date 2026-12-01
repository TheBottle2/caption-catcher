# CaptionCatcher

Extracts transcripts from YouTube videos. It first tries YouTube captions; if captions are unavailable/disabled, it downloads the audio and performs local STT with **faster-whisper**.

## Features

- YouTube captions first
- Local Whisper fallback (tiny/base/small/medium)
- Automatic language detection or forced language with `--language`
- Does not create persistent files by default (prints to terminal only)
- Optional: `--save`, `-c/--copy`
- Optional MCP server for OpenCode

## Requirements

- Python 3.10+
- `ffmpeg` (for the STT path)
- Node.js (only for the MCP server)

## Installation (Linux/macOS)

```bash
python3 -m venv venv
venv/bin/python -m pip install -r requirements.txt
```

## Installation (Windows)

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
```

Install `ffmpeg`:

- Linux: `sudo apt install ffmpeg`
- Windows: `winget install Gyan.FFmpeg` or add ffmpeg to PATH.

## Usage

Linux/macOS:

```bash
./run.sh "https://www.youtube.com/watch?v=VIDEO_ID"
./run.sh VIDEO_ID --model tiny --language tr
```

Windows:

```bat
run.bat "https://www.youtube.com/watch?v=VIDEO_ID"
run.bat VIDEO_ID --model tiny --language tr
```

Directly with Python:

```bash
venv/bin/python main.py "https://www.youtube.com/watch?v=VIDEO_ID"
```

Options:

- `--model tiny|base|small|medium` (default: small)
- `--language tr|en|...`
- `--force-stt` (use STT even if captions exist)
- `--cookies-from-browser chrome|firefox`
- `--save` (saves `<video_id>.txt`)
- `-c, --copy` (copies to clipboard)
- `--wipe-models` (deletes Whisper model cache)

## MCP (OpenCode)

```bash
cd mcp
node index.js
```

Example OpenCode config:

```json
{
  "mcp": {
    "caption-catcher": {
      "type": "local",
      "command": ["node", "/path/to/CaptionCatcher/mcp/index.js"],
      "enabled": true
    }
  }
}
```

## Notes

- YouTube may sometimes block caption requests; in that case the tool falls back to STT.
- On this machine, TLS handshake over IPv6 was problematic, so Python DNS resolution is patched to prefer IPv4.
- The model is downloaded on the first STT run (`~/.cache/huggingface/hub`).

## License

MIT