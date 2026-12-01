import { McpServer } from "@modelcontextprotocol/sdk/server/mcp.js";
import { StdioServerTransport } from "@modelcontextprotocol/sdk/server/stdio.js";
import { z } from "zod";
import { spawnSync } from "node:child_process";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __filename = fileURLToPath(import.meta.url);
const __dirname = path.dirname(__filename);
const PROJECT = path.resolve(__dirname, "..");
const PY = path.join(PROJECT, "venv", "bin", "python");
const BRIDGE = path.join(PROJECT, "mcp_bridge.py");

function runBridge(args) {
  const res = spawnSync(PY, [BRIDGE, ...args], {
    encoding: "utf-8",
    maxBuffer: 100 * 1024 * 1024,
  });
  if (res.error) throw res.error;
  const stdout = (res.stdout || "").trim();
  const stderr = (res.stderr || "").trim();
  if (res.status !== 0) {
    let msg = stderr || stdout || `bridge exited with ${res.status}`;
    try {
      const j = JSON.parse(stdout);
      if (j && j.error) msg = j.error;
    } catch {}
    throw new Error(msg);
  }
  // stdout should be a single JSON line; tolerate trailing noise by taking last non-empty line.
  const lines = stdout.split(/\r?\n/).map((s) => s.trim()).filter(Boolean);
  for (let i = lines.length - 1; i >= 0; i--) {
    try {
      return JSON.parse(lines[i]);
    } catch {}
  }
  throw new Error(`Bridge çıktısı JSON değil: ${stdout.slice(0, 500)}`);
}

const server = new McpServer({ name: "caption-catcher", version: "1.0.0" });

server.registerTool(
  "get_youtube_transcript",
  {
    title: "Get YouTube transcript (captions or local Whisper STT)",
    description:
      "Bir YouTube videosunun transkriptini döndürür. Önce YouTube altyazısını dener; yoksa yt-dlp ile sesi indirip faster-whisper (local) ile transcribe eder.",
    inputSchema: {
      url: z.string().describe("YouTube URL veya 11 karakterlik video ID"),
      model: z
        .enum(["tiny", "base", "small", "medium"])
        .optional()
        .describe("Whisper modeli (varsayılan: small). Sadece STT yolunda kullanılır."),
      language: z
        .string()
        .optional()
        .describe("Zorla dil kodu (örn. tr, en, de). Varsayılan: otomatik algıla."),
      force_stt: z
        .boolean()
        .optional()
        .describe("Altyazı olsa bile local STT kullan."),
      cookies_from_browser: z
        .string()
        .optional()
        .describe("Giriş gerektiren videolar için tarayıcı adı (örn. chrome, firefox)."),
    },
  },
  async (args) => {
    try {
      const cli = ["--url", args.url];
      if (args.model) cli.push("--model", args.model);
      if (args.language) cli.push("--language", args.language);
      if (args.force_stt) cli.push("--force-stt");
      if (args.cookies_from_browser) cli.push("--cookies-from-browser", args.cookies_from_browser);

      const data = runBridge(cli);
      if (data.error) {
        return { content: [{ type: "text", text: `Hata: ${data.error}` }], isError: true };
      }
      const header = `Kaynak: ${data.source}\nVideo ID: ${data.video_id}\nURL: ${data.url}`;
      return {
        content: [{ type: "text", text: `${header}\n\n${data.transcript}` }],
        structuredContent: data,
      };
    } catch (err) {
      return {
        content: [{ type: "text", text: `caption-catcher hatası: ${err?.message ?? String(err)}` }],
        isError: true,
      };
    }
  }
);

server.registerTool(
  "wipe_whisper_models",
  {
    title: "Delete cached Whisper models",
    description: "İndirilmiş Whisper modellerini disk cache'inden siler (~1GB geri kazandırır).",
    inputSchema: {},
  },
  async () => {
    try {
      const data = runBridge(["--wipe-models"]);
      return {
        content: [{ type: "text", text: `${data.removed} model dizini silindi (~${(data.freed_bytes / 1e9).toFixed(2)} GB).` }],
        structuredContent: data,
      };
    } catch (err) {
      return {
        content: [{ type: "text", text: `caption-catcher hatası: ${err?.message ?? String(err)}` }],
        isError: true,
      };
    }
  }
);

await server.connect(new StdioServerTransport());
