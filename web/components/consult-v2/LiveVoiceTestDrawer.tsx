"use client";

/**
 * 麦克风实时测试抽屉（W1 Day 3 · Module 2B）：浏览器经 LiveKit WebRTC 直连真机
 * persona-voice-agent worker（web-test-* 房间），与真实手机通话 1:1 同款打断 /
 * 2s 启播保护 / TTS 延迟，全程不碰 SIP/Asterisk/电话系统（WebRTC-only，不拨号）。
 *
 * 铁律与约定：
 * - 连接的是「已保存」的智能体配置（/api/inquiry-v2/voice/token 在服务器端编译
 *   SAVED agent）；编辑器当前未保存草稿只作展示对照，不参与本次测试（UI 明示）。
 * - livekit-client 只在「开始语音测试」点击链路里动态 import：编辑器首包不背
 *   SDK，也无 SSR 窗口对象问题。
 * - 清理只写一份（teardown）：关闭按钮 / RoomEvent.Disconnected / 组件卸载
 *   三个出口全部汇入，停掉全部本地轨道、关 AudioContext、取消 rAF、断开房间，
 *   并推进 epochRef 让所有在途异步步骤立即作废，杜绝麦克风流泄漏。
 * - 转写面板只渲染「已认识形状」的事件（DataReceived JSON / TranscriptionReceived
 *   分段），不发明协议；没消息就一直显示「等待语音…」。
 */
import { useCallback, useEffect, useRef, useState } from "react";
import type { LocalAudioTrack, RemoteAudioTrack, Room } from "livekit-client";

import styles from "./LiveVoiceTestDrawer.module.css";

import {
  mapVoiceConnectError,
  nextVoiceSessionState,
  upsertVoiceTurn,
  VOICE_ERR_GENERIC,
  type VoiceSessionEvent,
  type VoiceSessionState,
  type VoiceTranscriptTurn,
} from "./voice-test-helpers";

// node --test 的类型剥离不处理 JSX，纯助手放同级 voice-test-helpers.ts；这里
// 原样 re-export，保持「抽屉文件导出 mapVoiceConnectError」的 TS 使用方契约。
export { mapVoiceConnectError, nextVoiceSessionState };
export type { VoiceSessionEvent, VoiceSessionState };

export interface LiveVoiceTestDrawerProps {
  open: boolean;
  agentId: string;
  agentName: string;
  /** 编辑器当前开场白草稿（仅展示对照；测试用的是服务器已保存版本）。 */
  openingTemplate: string;
  /** 编辑器当前提示词草稿（仅展示对照；测试用的是服务器已保存版本）。 */
  systemPrompt: string;
  onClose: () => void;
  /** 为 true 时直接内嵌在右栏中渲染，不弹遮罩抽屉。 */
  inline?: boolean;
  /** 点击「开始语音通话」后、申请 LiveKit Token 前的钩子（例如自动保存草稿）。 */
  onBeforeConnect?: () => Promise<void>;
  /** 把本次语音通话一键存为坏案例并进入 4 桶 AI 分诊。 */
  onSaveAsBadCase?: (turns: VoiceTranscriptTurn[]) => Promise<void>;
}

type VoiceTurn = VoiceTranscriptTurn;

const MAX_TURNS = 200; // 防爆：长测试最多保留最近 200 条

const PHASE_LABEL: Record<VoiceSessionState, string> = {
  idle: "未开始",
  connecting: "连接中",
  connected: "已连接",
  error: "连接失败",
  closed: "已结束",
};

/** DataReceived JSON 里认识的角色词 → 转写角色（不认识的按 system 展示）。 */
const ROLE_PATTERN_AI = /ai|agent|bot|assistant/i;
const ROLE_PATTERN_CUSTOMER = /customer|user|caller|supplier|human/i;

