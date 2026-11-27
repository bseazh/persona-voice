import { NextRequest, NextResponse } from "next/server";
import { spawn } from "node:child_process";
import { randomUUID } from "node:crypto";
import {
  customTemplate,
  outlinePrompt,
  parseTask,
  parseTaskPrompt,
  phoneRule,
  validateTask,
  type CallTemplate,
  type LeadType,
  type TaskCard,
} from "@/lib/templates";
import { normalizeOutline, type QuestionOutline } from "@/lib/outline";
import {
  AccessToken,
  RoomConfiguration,
  RoomServiceClient,
} from "livekit-server-sdk";
import {
  db,
  initDB,
  UserError,
  authenticate,
  checkOrigin,
  login,
  hash,
  event,
  session,
  turn,
  llm,
  LLM_LABEL,
  generateReport,
  exportMarkdown,
  DURATION_SQL,
  archiveInfo,
  writeArchive,
  feishuSyncMap,
  markFeishuSynced,
  sessionSummary,
  listTemplates,
  saveCustomTemplate,
  sessionTemplate,
  outlineProgress,
  speechSettings,
  seal,
  limit,
  voiceRoute,
  speechReady,
  routeSpeechSettings,
} from "@/lib/consultation";
import { toWav } from "@/lib/qwen-asr";
import { phoneReadiness, phoneRequest } from "@/lib/phone";
export const runtime = "nodejs";
export const dynamic = "force-dynamic";
let initialized: Promise<void> | undefined;
async function setup() {
  try {
    await (initialized ??= initDB());
  } catch (e) {
    initialized = undefined;
    throw e;
  }
}
const json = (data: unknown, status = 200) =>
  NextResponse.json(data, { status, headers: { "Cache-Control": "no-store" } });
function failure(e: unknown) {
  return json(
    {
      error:
        e instanceof UserError
          ? e.message
          : "服务暂不可用，请稍后重试；已保存的内容不会因此清除",
    },
    e instanceof UserError ? e.status : 503,
  );
}
const UUID = /^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/;

/** 按模板校验任务卡并生成大纲（用户没改过清单时）。返回可直接落库的会话模板。 */
async function prepareCall(tpl: CallTemplate, b: Record<string, unknown>, requestId: string, opts: { requirePhone: boolean }) {
  const selected: Record<string, unknown> = { ...tpl };
  if (tpl.kind !== "inquiry") return selected;
  const task = parseTask(b.task, tpl);
  const errors = validateTask(task, tpl, { requirePhone: opts.requirePhone });
  if (errors.length) throw new UserError(errors[0]);
  selected.task = task;
  if (typeof b.outline === "object" && b.outline) {
    try { selected.outline = normalizeOutline(b.outline); } catch (e) { throw new UserError((e as Error).message); }
  } else if (tpl.fixedOutline && tpl.outline) {
    // 清单写死在模板里（如工作站租赁）：不按任务字段生成，直接用模板自带的那份
    selected.outline = tpl.outline;
  } else if (b.useOutline !== false) {
    try {
      const answer = await llm([
        { role: "system", content: "你是询价电话的问题设计师，只输出 JSON。" },
        { role: "user", content: outlinePrompt(task, tpl) },
      ]);
      const outline = normalizeOutline(answer.data);
      selected.outline = outline;
      await event(null, "outline.generated", { questions: outline.questions.length, usage: answer.usage, request_id: requestId });
    } catch (e) {
      await event(null, "outline.fallback", { reason: String((e as Error).message || e).slice(0, 100), request_id: requestId });
    }
  }
  return selected;
}
async function templateById(id: unknown): Promise<CallTemplate> {
  const all = await listTemplates();
  const tpl = all.find((t) => t.id === id);
  if (!tpl) throw new UserError("未知通话模板");
  return tpl;
}
const taskTitle = (tpl: CallTemplate, selected: Record<string, unknown>) =>
  tpl.kind === "inquiry"
    ? `${(selected.task as TaskCard | undefined)?.company || "未命名公司"} · ${(selected.task as TaskCard | undefined)?.category || tpl.scenario?.categoryFallback || "品类待定"}`
    : tpl.title;

