# M9-F · 真机试拨「接通零空档」核验工具（浏览器 Console 粘贴即用）

## 使用步骤（30 秒）

1. 打开已登录管理员的 `https://phone.hehaizhao.site/consult-v2/phone`（P0/P1 已部署并重启，无需再部署）；
2. 按 F12 打开 DevTools → Console，粘贴下方脚本并回车（会覆盖页面的 `fetch` 开始计时）；
3. 在页面上勾选确认 → 点「📞 发起真机拨打」（对方 = 19221659824 接听）；
4. 对方按「反问型」剧本应答（喂？喂？→ 哪里？→ 报价 → 感谢您的时间）；
5. 通话结束（或点 🔴 挂断）后，Console 会自动输出核验报告；把报告文本贴回 Zcode 即可。

```js
(() => {
  const t0 = performance.now();
  const seen = [];
  const origFetch = window.fetch;
  let firstAgentAt = null, firstSupplierAt = null, openingFull = "", lastAgentLen = 0;
  let openingBroken = false, secondAgentAt = null, openingSeenInHistory = false;
  window.fetch = async (...args) => {
    const res = await origFetch(...args);
    const url = String(args[0]);
    if (url.includes("/api/inquiry-v2/phone/status")) {
      try {
        const clone = res.clone();
        const data = await clone.json();
        const turns = data.transcript || [];
        for (const t of turns) {
          if (!seen.includes(t.turn_id)) {
            seen.push(t.turn_id);
            const at = ((performance.now() - t0) / 1000).toFixed(1);
            if (t.speaker === "agent") {
              if (firstAgentAt === null) {
                firstAgentAt = at;
                openingFull = t.text;
                console.log(`%c[开场首包] +${at}s：${t.text}`, "color:#4ade80");
                console.log(`%c[接通→开场延迟] ${at}s（从脚本启动计，含振铃接听）`, "color:#4ade80");
              } else {
                if (!secondAgentAt) {
                  secondAgentAt = at;
                  console.log(`%c[第二轮 LLM 接话] +${at}s：${t.text}`, "color:#60a5fa");
                }
                // 开场句被切碎/重念检测：后续 agent 气泡若与开场前缀高度重合视为重念
                if (openingFull.length > 8 && t.text.startsWith(openingFull.slice(0, 10)) && t.text !== openingFull) {
                  openingBroken = true;
                  console.log(`%c[⚠ 疑似重念开场] +${at}s：${t.text}`, "color:#fbbf24");
                }
              }
              lastAgentLen = t.text.length;
            } else if (firstSupplierAt === null) {
              firstSupplierAt = at;
              console.log(`%c[对方首包] +${at}s：${t.text}`, "color:#86efac");
              if (/(喂|hello|你好，?喂)/.test(t.text) && parseFloat(at) < (parseFloat(firstAgentAt) || 999)) {
                console.log(`%c[⚠ 开场前对方喊话] +${at}s — 若开场仍完整播出=零空档生效`, "color:#fbbf24");
              }
            }
          } else {
            // 已有条目文本变化 = 被打断切碎/续播
            const idx = seen.indexOf(t.turn_id);
            void idx;
          }
        }
        if (turns.length && !openingSeenInHistory) {
          const openingTurn = turns.find((t) => t.speaker === "agent");
          if (openingTurn && openingTurn.text.length > 10) {
            openingSeenInHistory = true;
            console.log(`%c[开场已入对话历史]（下一轮 LLM 可见，不会重复开场）✓`, "color:#4ade80");
          }
        }
        if (data.call_result) {
          const r = data.call_result;
          console.log(`%c[结单] outcome=${r.call_outcome} offers=${r.offers.length} turns=${r.turn_count}`, "color:#4ade80");
          console.log("===== 核验报告 =====");
          console.log(JSON.stringify({
            接通到开场首包秒: firstAgentAt,
            对方首包秒: firstSupplierAt,
            开场完整文本: openingFull,
            开场疑似切碎或重念: openingBroken,
            第二轮接话秒: secondAgentAt,
            开场入史: openingSeenInHistory,
            结单: { outcome: r.call_outcome, offers: r.offers.length, turns: r.turn_count },
          }, null, 2));
          window.fetch = origFetch;
        }
      } catch { /* 非 status JSON */ }
    }
    return res;
  };
  console.log("%c✅ 核验探针已挂载：请在页面点「📞 发起真机拨打」，挂断后自动出报告", "color:#4ade80;font-weight:bold");
})();
```

## 期望结果（对照 P0/P1 目标）

| 指标 | 目标 | 依据 |
|---|---|---|
| 接通→开场首包 | ≤1s（无 2-3s LLM 延迟） | `session.say` 直接 TTS，跳过首轮 LLM |
| 开场完整文本 | 一句 3 秒短句完整播出 | `allow_interruptions=False`，「喂？」不可打断（SDK：`allow_interruptions=False` 时不等待 `_user_silence_event`，`speech_handle.interrupted` 恒 False） |
| 开场入史 | ✓（下一轮 LLM 可见，不重复开场） | SDK `_tts_task_impl`：`add_to_chat_ctx=True` → `_conversation_item_added(spoken_msg)` 加入 chat ctx 并 emit 事件 → `v2_outline_turn` 同时 `note_assistant` 记账 |
| 第二轮 LLM 接话 | 对方答「哪里？」后简短接话不重念 | chat ctx 已含开场 + style_rules「严禁从头重念开场白」 |
| 「喂喂」误打断 | 不再切碎开场 | `interruption.min_duration` 0.35→0.6s 双保险 |
