import { NextRequest, NextResponse } from "next/server";
import { spawn } from "node:child_process";
import { writeFile as writeFileAsync } from "node:fs/promises";
import { randomUUID } from "node:crypto";
import { importBrief } from "@/lib/consultation";
import { procurementId, procurementTemplate, procurementOutline, procurementOutlinePrompt } from "@/lib/procurement";
import { inquiryId, inquiryOutlinePrompt, parseInquiryTask, parseInquiryTaskPrompt, type InquiryTask } from "@/lib/inquiry";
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
  generateReport,
  exportMarkdown,
  template,
  speechSettings,
  seal,
  limit,
  voiceRoute,
  speechReady,
  doubaoSettings,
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

export async function GET(req: NextRequest) {
  try {
    await setup();
    await authenticate(req);
    const path = req.nextUrl.pathname.split("/api/consult/")[1];
    if (path === "me")
      return json({ authenticated: true, role: "operator", template });
    if (path === "sessions")
      return json(
        (
          await db.query(
            "SELECT id,title,status,mode,voice_route,created_at,ended_at,report_status FROM consult_sessions ORDER BY created_at DESC LIMIT 100",
          )
        ).rows,
      );
    if (path === "speech") return json(await speechSettings());
    if (path === "doubao") return json(await doubaoSettings());
    if (path === "line") return json(await phoneReadiness(voiceRoute(req.nextUrl.searchParams.get("route"))));
    const id = req.nextUrl.searchParams.get("id") || "";
    if (path === "session") return json(await session(id));
    if (path === "events") {
      await session(id);
      return json(
        (
          await db.query(
            "SELECT seq,kind,payload,created_at FROM consult_events WHERE session_id=$1 ORDER BY seq",
            [id],
          )
        ).rows,
      );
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
  const root =
    process.env.PERSONA_PROJECT_ROOT || "/home/ubuntu/Project/persona-voice";
  return new Promise((resolve, reject) => {
    const child = spawn(
      root + "/.venv-agent/bin/python",
      [root + "/scripts/test-workspace-tts.py"],
      { stdio: ["pipe", "pipe", "pipe"] },
    );
    const chunks: Buffer[] = [];
    let bytes = 0;
    const timer = setTimeout(() => {
      child.kill("SIGKILL");
      reject(new UserError("TTS 测试超时", 502));
    }, 45000);
    child.stdout.on("data", (chunk: Buffer) => {
      bytes += chunk.length;
      if (bytes > 4 * 1024 * 1024) {
        child.kill("SIGKILL");
      } else chunks.push(chunk);
    });
    child.stderr.resume();
    child.stdin.on("error", () => {});
    child.on("error", () => {
      clearTimeout(timer);
      reject(new UserError("TTS 测试组件未就绪", 503));
    });
    child.on("close", (code) => {
      clearTimeout(timer);
      if (code === 0) resolve(Buffer.concat(chunks));
      else
        reject(
          new UserError(
            "TTS 调用失败，请核对 Key、北京业务空间、模型权限和额度",
            502,
          ),
        );
    });
    child.stdin.end(JSON.stringify({ key, workspace }));
  });
}
async function testDoubao(key: string, voice: string): Promise<{ok: boolean; audio?: string; logid?: string; error_type?: string}> {
  const root = process.env.PERSONA_PROJECT_ROOT || "/home/ubuntu/Project/persona-voice";
  return new Promise((resolve, reject) => {
    const child = spawn(root + "/.venv-agent/bin/python", [root + "/scripts/test-doubao-realtime.py"], {stdio:["pipe","pipe","pipe"]});
    const chunks: Buffer[] = []; let size = 0;
    const timer = setTimeout(() => { child.kill("SIGKILL"); reject(new UserError("豆包连接测试超时",502)); },35000);
    child.stdout.on("data", (c: Buffer) => { size += c.length; if(size > 3*1024*1024) child.kill("SIGKILL"); else chunks.push(c); });
    child.stderr.resume(); child.stdin.on("error",()=>{});
    child.on("error",()=>{clearTimeout(timer);reject(new UserError("豆包测试组件未就绪",503));});
    child.on("close",()=>{clearTimeout(timer);try { resolve(JSON.parse(Buffer.concat(chunks).toString("utf8"))); } catch { reject(new UserError("豆包测试未返回有效结果",502)); }});
    child.stdin.end(JSON.stringify({key,voice}));
  });
}
export async function POST(req: NextRequest) {
  let testedKind: string | null = null,
    testRevision: string | null = null;
  try {
    await setup();
    checkOrigin(req);
    const path = req.nextUrl.pathname.split("/api/consult/")[1];
    if (path === "login") {
      if (Number(req.headers.get("content-length")) > 4096)
        throw new UserError("请求过大");
      const body = await req.json();
      const token = await login(
        typeof body.password === "string" ? body.password : "",
        req,
      );
      const r = json({ ok: true });
      r.cookies.set("consultation_session", token, {
        httpOnly: true,
        secure: process.env.NODE_ENV === "production",
        sameSite: "strict",
        maxAge: 43200,
        path: "/",
      });
      return r;
    }
    await authenticate(req);
    if (path === "logout") {
      await db.query("DELETE FROM consult_auth WHERE token_hash=$1", [
        hash(req.cookies.get("consultation_session")?.value || ""),
      ]);
      const r = json({ ok: true });
      r.cookies.delete("consultation_session");
      return r;
    }
    if (path === "test-asr" || path === "test-tts") {
      await limit("speech-tests", 12, 600);
      const config = await speechSettings(true);
      if (!config.configured || !config.key)
        throw new UserError("请先保存千问 Key");
      testedKind = path === "test-asr" ? "asr_test" : "tts_test";
      testRevision = config.revision;
      await event(null, "speech.test_started", {
        kind: testedKind,
        revision: testRevision,
      });
      let response: NextResponse;
      if (path === "test-tts") {
        const wav = await synthesize(config.key, config.workspace);
        if (wav.length < 1000 || wav.toString("ascii", 0, 4) !== "RIFF")
          throw new UserError("TTS 未返回有效音频", 502);
        response = new NextResponse(new Uint8Array(wav), {
          headers: { "Content-Type": "audio/wav", "Cache-Control": "no-store" },
        });
      } else {
        if (Number(req.headers.get("content-length")) > 6 * 1024 * 1024)
          throw new UserError("音频不能超过 5MB");
        const form = await req.formData();
        const file = form.get("audio");
        if (
          !(file instanceof File) ||
          !file.size ||
          file.size > 5 * 1024 * 1024
        )
          throw new UserError("请选择不超过 5MB 的短语音文件");
        const wav = await toWav(Buffer.from(await file.arrayBuffer()));
        const upstream = await fetch(
          (config.workspace
            ? `https://${config.workspace}.cn-beijing.maas.aliyuncs.com/api/v1`
            : "https://dashscope.aliyuncs.com/api/v1") +
            "/services/aigc/multimodal-generation/generation",
          {
            method: "POST",
            headers: {
              Authorization: "Bearer " + config.key,
              "Content-Type": "application/json",
              "X-DashScope-SSE": "disable",
            },
            body: JSON.stringify({
              model: "qwen-audio-3.1-asr-flash",
              input: {
                messages: [
                  {
                    role: "user",
                    content: [
                      {
                        type: "input_audio",
                        input_audio: {
                          data:
                            "data:audio/wav;base64," + wav.toString("base64"),
                        },
                      },
                    ],
                  },
                ],
              },
              parameters: { format: "wav", sample_rate: "16000" },
            }),
            signal: AbortSignal.timeout(45000),
          },
        );
        if (!upstream.ok)
          throw new UserError(
            `千问录音 ASR 测试失败（${upstream.status}），请检查 Key、业务空间和音频`,
            502,
          );
        const body = await upstream.json();
        const text =
          body.text ??
          body.output?.text ??
          body.output?.sentence?.text ??
          body.output?.output?.text;
        if (typeof text !== "string" || !text.trim())
          throw new UserError("未识别到有效文字，请检查音频人声", 422);
        response = json({
          text,
          notice: "本次验证录音 ASR，不代表实时 ASR 或电话音频已验收。",
        });
      }
      await db.query(
        `UPDATE consult_settings SET value=jsonb_set(value,ARRAY[$1]::text[],$2::jsonb),updated_at=now() WHERE id='speech' AND value->>'revision'=$3`,
        [
          testedKind,
          JSON.stringify({ ok: true, at: new Date().toISOString() }),
          testRevision,
        ],
      );
      await event(null, "speech.test_succeeded", {
        kind: testedKind,
        revision: testRevision,
      });
      return response;
    }
    if (Number(req.headers.get("content-length")) > 12000)
      throw new UserError("请求过大");
    const b = await req.json();
    if (path === "doubao") {
      if (typeof b.key !== "string" || b.key.length < 16 || b.key.length > 512 || /\s/.test(b.key))
        throw new UserError("请输入火山语音 API Key");
      if (!['zh_male_xiaotian_jupiter_bigtts','zh_female_vv_jupiter_bigtts'].includes(b.voice))
        throw new UserError("请选择支持的豆包音色");
      const value = {encrypted:seal(b.key),voice:b.voice,revision:randomUUID(),test:null};
      await db.query("INSERT INTO consult_settings VALUES('doubao',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()",[JSON.stringify(value)]);
      await event(null,"doubao.saved",{revision:value.revision});
      return json({ok:true});
    }
    if (path === "test-doubao") {
      await limit("doubao-tests",6,600);
      const config = await doubaoSettings(true);
      if (!config.key) throw new UserError("请先保存豆包 Key");
      await db.query("UPDATE consult_settings SET value=jsonb_set(value,'{test}','null'::jsonb) WHERE id='doubao' AND value->>'revision'=$1",[config.revision]);
      await event(null,"doubao.test_started",{revision:config.revision});
      let result;
      try { result = await testDoubao(config.key,config.voice); }
      catch {
        await event(null,"doubao.test_failed",{revision:config.revision,reason:"probe_unavailable_or_timeout"});
        throw new UserError("豆包连接测试失败或超时，请核对 Key、权限与服务器网络后重试",502);
      }
      const ok = result.ok === true && typeof result.audio === "string" && result.audio.length > 1000;
      const record = {ok,at:new Date().toISOString(),scope:"session_and_prescribed_audio_not_asr_or_phone"};
      const saved = await db.query("UPDATE consult_settings SET value=jsonb_set(value,'{test}',$1::jsonb),updated_at=now() WHERE id='doubao' AND value->>'revision'=$2",[JSON.stringify(record),config.revision]);
      if (!saved.rowCount) throw new UserError("配置已更换，请重新测试",409);
      await event(null,ok ? "doubao.test_succeeded" : "doubao.test_failed",{revision:config.revision,scope:record.scope});
      if (!ok) throw new UserError("豆包测试失败：请核对火山语音 Key、Seeduplex 权限、音色和额度",502);
      return json({ok:true,audio:result.audio,scope:record.scope});
    }
    if (path === "phone-dial") {
      const route = voiceRoute(b.voiceRoute);
      let selected = template as Record<string, unknown>;
      if (b.template === procurementId) {
        try { selected = procurementTemplate(b.project); } catch(e) { throw new UserError((e as Error).message); }
        if (typeof b.brief === "string" && b.brief.trim())
          (selected as { brief?: string }).brief = b.brief.trim().slice(0, 2000);
        if (b.useOutline !== false && (selected as { brief?: string }).brief) {
          // 动态问题大纲（M2）：LLM 按要点生成个性化问题清单；失败静默降级到固定六问。
          try {
            const brief = (selected as { brief?: string }).brief || "";
            const answer = await llm([
              { role: "system", content: "你是采购电话的问题设计师，只输出 JSON。" },
              { role: "user", content: procurementOutlinePrompt(selected.project as Record<string, string>, brief) },
            ]);
            const outline = procurementOutline(answer.data);
            (selected as { outline?: unknown }).outline = outline;
            // 会话此刻尚未 INSERT（在 readiness 检查之后），事件只能挂 null。
            await event(null, "outline.generated", { questions: outline.questions.length, usage: answer.usage, request_id: b.requestId });
          } catch (e) {
            await event(null, "outline.fallback", { reason: String((e as Error).message || e).slice(0, 100), request_id: b.requestId });
          }
        }
        if (!["pipeline","qwen-realtime","minimax-realtime","pipeline-minimax"].includes(route)) throw new UserError("采购模板目前支持千问流水线、Qwen 全双工、MiniMax 端到端或 MiniMax 流式流水线");
      }
      if (b.template === inquiryId) {
        try {
          selected = { id: inquiryId, title: "询价任务电话", version: 1, task: parseInquiryTask(b.task) };
        } catch (e) { throw new UserError((e as Error).message); }
        if (b.useOutline !== false) {
          try {
            const answer = await llm([
              { role: "system", content: "你是询价电话的问题设计师，只输出 JSON。" },
              { role: "user", content: inquiryOutlinePrompt(selected.task as InquiryTask) },
            ]);
            const outline = procurementOutline(answer.data);
            (selected as { outline?: unknown }).outline = outline;
            // 会话此刻尚未 INSERT，事件挂 null（request_id 留在 payload 里便于关联）。
            await event(null, "outline.generated", { questions: outline.questions.length, usage: answer.usage, mode: "inquiry", request_id: b.requestId });
          } catch (e) {
            await event(null, "outline.fallback", { reason: String((e as Error).message || e).slice(0, 100), mode: "inquiry", request_id: b.requestId });
          }
        }
      }
      if (
        !/^[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}$/.test(
          b.requestId || "",
        ) ||
        !/^1[0-9]{10}$/.test(b.number || "") ||
        !["free-chat-v1", procurementId, inquiryId].includes(b.template) ||
        b.consent !== true ||
        b.sim !== 2
      )
        throw new UserError("请确认自由对话模板、接听号码、SIM 2 和拨号授权");
      const previous = (
        await db.query(
          "SELECT id,phone_number,voice_route,template FROM consult_sessions WHERE id=$1 AND mode='phone'",
          [b.requestId],
        )
      ).rows[0];
      if (previous) {
        if (previous.phone_number !== b.number || previous.voice_route !== route || previous.template?.id !== b.template || (b.template === procurementId && JSON.stringify(procurementTemplate(previous.template.project)) !== JSON.stringify(selected)))
          throw new UserError("请求编号与号码不一致", 409);
        return json({ id: previous.id });
      }
      await limit("phone-dial", 10, 3600);
      const readiness = await phoneReadiness(route);
      if (!readiness.dial_enabled) throw new UserError(readiness.reason, 409);
      if (!readiness.numbers.includes(b.number) && !(b.template === inquiryId && /^1[0-9]{10}$/.test(b.number)))
        // 询价任务的号码来自客户任务表（表即授权凭证），放行中国大陆手机号；手拨场景仍走白名单。
        throw new UserError("接听号码不在服务器允许名单中", 403);
      try {
        await db.query(
          "INSERT INTO consult_sessions(id,title,template,mode,voice_state,phone_number,phone_state,voice_route) VALUES($1,$2,$3,'phone','dialing',$4,'submitting',$5)",
          [
            b.requestId,
            typeof b.title === "string"
              ? b.title.trim().slice(0, 80) || "电话自由对话"
              : "电话自由对话",
            JSON.stringify(selected),
            b.number,
            route,
          ],
        );
      } catch (e) {
        if ((e as { code?: string }).code === "23505") {
          const same = (
            await db.query(
              "SELECT id,phone_number,voice_route,template FROM consult_sessions WHERE id=$1",
              [b.requestId],
            )
          ).rows[0];
          if (same && same.phone_number === b.number && same.voice_route === route && same.template?.id === b.template && (b.template !== procurementId || JSON.stringify(procurementTemplate(same.template.project)) === JSON.stringify(selected)))
            return json({ id: same.id });
          throw new UserError("已有未结束的电话咨询，请先查看该咨询", 409);
        }
        throw e;
      }
      await event(b.requestId, "phone.requested", {
        template: b.template,
        sim: 2,
        recipient_suffix: b.number.slice(-4),
        max_seconds: 180,
        voice_route: route,
      });
      try {
        await phoneRequest("dial", {
          number: b.number,
          request_id: b.requestId,
        });
      } catch (e) {
        await event(b.requestId, "phone.submit_error", {
          uncertain: !(e instanceof UserError && e.status < 500),
        });
        if (e instanceof UserError && e.status < 500) {
          await db.query(
            "UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=now(),reason='phone_rejected',phone_state='failed' WHERE id=$1",
            [b.requestId],
          );
        } else {
          await db.query(
            "UPDATE consult_sessions SET phone_state='uncertain' WHERE id=$1",
            [b.requestId],
          );
        }
      }
      return json({ id: b.requestId }, 201);
    }
    if (path === "speech") {
      if (
        typeof b.key !== "string" ||
        b.key.length < 20 ||
        b.key.length > 512 ||
        /\s/.test(b.key)
      )
        throw new UserError("请输入有效 Key");
      if (
        typeof b.workspace !== "string" ||
        (b.workspace !== "" && !/^llm-[a-zA-Z0-9-]{5,80}$/.test(b.workspace))
      )
        throw new UserError(
          "请输入北京业务空间 ID（llm- 开头），或留空使用官方默认入口",
        );
      const value = {
        encrypted: seal(b.key),
        workspace: b.workspace,
        revision: randomUUID(),
        asr_test: null,
        tts_test: null,
      };
      await db.query(
        "INSERT INTO consult_settings VALUES('speech',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()",
        [JSON.stringify(value)],
      );
      await event(null, "speech.saved", { revision: value.revision });
      return json({ ok: true });
    }
    if (path === "line") {
      if (
        !/^1[0-9]{10}$/.test(b.caller) ||
        !/^1[0-9]{10}$/.test(b.recipient) ||
        ![1, 2].includes(b.sim)
      )
        throw new UserError("请输入有效号码及 SIM 1 或 2");
      const value = { caller: b.caller, recipient: b.recipient, sim: b.sim };
      await db.query(
        "INSERT INTO consult_settings VALUES('line',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()",
        [JSON.stringify(value)],
      );
      await event(null, "line.preferences_saved", { sim: b.sim });
      return json({
        ok: true,
        notice: "已保存线路偏好，尚未修改手机或 Asterisk 实际配置。",
      });
    }
    if (path === "create") {
      await limit("create", 20, 3600);
      if (b.consent !== true)
        throw new UserError("请先确认文字保存与非诊断声明");
      const id = randomUUID();
      const mode = b.mode === "voice" ? "voice" : "text";
      const route = voiceRoute(b.voiceRoute);
      if (b.template && !["free-chat-v1",procurementId].includes(b.template)) throw new UserError("未知模板");
      let selected = template as Record<string, unknown>;
      if (b.template === procurementId) {
        try { selected = procurementTemplate(b.project); } catch(e) { throw new UserError((e as Error).message); }
        if (typeof b.brief === "string" && b.brief.trim())
          (selected as { brief?: string }).brief = b.brief.trim().slice(0, 2000);
        if (mode === "voice" && !["pipeline","qwen-realtime","minimax-realtime","pipeline-minimax"].includes(route)) throw new UserError("采购模板目前支持千问流水线、Qwen 全双工、MiniMax 端到端或 MiniMax 流式流水线");
      }
      if (mode === "voice") {
        const speech = await routeSpeechSettings(route);
        if (!speechReady(speech, route))
          throw new UserError(route === "pipeline-mimo-all" ? "请先在服务端配置 MiMo Key" : route === "pipeline-mimo" ? "请先完成千问 ASR 测试并在服务端配置 MiMo Key" : route === "doubao-realtime" ? "请先在语音配置保存豆包 Key 并完成连接与音频测试" : route === "qwen-realtime" ? "请先保存千问语音 Key" : "请先在语音配置完成 ASR 和 TTS 测试");
      }
      const title =
        typeof b.title === "string"
          ? b.title.trim().slice(0, 80)
          : "自由对话测试";
      await db.query(
        "INSERT INTO consult_sessions(id,title,template,mode,room_name,voice_state,voice_route) VALUES($1,$2,$3,$4,$5,$6,$7)",
        [
          id,
          title || "自由对话测试",
          JSON.stringify(selected),
          mode,
          mode === "voice" ? "consult-" + id : null,
          mode === "voice" ? "ready" : null,
          route,
        ],
      );
      await event(id, "session.created", {
        template: b.template || "free-chat-v1",
        mode,
        consent: true,
        voice_route: route,
      });
      return json({ id }, 201);
    }
    if (path === "inquiry-parse") {
      // 询价任务卡：用户粘贴一段任务描述 → LLM 抽成结构化字段让用户过目。
      await limit("inquiry-parse", 30, 3600);
      if (typeof b.text !== "string" || !b.text.trim() || b.text.length > 1500)
        throw new UserError("请粘贴任务描述（1500 字内）");
      const answer = await llm([
        { role: "system", content: "你是电话任务解析器，只输出 JSON。" },
        { role: "user", content: parseInquiryTaskPrompt(b.text) },
      ]);
      const task = parseInquiryTask(answer.data);
      await event(null, "inquiry.parsed", { company: task.company, category: task.category, has_phone: !!task.phone });
      return json({ ok: true, task });
    }
    if (path === "brief-upload") {
      await limit("brief-upload", 20, 3600);
      const text = typeof b.text === "string" ? b.text.trim().slice(0, 4000) : "";
      if (!text) throw new UserError("请输入今日通话要点内容");
      const stamp = new Date().toISOString().replace(/[-:TZ.]/g, "").slice(0, 14);
      const tmp = `/tmp/call-brief-${stamp}.md`;
      await writeFileAsync(tmp, `# 今日通话要点（${stamp.slice(0, 8)}）\n\n${text}\n`, "utf8");
      const uri = await importBrief(tmp, `viking://resources/call-briefs/brief-${stamp}.md`);
      await db.query(
        "INSERT INTO consult_settings(id,value,updated_at) VALUES('call_brief',$1,now()) ON CONFLICT(id) DO UPDATE SET value=$1,updated_at=now()",
        [JSON.stringify({ text: text, uri: uri, saved_at: new Date().toISOString() })],
      );
      await event(null, "brief.uploaded", { uri: uri, characters: text.length });
      return json({ ok: true, uri: uri });
    }
    const id = typeof b.id === "string" ? b.id : "";
    await session(id);
    if (path === "phone-hangup") {
      const c = await session(id);
      if (c.mode !== "phone") throw new UserError("不是电话咨询");
      const result = await phoneRequest("hangup", { request_id: id });
      await event(id, "phone.hangup_requested");
      return json(result);
    }
    if (path === "phone-reconcile") {
      const c = await session(id);
      if (c.mode !== "phone") throw new UserError("不是电话咨询");
      try {
        return json(await phoneRequest("call?id=" + id));
      } catch (e) {
        if (
          e instanceof UserError &&
          e.status === 404 &&
          Date.now() - new Date(c.created_at).getTime() > 60000 &&
          ["submitting", "uncertain"].includes(c.phone_state)
        ) {
          await db.query(
            "UPDATE consult_sessions SET status='closed',voice_state='ended',phone_state='failed',ended_at=now(),reason='phone_not_submitted' WHERE id=$1 AND status='active'",
            [id],
          );
          await event(id, "phone.reconciled_absent");
          return json({ state: "failed" });
        }
        throw e;
      }
    }
    if (path === "voice-token") {
      const c = await session(id);
      if (
        c.mode !== "voice" ||
        c.status !== "active" ||
        c.voice_state === "ending"
      )
        throw new UserError("此会话无法进入语音房间", 409);
      const url = process.env.LIVEKIT_URL,
        key = process.env.LIVEKIT_API_KEY,
        secret = process.env.LIVEKIT_API_SECRET;
      if (!url || !key || !secret)
        throw new UserError("实时通信服务未配置", 503);
      await limit("voice-join", 20, 600);
      const token = new AccessToken(key, secret, {
        identity: "consult-user-" + id,
        name: "咨询用户",
        ttl: "10m",
      });
      token.addGrant({
        room: c.room_name,
        roomJoin: true,
        canPublish: true,
        canSubscribe: true,
        canPublishData: true,
      });
      token.roomConfig = RoomConfiguration.fromJson({
        agents: [
          {
            agentName: process.env.LIVEKIT_AGENT_NAME || "persona-voice-agent",
          },
        ],
      });
      await db.query(
        "UPDATE consult_sessions SET voice_state='connecting' WHERE id=$1 AND voice_state='ready'",
        [id],
      );
      await event(id, "voice.token_issued");
      return json({ serverUrl: url, participantToken: await token.toJwt() });
    }
    if (path === "voice-end") {
      const c = await session(id);
      if (c.mode === "text" || c.status !== "active")
        throw new UserError("此语音会话已结束", 409);
      if (c.mode === "phone" && !c.room_name) {
        await phoneRequest("hangup", { request_id: id });
        await event(id, "phone.hangup_requested");
        return json({ ok: true });
      }
      await db.query(
        "UPDATE consult_sessions SET voice_state='ending' WHERE id=$1",
        [id],
      );
      await event(id, "voice.end_requested");
      return json({ ok: true });
    }
    if (path === "voice-abort") {
      const c = await session(id);
      if (c.mode === "text") throw new UserError("不是语音会话");
      if (c.room_name) {
        const rooms = new RoomServiceClient(
          process.env.LIVEKIT_API_URL || "http://127.0.0.1:7880",
          process.env.LIVEKIT_API_KEY,
          process.env.LIVEKIT_API_SECRET,
        );
        await rooms.deleteRoom(c.room_name).catch(() => {});
      }
      await db.query(
        "UPDATE consult_sessions SET status='closed',voice_state='ended',ended_at=COALESCE(ended_at,now()),reason=COALESCE(reason,'operator_force_end') WHERE id=$1",
        [id],
      );
      await event(id, "voice.force_end");
      return json({ ok: true });
    }
    if (path === "turn")
      return json(
        await turn(
          id,
          typeof b.text === "string" ? b.text : null,
          String(b.requestId || ""),
          b.finish === true,
        ),
      );
    if (path === "report") return json(await generateReport(id));
    if (path === "delete") {
      const c = await session(id);
      if (c.lease_until && new Date(c.lease_until).getTime() > Date.now())
        throw new UserError("当前仍在处理，请稍后删除", 409);
      await db.query("DELETE FROM consult_sessions WHERE id=$1", [id]);
      await event(null, "session.deleted", { id });
      return json({ ok: true });
    }
    return json({ error: "Not found" }, 404);
  } catch (e) {
    if (testedKind && testRevision) {
      await db
        .query(
          `UPDATE consult_settings SET value=jsonb_set(value,ARRAY[$1]::text[],$2::jsonb) WHERE id='speech' AND value->>'revision'=$3`,
          [
            testedKind,
            JSON.stringify({ ok: false, at: new Date().toISOString() }),
            testRevision,
          ],
        )
        .catch(() => {});
      await event(null, "speech.test_failed", {
        kind: testedKind,
        error: e instanceof UserError ? e.message : "test_error",
      }).catch(() => {});
    }
    return failure(e);
  }
}
