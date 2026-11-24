// 问题大纲：schema 归一化、指令拼接、进度解析。与业务模板解耦，所有通话模板共用。

export type OutlineQuestion = { id: string; goal: string; ask_variants: string[]; followup: string };
export type QuestionOutline = { questions: OutlineQuestion[]; wrapup: string };
export type OutlineStatus = "answered" | "partial" | "pending" | "skipped";
export type OutlineProgress = { id: string; goal: string; status: OutlineStatus; evidence: string };

// Providers drift despite the schema instruction; normalize hard, drop noise.
export function normalizeOutline(raw: unknown): QuestionOutline {
  const p = raw as { questions?: unknown; wrapup?: unknown };
  // 模型偶尔输出 9+ 题：裁剪保留前 8 题（降级优于整份失败）；少于 4 题信息
  // 不足，仍然抛错走 fallback 固定清单。
  if (!p || !Array.isArray(p.questions) || p.questions.length < 4)
    throw Error("大纲问题数量无效（需 4–8 个）");
  const seen = new Set<string>();
  const questions = p.questions.slice(0, 8).map((q, i) => {
    const o = q as { id?: unknown; goal?: unknown; ask_variants?: unknown; followup?: unknown };
    if (!o || typeof o.goal !== "string" || !o.goal.trim()) throw Error("大纲问题缺少目标");
    const asks = (Array.isArray(o.ask_variants) ? o.ask_variants : [])
      .filter((v): v is string => typeof v === "string" && v.trim() !== "")
      .map((v) => v.trim().slice(0, 80));
    if (!asks.length) throw Error("大纲问题缺少问法");
    const rawId = typeof o.id === "string" ? o.id.trim().slice(0, 8) : "";
    const id = rawId && !seen.has(rawId) ? rawId : "Q" + (i + 1);
    seen.add(id);
    return {
      id,
      goal: o.goal.trim().slice(0, 80),
      ask_variants: asks.slice(0, 3),
      followup:
        typeof o.followup === "string" && o.followup.trim() && o.followup.trim() !== "无"
          ? o.followup.trim().slice(0, 80)
          : "",
    };
  });
  return {
    questions,
    wrapup: typeof p.wrapup === "string" && p.wrapup.trim() ? p.wrapup.trim().slice(0, 200) : "",
  };
}

export function outlineInstructions(outline: QuestionOutline) {
  const lines = outline.questions.map((q) => {
    const asks = q.ask_variants.map((a) => `「${a}」`).join(" 或 ");
    const follow = q.followup ? `；对方答得含糊就追一句：${q.followup}` : "";
    return `${q.id}. 目标：${q.goal}。参考问法：${asks}${follow}`;
  });
  return `【本通电话的问题大纲（最高优先级，覆盖上方固定清单）】
这份大纲按本次通话要点动态生成。按顺序推进，问法自然变化不照念；对方提前回答了后面的问题就跳过那题；对方主动给出重要信息时先接住、归类到对应问题，再自然回到未完成的题。禁止念出题号或「大纲」二字。
${lines.join("\n")}
${outline.wrapup ? `收尾复述覆盖点：${outline.wrapup}。` : "收尾复述覆盖全部已得到答复的要点。"}收尾前若有未完成的题且时间允许，自然补问一句；对方拒答记待补，不无限追问。`;
}

// 编排层 snapshot() 的行格式：`S3[answered]: 抓取范围 已得:1600×1600`
const SNAPSHOT_LINE = /^([A-Za-z]\d+)\[(answered|partial|pending|skipped)\]:\s*(.*?)(?:\s+已得:(.*))?$/;

export function parseOutlineProgress(snapshot: string | null | undefined): OutlineProgress[] {
  if (!snapshot) return [];
  const out: OutlineProgress[] = [];
  for (const line of snapshot.split("\n")) {
    const m = SNAPSHOT_LINE.exec(line.trim());
    if (m) out.push({ id: m[1], status: m[2] as OutlineStatus, goal: m[3].trim(), evidence: (m[4] || "").trim() });
  }
  return out;
}

// 编排层 flow.updated 之前没有进度快照：整张大纲按 pending 展示
export function pendingProgress(outline?: QuestionOutline | null): OutlineProgress[] {
  return (outline?.questions || []).map((q) => ({ id: q.id, goal: q.goal, status: "pending" as const, evidence: "" }));
}
