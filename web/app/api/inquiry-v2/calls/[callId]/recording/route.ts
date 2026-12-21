import { readFile, stat } from "node:fs/promises";
import path from "node:path";
import { NextRequest, NextResponse } from "next/server";

import { authenticate, initDB, UserError } from "@/lib/consultation";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const UUID_RE = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/i;
const DEFAULT_MONITOR_DIR = "/var/spool/asterisk/monitor";

function monitorDir(): string {
  return process.env.ASTERISK_MONITOR_DIR || DEFAULT_MONITOR_DIR;
}

/**
 * GET /api/inquiry-v2/calls/[callId]/recording[?download=1]
 *
 * Authenticated recording reader backed by Asterisk's local monitor directory
 * (`/var/spool/asterisk/monitor/<callId>.wav`). Supports HTTP Range requests
 * for smooth in-browser audio scrubbing.
 *
 * Storage seam: when Tencent Cloud COS archiving is configured later,
 * redirect or stream from the COS object here without changing callers.
 */
export async function GET(
  req: NextRequest,
  context: { params: Promise<{ callId: string }> },
) {
  try {
    await initDB();
    await authenticate(req);

    const { callId } = await context.params;
    const id = decodeURIComponent(callId || "").trim();
    if (!UUID_RE.test(id)) throw new UserError("无效的通话编号", 400);

    const filePath = path.join(monitorDir(), `${id}.wav`);
    let fileSize = 0;
    try {
      const info = await stat(filePath);
      if (!info.isFile() || info.size <= 44) {
        throw new UserError("该通电话暂无有效录音", 404);
      }
      fileSize = info.size;
    } catch (err) {
      if (err instanceof UserError) throw err;
      throw new UserError("未找到录音文件", 404);
    }

    const download = req.nextUrl.searchParams.get("download") === "1";
    const data = await readFile(filePath);
    const headers = new Headers({
      "Content-Type": "audio/wav",
      "Accept-Ranges": "bytes",
      "Cache-Control": "no-store",
      "Content-Disposition": download
        ? `attachment; filename="${id}.wav"`
        : `inline; filename="${id}.wav"`,
    });

    const range = req.headers.get("range");
    if (range) {
      const match = /^bytes=(\d*)-(\d*)$/.exec(range.trim());
      if (match) {
        const start = match[1] ? Number(match[1]) : 0;
        const end = match[2] ? Math.min(Number(match[2]), fileSize - 1) : fileSize - 1;
        if (Number.isFinite(start) && Number.isFinite(end) && start <= end && start < fileSize) {
          headers.set("Content-Range", `bytes ${start}-${end}/${fileSize}`);
          headers.set("Content-Length", String(end - start + 1));
          return new NextResponse(data.subarray(start, end + 1), { status: 206, headers });
        }
      }
    }

    headers.set("Content-Length", String(fileSize));
    return new NextResponse(data, { status: 200, headers });
  } catch (err) {
    if (err instanceof UserError) {
      return NextResponse.json({ ok: false, error: err.message }, { status: err.status });
    }
    return NextResponse.json(
      { ok: false, error: "recording_read_failed", detail: String(err) },
      { status: 503 },
    );
  }
}
