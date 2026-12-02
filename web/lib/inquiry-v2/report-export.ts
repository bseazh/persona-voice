/**
 * M8.5 · 询价结果导出与摘要格式化（纯函数，web/tests 离线覆盖）。
 *
 * buildInquiryReportMarkdown — 完整询价报告 .md（需求 + 60/40 比价 + 隐性条款 + 结论）
 * buildTranscriptMarkdown    — 逐字稿 .md（汇总或单通）
 * buildSummaryText           — 一键复制的纯文本摘要
 * downloadTextFile           — 浏览器下载（仅客户端调用）
 */
import type {
  CallResultView,
  CompareOut,
  FeedbackSuggestionView,
  IntakeResultView,
} from "./types";

const OUTCOME_LABEL: Record<string, string> = {
  completed: "已完成",
  pending_callback: "待回电",
  pending_written_quote: "待书面报价",
  not_matched: "不匹配",
  contact_only: "仅留联系方式",
};

const HANGUP_LABEL: Record<string, string> = {
  normal_completion: "正常完成",
  supplier_not_matched: "业务不匹配",
  supplier_rejected: "明确拒绝",
  wrong_number: "错号",
  time_limit_reached: "时长到限",
  no_answer: "未接",
  voicemail: "语音信箱",
  user_stopped: "用户停止",
  technical_error: "技术异常",
  completed: "正常完成",
};

export function buildInquiryReportMarkdown(input: {
  request: string;
  intake?: IntakeResultView | null;
  compareOut?: CompareOut | null;
  feedbackSuggestions?: FeedbackSuggestionView[];
  results: CallResultView[];
  generatedAt?: string;
}): string {
  const { request, intake, compareOut, feedbackSuggestions = [], results, generatedAt } = input;
  const lines: string[] = [];
  lines.push(`# 询价完整报告${generatedAt ? `（${generatedAt}）` : ""}`);
  lines.push("");
  lines.push("## 一、需求原文与目标");
  lines.push("");
  lines.push(`> ${request.trim() || "（空）"}`);
  lines.push("");
  if (intake?.spec) {
    lines.push(`- 任务编号：${intake.spec.task_id} · 版本 v${intake.spec.task_revision}`);
    for (const subj of intake.spec.subjects) {
      const req = Object.entries(subj.requirements || {})
        .map(([k, v]) => `${k}:${v}`)
        .join("，");
      lines.push(`- 标的：${subj.label}${req ? `（${req}）` : ""}`);
    }
    lines.push(`- 目标字段 ${intake.spec.target_fields.length} 项：${intake.spec.target_fields.map((f) => f.label).join("、")}`);
  }
  lines.push("");

  lines.push("## 二、60/40 证据比价表");
  lines.push("");
  const ranked = compareOut?.ranked_rows ?? [];
  if (ranked.length) {
    lines.push("| 排名 | 供应商 | 标的 | 租期 | 总分 | 合计 | 押金 | 原话证据 |");
    lines.push("|---|---|---|---|---|---|---|---|");
    ranked.forEach((row, idx) => {
      const evidence = (row.evidence_quotes ?? []).join(" / ").replace(/\|/g, "/");
      lines.push(
        `| ${idx + 1} | ${row.supplier_name} | ${row.subject_label} | ${row.term_months ?? "-"}个月 | ${row.score ?? "-"} | ${row.total_cost ?? "-"} | ${row.refundable_deposit ?? "-"} | ${evidence} |`,
      );
    });
    lines.push("");
    if (compareOut?.markdown) {
      lines.push("### 官方比价明细（引擎渲染）");
      lines.push("");
      lines.push("```text");
      lines.push(compareOut.markdown);
      lines.push("```");
      lines.push("");
    }
  } else {
    lines.push("- 暂无比价行（尚无完成通话）");
    lines.push("");
  }

  lines.push("## 三、隐性条款 / 风险提示");
  lines.push("");
  const followups = results.filter((r) => r.followup_required);
  if (followups.length || feedbackSuggestions.length) {
    for (const r of followups) {
      lines.push(`- ${r.supplier_name}：${r.followup_reason || "有待跟进事项"}`);
    }
    for (const s of feedbackSuggestions) {
      lines.push(`- 跨通话建议（${s.action_type}）：${s.title} —— ${s.reason}`);
    }
  } else {
    lines.push("- 本轮未发现待跟进隐性条款");
  }
  lines.push("");

  lines.push("## 四、通话结果与结论建议");
  lines.push("");
  for (const r of results) {
    const outcome = OUTCOME_LABEL[r.call_outcome ?? "completed"];
    lines.push(
      `- ${r.supplier_name}：${outcome} · ${r.business_match === "matched" ? "匹配" : "不匹配"} · ${HANGUP_LABEL[r.hangup_reason] ?? r.hangup_reason} · ${r.turn_count} 轮 · ${r.offers.length} 条报价`,
    );
    if (r.call_outcome === "pending_callback" && r.callback_time) {
      lines.push(`  - 约定回电时间：${r.callback_time}`);
    }
    if (r.sales_contact) {
      lines.push(`  - 销售联系方式：${r.sales_contact}`);
    }
  }
  if (ranked.length) {
    lines.push("");
    lines.push(
      `**建议结论**：优先联系排名前 2 的供应商（${ranked.slice(0, 2).map((r) => r.supplier_name).join("、")}），确认押金/运费与到付条款后进入合同环节。`,
    );
  } else {
    lines.push("");
    lines.push("**建议结论**：本轮尚无可比价报价，建议重拨或扩大供应商名单。");
  }
  lines.push("");
  return lines.join("\n");
}

export function buildTranscriptMarkdown(results: CallResultView[], title?: string): string {
  const lines: string[] = [];
  lines.push(`# 通话逐字稿${title ? ` · ${title}` : ""}`);
  lines.push("");
  for (const r of results) {
    lines.push(`## ${r.supplier_name}（${HANGUP_LABEL[r.hangup_reason] ?? r.hangup_reason} · ${r.turn_count} 轮）`);
    lines.push("");
    if (r.transcript.length) {
      for (const t of r.transcript) {
        lines.push(`- **${t.speaker === "supplier" ? "客服" : "我方AI"}**：${t.text}`);
      }
    } else {
      lines.push("- （无逐字稿）");
    }
    lines.push("");
  }
  return lines.join("\n");
}

export function buildSummaryText(input: {
  request: string;
  compareOut?: CompareOut | null;
  results: CallResultView[];
  docxUrl?: string | null;
}): string {
  const ranked = input.compareOut?.ranked_rows ?? [];
  const top = ranked.slice(0, 3).map((r, i) => `${i + 1}. ${r.supplier_name} · ${r.subject_label} · 总分${r.score} · ${r.total_cost ?? "-"}元`);
  const lines = [
    `【询价摘要】${input.request.trim().slice(0, 60)}`,
    `完成 ${input.results.length} 通通话，获取 ${input.results.reduce((n, r) => n + r.offers.length, 0)} 条报价。`,
    top.length ? `Top 比价（60/40 加权）：\n${top.join("\n")}` : "暂无有效报价行。",
    input.docxUrl ? `飞书纪要：${input.docxUrl}` : "",
  ];
  return lines.filter(Boolean).join("\n");
}

export function downloadTextFile(filename: string, content: string): void {
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}