export async function GET(req: NextRequest) {
  try {
    await setup();
    await authenticate(req);
    const path = req.nextUrl.pathname.split("/api/consult/")[1];
    if (path === "me")
      return json({ authenticated: true, role: "operator", llm: LLM_LABEL, templates: await listTemplates() });
    if (path === "sessions") {
      // 会话表没有 duration_ms 列：通话时长由 DURATION_SQL 现算（此前直接查这一列导致列表接口 503、前端显示「还没有任务」）。
      const rows = await db.query(
        `SELECT s.id,s.title,s.status,s.mode,s.voice_route,s.created_at,s.ended_at,s.report_status,s.phone_number,s.template,s.report,${DURATION_SQL} FROM consult_sessions s ORDER BY s.created_at DESC LIMIT 100`,
      );
      const sync = await feishuSyncMap();
      return json(rows.rows.map((r) => sessionSummary(r, sync)));
    }
    if (path === "templates") return json(await listTemplates());
    if (path === "speech") return json(await speechSettings());
    if (path === "line") return json(await phoneReadiness(voiceRoute(req.nextUrl.searchParams.get("route"))));
    const id = req.nextUrl.searchParams.get("id") || "";
    if (path === "session") {
      const c = await session(id);
      const tpl = sessionTemplate(c.template);
      // 看回传时顺手补归档：这轮之前打的电话没有归档文件，第一次打开就补上。
      let archive = c.status === "active" ? null : await archiveInfo(id).catch(() => null);
      if (!archive && c.status === "closed" && tpl.kind === "inquiry") archive = await writeArchive(id).catch(() => null);
      return json({ ...c, template: tpl, outline_progress: await outlineProgress(id, tpl.outline), archive, feishu: (await feishuSyncMap())[id] || null });
    }
    if (path === "events") {
      await session(id);
      return json(
        (await db.query("SELECT seq,kind,payload,created_at FROM consult_events WHERE session_id=$1 ORDER BY seq", [id])).rows,
      );
    }
    if (path === "feishu-pending") {
      // 给同步脚本用：还没写进飞书的、已出回传的询价电话，连同两份文件的正文。
      const sync = await feishuSyncMap();
      const all = req.nextUrl.searchParams.get("all") === "1";
      const rows = await db.query(
        `SELECT s.id,s.template,s.report,s.status,s.report_status,s.mode,s.phone_number,s.created_at,s.ended_at,s.reason,${DURATION_SQL} FROM consult_sessions s WHERE s.status='closed' AND s.report_status='ready' ORDER BY s.created_at ASC LIMIT 300`,
      );
      const calls: unknown[] = [];
      for (const r of rows.rows) {
        const tpl = sessionTemplate(r.template);
        if (tpl.kind !== "inquiry" || (!all && sync[r.id])) continue;
        calls.push({
          ...sessionSummary(r, sync), reason: r.reason, phone_number: r.phone_number || tpl.task?.phone || "",
          report: r.report,
          transcript_md: await exportMarkdown(r.id, "transcript"), report_md: await exportMarkdown(r.id, "report"),
        });
      }
      return json({ calls });
    }
    if (path === "export") {
      const kind = req.nextUrl.searchParams.get("kind") || "";
      const text = await exportMarkdown(id, kind);
      await event(id, "export.download", { kind });
      return new NextResponse(text, {
        headers: {
          "Content-Type": "text/markdown; charset=utf-8",
          "Content-Disposition": `attachment; filename="${kind}-${id}.md"`,
          "Cache-Control": "no-store",
          "X-Content-Type-Options": "nosniff",
        },
      });
    }
    return json({ error: "Not found" }, 404);
  } catch (e) {
    return failure(e);
  }
}

