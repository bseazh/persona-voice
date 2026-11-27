// 询价工作台六个步骤共用的类型。页面顺序即业务顺序：填任务 → 解析字段 → 问题清单 → 拨打 → 任务池 → 逐字稿与回传。
import type { CallTemplate, TaskCard } from "@/lib/templates";
import type { QuestionOutline } from "@/lib/outline";

export type Page = "fill" | "fields" | "outline" | "call" | "pool" | "report";
export type Mode = "phone" | "voice" | "text";
export type Route = "pipeline-minimax" | "qwen-realtime";

export type DialPayload = {
  mode: Mode;
  template: string;
  task: TaskCard;
  outline?: QuestionOutline;
  title: string;
  number: string;
  voiceRoute: Route;
};

/** 一条任务从「粘贴」到「可以拨打」的全部中间状态；放在工作台顶层，三步之间来回切不丢。 */
export type Draft = {
  templateId: string;
  text: string;
  task: TaskCard | null;
  outline: QuestionOutline | null;
  /** 清单生成后又改了任务卡：清单可能要按新字段重新生成 */
  outlineStale: boolean;
  /** 手工改过的字段：界面据此区分「识别到的」和「人填的」 */
  touched: string[];
};

export type SessionSummary = {
  id: string;
  title: string;
  status: string;
  mode: string;
  voice_route?: string;
  created_at: string;
  ended_at?: string | null;
  report_status: string;
  duration_ms: number | null;
  template_id: string;
  kind: string;
  persona?: string;
  company: string;
  category: string;
  contact?: string;
  phone_masked?: string;
  quantity?: string;
  result: string;
  lead_type: string;
  wechat?: string;
  quote_stage?: string;
  written_quote?: boolean;
  archive?: { at: string; dir: string } | null;
  feishu?: { at: string; task_record_id?: string; call_record_id?: string } | null;
};

export type CallTemplateLike = CallTemplate;