export default function LiveVoiceTestDrawer({
  open,
  agentId,
  agentName,
  openingTemplate,
  systemPrompt,
  onClose,
  inline = false,
  onBeforeConnect,
  onSaveAsBadCase,
}: LiveVoiceTestDrawerProps) {
  const [phase, setPhaseState] = useState<VoiceSessionState>("idle");
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [muted, setMuted] = useState(false);
  const [firstAudioLatencyMs, setFirstAudioLatencyMs] = useState<number | null>(null);
  const [turns, setTurns] = useState<VoiceTurn[]>([]);
  const [savingBadCase, setSavingBadCase] = useState(false);

  const phaseRef = useRef<VoiceSessionState>("idle");
  const mutedRef = useRef(false);
  const turnIdRef = useRef(0);
  // 连接代数：teardown() 与每次重新开始都会自增；在途异步步骤完成后对照，
  // 过期的一律丢弃（绝不把上一轮的回调状态复活到新一轮，快开快关也不漏资源）。
  const epochRef = useRef(0);
  const roomRef = useRef<Room | null>(null);
  const micTrackRef = useRef<LocalAudioTrack | null>(null);
  const micMediaTrackRef = useRef<MediaStreamTrack | null>(null);
  const audioCtxRef = useRef<AudioContext | null>(null);
  const analyserSourceRef = useRef<MediaStreamAudioSourceNode | null>(null);
  const rafIdRef = useRef<number | null>(null);
  const meterBarRef = useRef<HTMLDivElement | null>(null);
  const bodyScrollRef = useRef<HTMLDivElement | null>(null);
  const remoteTracksRef = useRef<RemoteAudioTrack[]>([]);
  const connectDoneAtRef = useRef<number | null>(null);
  const firstAudioSeenRef = useRef(false);

  const goPhase = useCallback((event: VoiceSessionEvent): VoiceSessionState => {
    const next = nextVoiceSessionState(phaseRef.current, event);
    phaseRef.current = next;
    setPhaseState(next);
    return next;
  }, []);

  const appendTurn = useCallback(
    (role: VoiceTurn["role"], text: string, opts?: { segmentId?: string; final?: boolean }) => {
      const clean = text.trim();
      if (!clean) return;
      setTurns((prev) =>
        upsertVoiceTurn(
          prev,
          { role, text: clean, segmentId: opts?.segmentId, final: opts?.final },
          () => {
            turnIdRef.current += 1;
            return turnIdRef.current;
          },
          MAX_TURNS,
        ),
      );
    },
    [],
  );

  useEffect(() => {
    const el = bodyScrollRef.current;
    if (el) {
      el.scrollTop = el.scrollHeight;
    }
  }, [turns]);

  /** 唯一清理出口：三个退出路径（关闭/对端断开/卸载）全部汇入这里。 */
  const teardown = useCallback(() => {
    epochRef.current += 1;
    if (rafIdRef.current !== null) {
      cancelAnimationFrame(rafIdRef.current);
      rafIdRef.current = null;
    }
    const source = analyserSourceRef.current;
    analyserSourceRef.current = null;
    if (source) {
      try {
        source.disconnect();
      } catch {
        // 已断开
      }
    }
    const ctx = audioCtxRef.current;
    audioCtxRef.current = null;
    if (ctx && ctx.state !== "closed") {
      void ctx.close().catch(() => {
        // 关闭失败可忽略
      });
    }
    for (const track of remoteTracksRef.current) {
      try {
        track.detach();
      } catch {
        // 已解绑
      }
    }
    remoteTracksRef.current = [];
    // 本地麦克风物理停止（LocalAudioTrack + 底层 MediaStreamTrack 双保险）
    const localTrack = micTrackRef.current;
    micTrackRef.current = null;
    if (localTrack) {
      try {
        localTrack.stop();
      } catch {
        // 已停止
      }
    }
    const mediaTrack = micMediaTrackRef.current;
    micMediaTrackRef.current = null;
    if (mediaTrack && mediaTrack.readyState !== "ended") {
      try {
        mediaTrack.stop();
      } catch {
        // 已停止
      }
    }
    const room = roomRef.current;
    roomRef.current = null;
    if (room) {
      try {
        void room.disconnect().catch(() => {
          // 已断开 / 从未连上
        });
      } catch {
        // 同步抛出（未连接）也吞掉
      }
    }
    connectDoneAtRef.current = null;
    firstAudioSeenRef.current = false;
    if (meterBarRef.current) {
      meterBarRef.current.style.width = "0%";
    }
  }, []);

  const resetUi = useCallback(() => {
    phaseRef.current = "idle";
    mutedRef.current = false;
    setPhaseState("idle");
    setErrorMsg(null);
    setMuted(false);
    setFirstAudioLatencyMs(null);
    setTurns([]);
  }, []);

  // 生命周期：open 打开复位 UI；open 变 false 或卸载都走 teardown。
  useEffect(() => {
    if (!open) {
      teardown();
      return;
    }
    resetUi();
    return () => {
      teardown();
    };
  }, [open, teardown, resetUi]);

  /** 麦克风电平条：AudioContext + AnalyserNode，rAF 循环只写 DOM 不触发重渲染。 */
  const startMeter = useCallback((mediaStreamTrack: MediaStreamTrack) => {
    try {
      const AudioCtor =
        window.AudioContext ??
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AudioCtor) return;
      const ctx = new AudioCtor();
      const source = ctx.createMediaStreamSource(new MediaStream([mediaStreamTrack]));
      const analyser = ctx.createAnalyser();
      analyser.fftSize = 256;
      source.connect(analyser);
      const data = new Uint8Array(analyser.frequencyBinCount);
      audioCtxRef.current = ctx;
      analyserSourceRef.current = source;
      const tick = () => {
        analyser.getByteFrequencyData(data);
        let sum = 0;
        for (let i = 0; i < data.length; i += 1) {
          const v = data[i] / 255;
          sum += v * v;
        }
        const level = Math.min(1, Math.sqrt(sum / data.length) * 3);
        const bar = meterBarRef.current;
        if (bar) bar.style.width = `${Math.round(level * 100)}%`;
        rafIdRef.current = requestAnimationFrame(tick);
      };
      rafIdRef.current = requestAnimationFrame(tick);
      void ctx.resume().catch(() => {
        // 无手势限制失败可忽略
      });
    } catch {
      // 电平条失败不影响通话本身
    }
  }, []);

  /** DataReceived JSON → 转写回合；不认识的形状一律忽略（不发明协议）。 */
  const turnFromDataMessage = useCallback((raw: string): { role: VoiceTurn["role"]; text: string } | null => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(raw);
    } catch {
      return null;
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) return null;
    const record = parsed as Record<string, unknown>;
    const text = [record.text, record.content, record.message].find(
      (v): v is string => typeof v === "string" && v.trim().length > 0,
    );
    if (text === undefined) return null;
    const roleRaw =
      typeof record.role === "string"
        ? record.role
        : typeof record.speaker === "string"
          ? record.speaker
          : typeof record.from === "string"
            ? record.from
            : "";
    let role: VoiceTurn["role"] = "system";
    if (ROLE_PATTERN_AI.test(roleRaw)) role = "ai";
    else if (ROLE_PATTERN_CUSTOMER.test(roleRaw)) role = "customer";
    return { role, text };
  }, []);

  /** TranscriptionReceived 分段 → 转写回合（本地参与者的话算 customer，其余算 ai）。 */
  const handleTranscription = useCallback(
    (segments: unknown, participant: unknown) => {
      if (!Array.isArray(segments)) return;
      const isLocal = participant !== undefined && participant === roomRef.current?.localParticipant;
      for (const segment of segments) {
        if (!segment || typeof segment !== "object") continue;
        const seg = segment as { id?: unknown; text?: unknown; final?: unknown };
        if (typeof seg.text !== "string" || !seg.text.trim()) continue;
        appendTurn(isLocal ? "customer" : "ai", seg.text, {
          segmentId: typeof seg.id === "string" ? seg.id : undefined,
          final: typeof seg.final === "boolean" ? seg.final : undefined,
        });
      }
    },
    [appendTurn],
  );

  const handleStart = useCallback(async () => {
    if (!agentId || phaseRef.current === "connecting" || phaseRef.current === "connected") return;
    setErrorMsg(null);
    setFirstAudioLatencyMs(null);
    setTurns([]);
    setMuted(false);
    mutedRef.current = false;
    teardown(); // 清掉上一代资源并推进 epoch
    const epoch = epochRef.current; // 本轮代号（teardown 之后取，属当前代）
    goPhase("start"); // idle/error/closed → connecting

    // 任一步失败：映射中文提示 → error → 资源清理（epoch 校验在前）。
    const failStep = (err: unknown) => {
      if (epochRef.current !== epoch) return;
      setErrorMsg(mapVoiceConnectError(err));
      goPhase("connect_failed");
      teardown();
    };

    // 0) 如配置了自动保存钩子，先保存左栏最新草稿再编译入房
    if (onBeforeConnect) {
      try {
        await onBeforeConnect();
      } catch (err) {
        failStep(err);
        return;
      }
      if (epochRef.current !== epoch) return;
    }

    // 1) 取令牌（后端编译「已保存」的人设配置，20KB 护栏在路由侧）
    let tokenPayload: { token: string; livekitUrl: string };
    try {
      const resp = await fetch("/api/inquiry-v2/voice/token", {
        method: "POST",
        headers: { "content-type": "application/json" },
        body: JSON.stringify({ agent_id: agentId }),
      });
      const data: unknown = await resp.json().catch(() => null);
      if (!resp.ok) {
        const record = (data && typeof data === "object" ? data : {}) as Record<string, unknown>;
        const code = typeof record.error === "string" ? record.error : "";
        const err = new Error(code || `voice_token_http_${resp.status}`);
        const tagged = err as Error & { status?: number; code?: string };
        tagged.status = resp.status;
        tagged.code = code;
        throw err;
      }
      if (!data || typeof data !== "object") throw new Error("voice_token_bad_payload");
      const record = data as Record<string, unknown>;
      if (typeof record.token !== "string" || typeof record.livekit_url !== "string") {
        throw new Error("voice_token_bad_payload");
      }
      tokenPayload = { token: record.token, livekitUrl: record.livekit_url };
    } catch (err) {
      failStep(err);
      return;
    }
    if (epochRef.current !== epoch) return;

    // 2) 动态加载 SDK（编辑器首包不背 livekit-client）
    let mod: typeof import("livekit-client");
    try {
      mod = await import("livekit-client");
    } catch (err) {
      failStep(err);
      return;
    }
    if (epochRef.current !== epoch) return;

    const { Room, RoomEvent, Track } = mod;
    const room = new Room();
    roomRef.current = room;

    // 事件先挂再连，杜绝早到事件丢失。
    room.on(RoomEvent.TrackSubscribed, (track) => {
      if (epochRef.current !== epoch) return;
      if (track.kind !== Track.Kind.Audio) return;
      const remote = track as RemoteAudioTrack;
      if (!firstAudioSeenRef.current && connectDoneAtRef.current !== null) {
        firstAudioSeenRef.current = true;
        setFirstAudioLatencyMs(Math.max(0, Math.round(Date.now() - connectDoneAtRef.current)));
      }
      try {
        remote.attach(); // 自建隐藏 <audio> 自动播放；teardown 统一 detach
        remoteTracksRef.current.push(remote);
      } catch {
        // attach 失败忽略（不影响转写）
      }
    });

    room.on(RoomEvent.DataReceived, (payload: Uint8Array) => {
      if (epochRef.current !== epoch) return;
      try {
        const turn = turnFromDataMessage(new TextDecoder().decode(payload));
        if (turn) appendTurn(turn.role, turn.text);
      } catch {
        // 非 UTF-8 / 非 JSON：忽略
      }
    });

    room.on(RoomEvent.TranscriptionReceived, (segments: unknown, participant: unknown) => {
      if (epochRef.current !== epoch) return;
      handleTranscription(segments, participant);
    });

    room.on(RoomEvent.Disconnected, () => {
      if (epochRef.current !== epoch) return; // 自己 teardown 触发的断开不作数
      const next = goPhase("remote_closed"); // connecting → error；connected → closed
      if (next === "error") {
        // 接通前对端断开：错误框也要给一句（否则 phase=error 而错误框为空）。
        setErrorMsg(VOICE_ERR_GENERIC);
      }
      appendTurn(
        "system",
        next === "error" ? "连接已断开：对方已结束或连接超时，请重试" : "对方已结束，本次麦克风测试完成",
      );
      teardown();
    });

    // 3) 连房（autoSubscribe：自动订阅远端音轨）
    try {
      await room.connect(tokenPayload.livekitUrl, tokenPayload.token, { autoSubscribe: true });
    } catch (err) {
      failStep(err);
      return;
    }
    if (epochRef.current !== epoch) return;
    connectDoneAtRef.current = Date.now();

    // 4) 开麦（麦克风权限被拒在这里冒 NotAllowedError）
    try {
      await room.localParticipant.setMicrophoneEnabled(true);
    } catch (err) {
      failStep(err);
      return;
    }
    if (epochRef.current !== epoch) return;

    const publication = room.localParticipant.getTrackPublication(Track.Source.Microphone);
    const localTrack = publication?.audioTrack ?? null;
    if (localTrack) {
      micTrackRef.current = localTrack;
      micMediaTrackRef.current = localTrack.mediaStreamTrack;
      startMeter(localTrack.mediaStreamTrack);
    }
    goPhase("connected_ok");
  }, [agentId, goPhase, teardown, turnFromDataMessage, handleTranscription, startMeter, appendTurn, onBeforeConnect]);

  const handleToggleMute = useCallback(async () => {
    const room = roomRef.current;
    if (!room || phaseRef.current !== "connected") return;
    const next = !mutedRef.current;
    try {
      // 已发布轨道上 setMicrophoneEnabled(false) = 静音（轨道保持活跃，电平条归零）
      await room.localParticipant.setMicrophoneEnabled(!next);
      mutedRef.current = next;
      setMuted(next);
    } catch {
      // 静音切换失败不致命，保持原状态
    }
  }, []);

  const handleHangup = useCallback(() => {
    goPhase("hangup"); // connected/connecting → closed
    appendTurn("system", "已挂断，本次麦克风测试结束");
    teardown();
  }, [goPhase, appendTurn, teardown]);

  const handleClose = useCallback(() => {
    teardown(); // 先清资源再交回父层（父层翻 open 或卸载都安全）
    onClose();
  }, [teardown, onClose]);

  const hasCustomerTurns = turns.some((t) => t.role === "customer" && t.text.trim().length > 0);

  const handleSaveBadCaseClick = useCallback(async () => {
    if (!onSaveAsBadCase || !hasCustomerTurns || savingBadCase) return;
    setSavingBadCase(true);
    setErrorMsg(null);
    try {
      teardown();
      await onSaveAsBadCase(turns);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "保存坏案例失败");
    } finally {
      setSavingBadCase(false);
    }
  }, [hasCustomerTurns, onSaveAsBadCase, savingBadCase, teardown, turns]);

  if (!open) return null;

  const canStart = Boolean(agentId) && (phase === "idle" || phase === "error" || phase === "closed");
  const openingPreview = openingTemplate.trim().slice(0, 60);
  const openingSuffix = openingTemplate.trim().length > 60 ? "…" : "";

  const panelContent = (
    <div className={inline ? styles.inlinePanel : styles.drawerPanel}>
      <div className={styles.drawerHeader}>
        <div className={styles.headerMain}>
          <strong className={styles.headerTitle}>
            {inline ? "语音对话测试" : "麦克风实时测试"} · {agentName || "未命名智能体"}
          </strong>
          <span className={styles.acousticBadge}>
            {inline
              ? "LiveKit 全双工 · Qwen ASR 实时字幕 · MiniMax speech-2.8-hd（南方小哥）"
              : "真机同款声学参数 (phone-balanced) · 不拨号不扣费"}
          </span>
        </div>
        {inline && onSaveAsBadCase && (
        <div className={styles.drawerFooter}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: 12, color: "var(--pv-ink-muted)" }}>
              发现答得机械或抢话？一键存为坏案例进入 4 桶 AI 分诊
            </span>
            <button
              type="button"
              className={styles.startBtn}
              disabled={!hasCustomerTurns || savingBadCase}
              onClick={() => void handleSaveBadCaseClick()}
            >
              {savingBadCase ? "保存并诊断中..." : "存为坏案例并 AI 诊断 →"}
            </button>
          </div>
        </div>
      )}

      {!inline && (
          <button type="button" className={styles.closeBtn} onClick={handleClose}>
            关闭
          </button>
        )}
      </div>

      <div className={styles.noticeBar}>
        {onBeforeConnect
          ? "点击「开始语音通话」会自动保存左栏最新开场白与提示词并接通 LiveKit，直接开口说话即可像真机打电话一样实时对话（不拨号、不扣费）。"
          : "本抽屉连接的是「已保存」的智能体配置（服务器端编译）；编辑器里尚未保存的开场白 / 提示词修改不会参与本次测试，请先点「保存」。"}
      </div>

      <div className={styles.controlBar}>
        <button
          type="button"
          className={styles.startBtn}
          disabled={!canStart}
          onClick={() => void handleStart()}
        >
          {phase === "connecting" ? "连接中..." : inline ? "开始语音通话" : "开始语音测试"}
        </button>
        <button
          type="button"
          className={styles.muteBtn}
          disabled={phase !== "connected"}
          onClick={() => void handleToggleMute()}
        >
          {muted ? "取消静音" : "静音"}
        </button>
        <button
          type="button"
          className={styles.hangupBtn}
          disabled={phase !== "connected" && phase !== "connecting"}
          onClick={handleHangup}
        >
          挂断结束
        </button>
        <span className={`${styles.stateChip} ${styles[phase]}`}>{PHASE_LABEL[phase]}</span>
        <span className={styles.latencyLabel}>
          首包音频延迟：{firstAudioLatencyMs === null ? "—" : `${firstAudioLatencyMs} ms`}
        </span>
      </div>

      <div className={styles.meterRow}>
        <span className={styles.meterLabel}>语音音量</span>
        <div className={styles.meterTrack}>
          <div ref={meterBarRef} className={styles.meterBar} />
        </div>
      </div>

      {errorMsg && (
        <div className={styles.errorBox} role="alert">
          {errorMsg}
        </div>
      )}

      <div ref={bodyScrollRef} className={styles.drawerBody}>
        {turns.length === 0 ? (
          <div className={styles.waitingHint}>
            {phase === "connected"
              ? "通话中，请直接开口说话…（实时 ASR 识别文字，支持随时打断）"
              : inline
                ? "点击「开始语音通话」后直接开口说话，AI 将以 speech-2.8-hd（南方小哥）实时语音回复"
                : "点「开始语音测试」后将连接真机同款 LiveKit 语音 Agent"}
          </div>
        ) : (
          turns.map((turn) => (
            <div
              key={turn.id}
              className={
                turn.role === "customer"
                  ? styles.bubbleCustomer
                  : turn.role === "system"
                    ? styles.bubbleSystem
                    : styles.bubbleAi
              }
            >
              {turn.text}
            </div>
          ))
        )}
      </div>

      {inline && onSaveAsBadCase && (
        <div className={styles.drawerFooter}>
          <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 8, flexWrap: "wrap" }}>
            <span style={{ fontSize: 12, color: "var(--pv-ink-muted)" }}>
              发现答得机械或抢话？一键存为坏案例进入 4 桶 AI 分诊
            </span>
            <button
              type="button"
              className={styles.startBtn}
              disabled={!hasCustomerTurns || savingBadCase}
              onClick={() => void handleSaveBadCaseClick()}
            >
              {savingBadCase ? "保存并诊断中..." : "存为坏案例并 AI 诊断 →"}
            </button>
          </div>
        </div>
      )}

      {!inline && (
        <div className={styles.drawerFooter}>
          <details className={styles.draftBox}>
            <summary className={styles.draftSummary}>编辑器草稿对照（仅显示，不参与本次测试）</summary>
            <div className={styles.draftLine}>
              开场白（{openingTemplate.length} 字）：
              {openingPreview ? `${openingPreview}${openingSuffix}` : "（空）"}
            </div>
            <div className={styles.draftLine}>提示词：{systemPrompt.length} 字</div>
          </details>
        </div>
      )}
    </div>
  );

  if (inline) {
    return panelContent;
  }

  return (
    <div className={styles.drawerBackdrop} role="dialog" aria-modal="true" aria-label="麦克风实时测试抽屉">
      {panelContent}
    </div>
  );
}