async function synthesize(key: string, workspace: string): Promise<Buffer> {
  const root = process.env.PERSONA_PROJECT_ROOT || "/home/ubuntu/Project/persona-voice";
  return new Promise((resolve, reject) => {
    const child = spawn(root + "/.venv-agent/bin/python", [root + "/scripts/test-workspace-tts.py"], { stdio: ["pipe", "pipe", "pipe"] });
    const chunks: Buffer[] = [];
    let bytes = 0;
    const timer = setTimeout(() => { child.kill("SIGKILL"); reject(new UserError("TTS 测试超时", 502)); }, 45000);
    child.stdout.on("data", (chunk: Buffer) => {
      bytes += chunk.length;
      if (bytes > 4 * 1024 * 1024) child.kill("SIGKILL"); else chunks.push(chunk);
    });
    child.stderr.resume();
    child.stdin.on("error", () => {});
    child.on("error", () => { clearTimeout(timer); reject(new UserError("TTS 测试组件未就绪", 503)); });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code === 0) resolve(Buffer.concat(chunks));
      else reject(new UserError("TTS 调用失败，请核对 Key、北京业务空间、模型权限和额度", 502));
    });
    child.stdin.end(JSON.stringify({ key, workspace }));
  });
}

export async function POST(req: NextRequest) {
  let testedKind: string | null = null, testRevision: string | null = null;
  try {
    await setup();
    checkOrigin(req);
    const path = req.nextUrl.pathname.split("/api/consult/")[1];
    if (path === "login") {
      if (Number(req.headers.get("content-length")) > 4096) throw new UserError("请求过大");
      const body = await req.json();
      const token = await login(typeof body.password === "string" ? body.password : "", req);
      const r = json({ ok: true });
      r.cookies.set("consultation_session", token, { httpOnly: true, secure: process.env.NODE_ENV === "production", sameSite: "strict", maxAge: 43200, path: "/" });
      return r;
    }
    await authenticate(req);
    if (path === "logout") {
      await db.query("DELETE FROM consult_auth WHERE token_hash=$1", [hash(req.cookies.get("consultation_session")?.value || "")]);
      const r = json({ ok: true });
      r.cookies.delete("consultation_session");
      return r;
    }
    if (path === "test-asr" || path === "test-tts") {
      await limit("speech-tests", 12, 600);
      const config = await speechSettings(true);
      if (!config.configured || !config.key) throw new UserError("请先保存千问 Key");
      testedKind = path === "test-asr" ? "asr_test" : "tts_test";
      testRevision = config.revision;
      await event(null, "speech.test_started", { kind: testedKind, revision: testRevision });
      let response: NextResponse;
      if (path === "test-tts") {
        const wav = await synthesize(config.key, config.workspace);
        if (wav.length < 1000 || wav.toString("ascii", 0, 4) !== "RIFF") throw new UserError("TTS 未返回有效音频", 502);
        response = new NextResponse(new Uint8Array(wav), { headers: { "Content-Type": "audio/wav", "Cache-Control": "no-store" } });
      } else {
        if (Number(req.headers.get("content-length")) > 6 * 1024 * 1024) throw new UserError("音频不能超过 5MB");
        const form = await req.formData();
        const file = form.get("audio");
        if (!(file instanceof File) || !file.size || file.size > 5 * 1024 * 1024) throw new UserError("请选择不超过 5MB 的短语音文件");
        const wav = await toWav(Buffer.from(await file.arrayBuffer()));
        const upstream = await fetch(
          (config.workspace ? `https://${config.workspace}.cn-beijing.maas.aliyuncs.com/api/v1` : "https://dashscope.aliyuncs.com/api/v1") + "/services/aigc/multimodal-generation/generation",
          {
            method: "POST",
            headers: { Authorization: "Bearer " + config.key, "Content-Type": "application/json", "X-DashScope-SSE": "disable" },
            body: JSON.stringify({
              model: "qwen-audio-3.1-asr-flash",
              input: { messages: [{ role: "user", content: [{ type: "input_audio", input_audio: { data: "data:audio/wav;base64," + wav.toString("base64") } }] }] },
              parameters: { format: "wav", sample_rate: "16000" },
            }),
            signal: AbortSignal.timeout(45000),
          },
        );
        if (!upstream.ok) throw new UserError(`千问录音 ASR 测试失败（${upstream.status}），请检查 Key、业务空间和音频`, 502);
        const body = await upstream.json();
        const text = body.text ?? body.output?.text ?? body.output?.sentence?.text ?? body.output?.output?.text;
        if (typeof text !== "string" || !text.trim()) throw new UserError("未识别到有效文字，请检查音频人声", 422);
        response = json({ text, notice: "本次验证录音 ASR，不代表实时 ASR 或电话音频已验收。" });
      }
      await db.query(
        `UPDATE consult_settings SET value=jsonb_set(value,ARRAY[$1]::text[],$2::jsonb),updated_at=now() WHERE id='speech' AND value->>'revision'=$3`,
        [testedKind, JSON.stringify({ ok: true, at: new Date().toISOString() }), testRevision],
      );
      await event(null, "speech.test_succeeded", { kind: testedKind, revision: testRevision });
      return response;
    }
    if (Number(req.headers.get("content-length")) > 16000) throw new UserError("请求过大");
    const b = await req.json();
    if (path === "task-parse" || path === "inquiry-parse") {
      // 任务卡：用户粘贴一段任务描述 → LLM 抽成模板字段让用户过目。
      await limit("inquiry-parse", 30, 3600);
      if (typeof b.text !== "string" || !b.text.trim() || b.text.length > 1500) throw new UserError("请粘贴任务描述（1500 字内）");
      const tpl = await templateById(b.template);
      if (tpl.kind !== "inquiry") throw new UserError("该模板没有任务字段");
      const answer = await llm([
        { role: "system", content: "你是电话任务解析器，只输出 JSON。" },
        { role: "user", content: parseTaskPrompt(b.text, tpl) },
      ]);
      const task = parseTask(answer.data, tpl);
      await event(null, "inquiry.parsed", { company: task.company, category: task.category, has_phone: !!task.phone });
      return json({ ok: true, task, errors: validateTask(task, tpl) });
    }
    if (path === "outline-generate") {
      const tpl = await templateById(b.template);
      if (tpl.kind !== "inquiry") throw new UserError("该模板不需要问题清单");
      // 清单写死在模板里的，原样返回，不花模型调用
      if (tpl.fixedOutline && tpl.outline) return json({ ok: true, outline: tpl.outline });
      await limit("outline-generate", 30, 3600);
      const task = parseTask(b.task, tpl);
      const answer = await llm([
        { role: "system", content: "你是询价电话的问题设计师，只输出 JSON。" },
        { role: "user", content: outlinePrompt(task, tpl) },
      ]);
      try { return json({ ok: true, outline: normalizeOutline(answer.data) }); }
      catch (e) { throw new UserError("问题清单生成失败：" + (e as Error).message, 502); }
    }
    if (path === "templates/save") {
      await limit("template-save", 20, 3600);
      const base = await templateById(b.base);
      if (base.kind !== "inquiry") throw new UserError("只能基于询价模板另存");
      let outline: QuestionOutline;
      try { outline = normalizeOutline(b.outline); } catch (e) { throw new UserError((e as Error).message); }
      const persona = b.persona && typeof b.persona === "object" ? (b.persona as Partial<CallTemplate["persona"]>) : {};
      if (persona.name !== undefined && (typeof persona.name !== "string" || !persona.name.trim() || persona.name.length > 30)) throw new UserError("人物设定名称需为 1–30 字");
      const tpl = customTemplate(base, typeof b.name === "string" ? b.name : "", outline, persona);
      await saveCustomTemplate(tpl);
      await event(null, "template.saved", { id: tpl.id, base: base.id, questions: outline.questions.length });
      return json({ ok: true, template: tpl }, 201);
    }
    if (path === "phone-dial") {
      const route = voiceRoute(b.voiceRoute);
      const tpl = await templateById(b.template);
      // 号码格式跟模板走：采购询价只收手机号；工作站租赁还收座机和 400。
      // 这里只管格式。能不能拨出去还取决于拨号控制台、拨号计划和网关 App 各自的放行名单。
      const phone = phoneRule(tpl);
      if (
        !UUID.test(b.requestId || "") || !phone.test(b.number || "") || b.consent !== true || b.sim !== 2
      ) throw new UserError(`请确认接听号码${tpl.phone ? "（" + phone.error + "）" : ""}、SIM 2 和拨号授权`);
      const selected = await prepareCall(tpl, b, b.requestId, { requirePhone: true });
      const title = (typeof b.title === "string" && b.title.trim().slice(0, 80)) || taskTitle(tpl, selected);
      const previous = (await db.query("SELECT id,phone_number,voice_route,template FROM consult_sessions WHERE id=$1 AND mode='phone'", [b.requestId])).rows[0];
      if (previous) {
        if (previous.phone_number !== b.number || previous.voice_route !== route || previous.template?.id !== b.template)
          throw new UserError("请求编号与号码不一致", 409);
        return json({ id: previous.id });
      }
      await limit("phone-dial", 10, 3600);
      const readiness = await phoneReadiness(route);
      if (!readiness.dial_enabled) throw new UserError(readiness.reason, 409);
      if (!readiness.numbers.includes(b.number)) {
        // 询价任务的号码来自任务表（表即授权凭证），放行中国大陆手机号；自由对话仍走白名单。
        if (tpl.kind !== "inquiry") throw new UserError("接听号码不在服务器允许名单中", 403);
        await event(null, "phone.whitelist_bypass", { template: tpl.id, recipient_suffix: b.number.slice(-4) });
      }
      try {
        await db.query(
          "INSERT INTO consult_sessions(id,title,template,mode,voice_state,phone_number,phone_state,voice_route) VALUES($1,$2,$3,'phone','dialing',$4,'submitting',$5)",
          [b.requestId, title, JSON.stringify(selected), b.number, route],
        );
      } catch (e) {
        if ((e as { code?: string }).code === "23505") {
          const same = (await db.query("SELECT id,phone_number,voice_route,template FROM consult_sessions WHERE id=$1", [b.requestId])).rows[0];
          if (same && same.phone_number === b.number && same.voice_route === route && same.template?.id === b.template) return json({ id: same.id });
          throw new UserError("已有未结束的电话，请先结束当前通话", 409);
        }
        throw e;
      }
      await event(b.requestId, "phone.requested", { template: tpl.id, sim: 2, recipient_suffix: b.number.slice(-4), max_seconds: tpl.limits.maxSeconds, voice_route: route });
      try {
        await phoneRequest("dial", { number: b.number, request_id: b.requestId });
      } catch (e) {
        await event(b.requestId, "phone.submit_error", { uncertain: !(e instanceof UserError && e.status < 500) });
        if (e instanceof UserError && e.status < 500) {
          await db.query("UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=now(),reason='phone_rejected',phone_state='failed' WHERE id=$1", [b.requestId]);
        } else {
          await db.query("UPDATE consult_sessions SET phone_state='uncertain' WHERE id=$1", [b.requestId]);
        }
      }
      return json({ id: b.requestId }, 201);
    }
    if (path === "speech") {
      // Key 留空 = 只改音色/语速/空间，沿用已保存的加密 Key。
      const current = (await db.query("SELECT value FROM consult_settings WHERE id='speech'")).rows[0]?.value as { encrypted?: string; asr_test?: unknown; tts_test?: unknown } | undefined;
      const hasKey = typeof b.key === "string" && b.key !== "";
      if (hasKey && (b.key.length < 20 || b.key.length > 512 || /\s/.test(b.key))) throw new UserError("请输入有效 Key");
      if (!hasKey && !current?.encrypted) throw new UserError("请输入有效 Key");
      if (typeof b.workspace !== "string" || (b.workspace !== "" && !/^llm-[a-zA-Z0-9-]{5,80}$/.test(b.workspace)))
        throw new UserError("请输入北京业务空间 ID（llm- 开头），或留空使用官方默认入口");
      const voice = typeof b.voice === "string" ? b.voice.trim().slice(0, 80) : "";
      const speechRate = typeof b.speechRate === "number" && b.speechRate >= 0.5 && b.speechRate <= 2 ? b.speechRate : 1.2;
      const value = {
        encrypted: hasKey ? seal(b.key) : current!.encrypted,
        workspace: b.workspace, voice, speech_rate: speechRate, revision: randomUUID(),
        asr_test: hasKey ? null : (current?.asr_test ?? null), tts_test: hasKey ? null : (current?.tts_test ?? null),
      };
      await db.query("INSERT INTO consult_settings VALUES('speech',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()", [JSON.stringify(value)]);
      await event(null, "speech.saved", { revision: value.revision, voice, speech_rate: speechRate });
      return json({ ok: true });
    }
    if (path === "create") {
      // 浏览器语音 / 文字演练：同一套模板与任务卡，不经过电话线路。
      await limit("create", 20, 3600);
      if (b.consent !== true) throw new UserError("请先确认会保存文字转录");
      const id = randomUUID();
      const mode = b.mode === "voice" ? "voice" : "text";
      const route = voiceRoute(b.voiceRoute);
      const tpl = await templateById(b.template);
      const selected = await prepareCall(tpl, b, id, { requirePhone: false });
      if (mode === "voice") {
        const speech = await routeSpeechSettings(route);
        if (!speechReady(speech, route))
          throw new UserError(route === "qwen-realtime" ? "请先保存千问语音 Key" : "请先在设置里完成千问 ASR 测试并在服务端配置 MiniMax Key");
      }
      const title = (typeof b.title === "string" && b.title.trim().slice(0, 80)) || taskTitle(tpl, selected);
      await db.query(
        "INSERT INTO consult_sessions(id,title,template,mode,room_name,voice_state,voice_route) VALUES($1,$2,$3,$4,$5,$6,$7)",
        [id, title, JSON.stringify(selected), mode, mode === "voice" ? "consult-" + id : null, mode === "voice" ? "ready" : null, route],
      );
      await event(id, "session.created", { template: tpl.id, mode, consent: true, voice_route: route });
      return json({ id }, 201);
    }
    const id = typeof b.id === "string" ? b.id : "";
    await session(id);
    if (path === "phone-hangup") {
      const c = await session(id);
      if (c.mode !== "phone") throw new UserError("不是电话通话");
      const result = await phoneRequest("hangup", { request_id: id });
      await event(id, "phone.hangup_requested");
      return json(result);
    }
    if (path === "phone-reconcile") {
      const c = await session(id);
      if (c.mode !== "phone") throw new UserError("不是电话通话");
      try {
        return json(await phoneRequest("call?id=" + id));
      } catch (e) {
        if (e instanceof UserError && e.status === 404 && Date.now() - new Date(c.created_at).getTime() > 60000 && ["submitting", "uncertain"].includes(c.phone_state)) {
          await db.query("UPDATE consult_sessions SET status='closed',voice_state='ended',phone_state='failed',ended_at=now(),reason='phone_not_submitted' WHERE id=$1 AND status='active'", [id]);
          await event(id, "phone.reconciled_absent");
          return json({ state: "failed" });
        }
        throw e;
      }
    }
    if (path === "voice-token") {
      const c = await session(id);
      if (c.mode !== "voice" || c.status !== "active" || c.voice_state === "ending") throw new UserError("此会话无法进入语音房间", 409);
      const url = process.env.LIVEKIT_URL, key = process.env.LIVEKIT_API_KEY, secret = process.env.LIVEKIT_API_SECRET;
      if (!url || !key || !secret) throw new UserError("实时通信服务未配置", 503);
      await limit("voice-join", 20, 600);
      const token = new AccessToken(key, secret, { identity: "consult-user-" + id, name: "演练用户", ttl: "20m" });
      token.addGrant({ room: c.room_name, roomJoin: true, canPublish: true, canSubscribe: true, canPublishData: true });
      token.roomConfig = RoomConfiguration.fromJson({ agents: [{ agentName: process.env.LIVEKIT_AGENT_NAME || "persona-voice-agent" }] });
      await db.query("UPDATE consult_sessions SET voice_state='connecting' WHERE id=$1 AND voice_state='ready'", [id]);
      await event(id, "voice.token_issued");
      return json({ serverUrl: url, participantToken: await token.toJwt() });
    }
    if (path === "voice-end") {
      const c = await session(id);
      if (c.mode === "text" || c.status !== "active") throw new UserError("此语音会话已结束", 409);
      if (c.mode === "phone" && !c.room_name) {
        await phoneRequest("hangup", { request_id: id });
        await event(id, "phone.hangup_requested");
        return json({ ok: true });
      }
      await db.query("UPDATE consult_sessions SET voice_state='ending' WHERE id=$1", [id]);
      await event(id, "voice.end_requested");
      return json({ ok: true });
    }
    if (path === "voice-abort") {
      const c = await session(id);
      if (c.mode === "text") throw new UserError("不是语音会话");
      if (c.room_name) {
        const rooms = new RoomServiceClient(process.env.LIVEKIT_API_URL || "http://127.0.0.1:7880", process.env.LIVEKIT_API_KEY, process.env.LIVEKIT_API_SECRET);
        await rooms.deleteRoom(c.room_name).catch(() => {});
      }
      await db.query("UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=COALESCE(ended_at,now()),reason=COALESCE(reason,'operator_force_end') WHERE id=$1", [id]);
      await event(id, "voice.force_end");
      return json({ ok: true });
    }
    if (path === "turn") return json(await turn(id, typeof b.text === "string" ? b.text : null, String(b.requestId || ""), b.finish === true));
    if (path === "report") return json(await generateReport(id));
    if (path === "report-lead") {
      // 线索类型与「已收书面报价」只能由人工标记，不从对话推断。
      const c = await session(id);
      const tpl = sessionTemplate(c.template);
      if (tpl.kind !== "inquiry" || c.report_status !== "ready" || !c.report) throw new UserError("报告尚未生成", 409);
      const lead = b.lead_type === "" ? "" : String(b.lead_type);
      if (lead && !(tpl.report?.leadTypes || []).includes(lead as LeadType)) throw new UserError("线索类型无效");
      const written = b.written_quote === true;
      const report = { ...(c.report as object), lead_type: lead, written_quote: written };
      await db.query("UPDATE consult_sessions SET report=$2 WHERE id=$1", [id, JSON.stringify(report)]);
      await event(id, "report.lead_marked", { lead_type: lead, written_quote: written });
      return json({ ok: true, report });
    }
    if (path === "feishu-mark") {
      // 同步脚本写完飞书后回报记录编号，页面据此显示「已写入飞书」。
      await session(id);
      const info = {
        ...(typeof b.task_record_id === "string" && b.task_record_id ? { task_record_id: b.task_record_id.slice(0, 64) } : {}),
        ...(typeof b.call_record_id === "string" && b.call_record_id ? { call_record_id: b.call_record_id.slice(0, 64) } : {}),
      };
      await markFeishuSynced(id, info);
      return json({ ok: true });
    }
    if (path === "delete") {
      const c = await session(id);
      if (c.lease_until && new Date(c.lease_until).getTime() > Date.now()) throw new UserError("当前仍在处理，请稍后删除", 409);
      await db.query("DELETE FROM consult_sessions WHERE id=$1", [id]);
      await event(null, "session.deleted", { id });
      return json({ ok: true });
    }
    return json({ error: "Not found" }, 404);
  } catch (e) {
    if (testedKind && testRevision) {
      await db.query(
        `UPDATE consult_settings SET value=jsonb_set(value,ARRAY[$1]::text[],$2::jsonb) WHERE id='speech' AND value->>'revision'=$3`,
        [testedKind, JSON.stringify({ ok: false, at: new Date().toISOString() }), testRevision],
      ).catch(() => {});
      await event(null, "speech.test_failed", { kind: testedKind, error: e instanceof UserError ? e.message : "test_error" }).catch(() => {});
    }
    return failure(e);
  }
}
