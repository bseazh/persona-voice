/**
 * Shared view types between the consult-v2 workbench UI and the python_bridge driver.
 * These mirror (a subset of) services/inquiry/schemas — the M0 contract stays read-only
 * for the workbench domain; every payload is re-validated inside driver.py.
 */

export interface ClarificationQuestion {
  field: string;
  question: string;
  default_value: string;
  selection_mode?: "single" | "multi";
  options?: string[];
  allow_custom?: boolean;
}

export interface IntakeRoundView {
  user_text: string;
  parser_source: "offline" | "llm";
  resolved_fields: string[];
}

export interface SubjectView {
  id: string;
  label: string;
  requirements: Record<string, unknown>;
}

export interface FieldSpecView {
  id: string;
  label: string;
  scope: string;
  priority: string;
  order: number;
  depends_on?: string[];
  value_type?: string;
  unit?: string | null;
  completion_hint?: string;
  question_hint?: string;
}

export interface ExecutionLimitsView {
  max_suppliers: number;
  max_attempts_per_supplier: number;
  max_call_seconds: number;
  closing_buffer_seconds: number;
  approval_required: boolean;
}

export interface IntakeSpecView {
  schema_version: string;
  task_id: string;
  task_revision: number;
  profile_id: string;
  objective: string;
  transaction_type: string;
  subjects: SubjectView[];
  constraints: Record<string, unknown>;
  target_fields: FieldSpecView[];
  execution_limits: ExecutionLimitsView;
  // Internal scoring/budget stay inside the engine; the workbench never renders them.
  internal_scoring?: Record<string, number>;
  internal_budget?: Record<string, unknown> | null;
}

export interface IntakeResultView {
  spec: IntakeSpecView;
  clarification_questions: ClarificationQuestion[];
  captured_constraints: Record<string, unknown>;
  parser_source: "offline" | "llm";
  rounds: IntakeRoundView[];
}

export interface SupplierRefView {
  supplier_id: string;
  name: string;
  phone: string;
  source_url?: string | null;
  notes?: string | null;
}

export interface GuardrailsView {
  allow_order_commitment: boolean;
  allow_payment_commitment: boolean;
  allow_budget_disclosure: boolean;
  allow_alternative_offers: boolean;
  confirm_critical_numbers: boolean;
  max_duration_seconds: number;
  closing_buffer_seconds: number;
}

export interface CallTaskView {
  call_task_id: string;
  parent_task_id: string;
  task_revision?: number;
  objective: string;
  buyer_identity: string;
  supplier: SupplierRefView;
  guardrails: GuardrailsView;
  subjects: SubjectView[];
  target_fields: FieldSpecView[];
  buyer_facts?: BuyerFactsView | null;
  prompt_config?: PromptConfigView | null;
  /** M9-G: "quick_screen" = 30 秒初筛 + 导流微信（只问租不租 + 月租区间 + 加微信）。 */
  call_mode?: "full" | "quick_screen";
}

export type CallModeValue = "full" | "quick_screen";

export interface OfferQuoteView {
  offer_id: string;
  is_alternative: boolean;
  subject_label: string;
  term_months: number | null;
  monthly_rent: number | null;
  total_tax_included: number | null;
  mandatory_extra_fees: number;
  refundable_deposit: number | null;
  tax_included: boolean | null;
  stock_status: string | null;
  lead_time_days: number | null;
  after_sales: string | null;
  evidence_quotes: string[];
}

export type CallOutcomeValue =
  | "completed"
  | "pending_callback"
  | "pending_written_quote"
  | "not_matched"
  | "contact_only";

export interface BuyerFactsView {
  quantity?: string;
  rental_plan?: string;
  need_by?: string;
  usage?: string;
  spec_floor?: string;
  delivery_invoice?: string;
  notes?: string | null;
}

export interface PromptQuestionItemView {
  id: string;
  label: string;
  enabled: boolean;
  hint: string;
}

export interface PromptConfigView {
  opening_template: string;
  style_rules: string[];
  contingency_rules: string[];
  question_items: PromptQuestionItemView[];
  decision_mode: "llm_driven" | "strict_selector";
}

export interface CallResultView {
  call_task_id: string;
  parent_task_id: string;
  supplier_id: string;
  supplier_name: string;
  channel: "l1_text" | "l2_web_voice" | "l3_sip_phone";
  business_match: "matched" | "not_matched" | "unknown";
  hangup_reason: string;
  call_mode?: CallModeValue;
  call_outcome?: CallOutcomeValue;
  callback_time?: string | null;
  sales_contact?: string | null;
  referral?: string | null;
  duration_seconds: number;
  turn_count: number;
  offers: OfferQuoteView[];
  followup_required: boolean;
  followup_reason?: string | null;
  contact_person?: string | null;
  reply_channel?: string | null;
  transcript: { turn_id: number; speaker: "agent" | "supplier"; text: string }[];
}

export type GoalStatusValue =
  | "pending"
  | "partial"
  | "answered"
  | "deferred"
  | "not_applicable"
  | "declined";

export interface GoalItemView {
  key: string;
  offer_id: string;
  field_id: string;
  label: string;
  status: GoalStatusValue;
  priority: string;
  value: unknown;
  unit: string | null;
  missing_detail: string | null;
  dimension_key: string | null;
  is_alternative: boolean;
  is_dynamic?: boolean;
  ask_count: number;
}

export interface GoalStateView {
  supplier_id: string;
  supplier_name: string;
  business_match: string;
  hangup_reason: string;
  duration_seconds: number;
  turn_count: number;
  progress: { done: number; total: number };
  goals: GoalItemView[];
  offer_labels: Record<string, string>;
  alternative_offer_ids: string[];
  contact_person?: string | null;
  reply_channel?: string | null;
  followup_required: boolean;
  followup_reason?: string | null;
}

export interface RankedRowView {
  group_key: string;
  offer_id: string;
  subject_label: string;
  term_months: number | null;
  supplier_id: string;
  supplier_name: string;
  is_alternative: boolean;
  stock_status: string;
  monthly_rent: number | null;
  total_cost: number | null;
  refundable_deposit: number | null;
  lead_time_days: number | null;
  score: number | null;
  status_label: string;
  reason: string;
  evidence_quotes: string[];
}

export type DriverOk<T> = {
  ok: true;
} & T;

export type IntakeOut = DriverOk<{
  result: IntakeResultView;
  mode_requested: string;
  mode_effective: string;
  matched_profile?: string | null;
  degraded_reason?: string;
}>;
export type ClarifyOut = DriverOk<{ result: IntakeResultView }>;
export type PlanOut = DriverOk<{ call_tasks: CallTaskView[] }>;
export type RunOut = DriverOk<{
  results: CallResultView[];
  goal_states: GoalStateView[];
  ranked_rows: RankedRowView[];
  markdown: string;
  weights: { price_weight: number; delivery_weight: number };
}>;

// ---------------------------------------------------------------------------
// M4-T4.3 additions: discovery, live session bridge, compare, Feishu publish.
// ---------------------------------------------------------------------------

export interface DiscoveredCandidateView {
  supplier_id: string;
  name: string;
  phone: string;
  source_url?: string | null;
  notes?: string | null;
  status: string;
}

export type DiscoverOut = DriverOk<{
  keywords: string[];
  source: "discovery_pipeline" | "seed_fallback";
  candidates: DiscoveredCandidateView[];
  ledger?: Record<string, unknown>;
  discovery_error?: string;
}>;

export type SupplierScriptOut = DriverOk<{
  supplier_id: string;
  scripted: boolean;
  lines: string[];
}>;

/** The JSON session state is opaque to the UI: it is passed back verbatim each turn. */
export type LiveSessionStateJson = Record<string, unknown>;

export interface LiveDirectiveView {
  action: string;
  tier: string;
}

export interface LiveGoalStateView {
  business_match: string | null;
  progress: { done: number; total: number };
  alternative_offer_ids: string[];
  focus_goal: { offer_id: string; field_id: string; label: string } | null;
  directive_action: string;
}

export type SessionStartOut = DriverOk<{
  call_task: CallTaskView;
  state: LiveSessionStateJson;
  opening_text: string;
  directive: LiveDirectiveView;
  goal_state: LiveGoalStateView;
}>;

export type SessionTurnOut = DriverOk<{
  state: LiveSessionStateJson;
  agent_reply: string;
  directive: LiveDirectiveView;
  goal_state: LiveGoalStateView;
  hangup_reason: string | null;
  can_finish: boolean;
  guardrails_triggered: boolean;
  extract_latency_ms: number | null;
  llm_latency_ms: number | null;
}>;

export interface VoiceLatencyView {
  asr?: number | null;
  llm?: number | null;
  extract?: number | null;
  tts?: number | null;
}

export type SessionVoiceTurnOut = DriverOk<{
  state: LiveSessionStateJson;
  transcript_text: string;
  raw_asr_text: string;
  hotword_fixes: { pattern: string; replacement: string }[];
  agent_reply: string;
  audio_base64: string | null;
  audio_mime: string | null;
  tts_provider: string | null;
  goal_state: LiveGoalStateView;
  hangup_reason: string | null;
  can_finish: boolean;
  guardrails_triggered: boolean;
  latency_ms: VoiceLatencyView;
}>;

export type SessionFinishOut = DriverOk<{
  call_result: CallResultView;
  goal_state: LiveGoalStateView;
}>;

export type CompareOut = DriverOk<{
  ranked_rows: RankedRowView[];
  markdown: string;
  weights: { price_weight: number; delivery_weight: number };
}>;

export interface PublishResultView {
  ok: boolean;
  mode: string;
  message: string;
  tasks_written: number;
  calls_written: number;
  wiki_url?: string | null;
  followup_items?: { supplier: string; item: string }[];
  records?: Record<string, unknown>;
  /** M8.5 双写：飞书云文档纪要结果（成功带 url，降级带 message 与本地路径）。 */
  docx?: { ok: boolean; url?: string | null; document_id?: string | null; message?: string; skipped?: boolean };
  memo_markdown?: string | null;
  memo_path?: string | null;
}

export type PublishFeishuOut = DriverOk<{ publish: PublishResultView }>;

/** Per-goal six-status row reconstructed client-side from state.ledger.goals. */
export interface LedgerGoalView {
  key: string;
  offer_id: string;
  field_id: string;
  label: string;
  status: GoalStatusValue;
  value?: unknown;
  unit?: string | null;
  missing_detail?: string | null;
  is_alternative?: boolean;
  is_dynamic?: boolean;
  ask_count?: number;
}

// ---------------------------------------------------------------------------
// M7-T7.3 additions: SQLite Checkpointer tasks, sessions, feedback advisor.
// ---------------------------------------------------------------------------

export interface EditedFieldsPatch {
  add?: Array<{
    id?: string;
    label: string;
    scope?: string;
    priority?: string;
    question_hint?: string;
    completion_hint?: string;
  }>;
  remove?: string[];
  update?: Array<{
    id: string;
    label?: string;
    priority?: string;
  }>;
}

export interface TaskSummaryView {
  task_id: string;
  title: string;
  profile_id: string;
  revision: number;
  updated_at: string;
  session_count: number;
}

export interface TaskRevisionView {
  id: number;
  task_id: string;
  revision: number;
  change_summary: string;
  created_at: string;
}

export interface SupplierSessionRecordView {
  session_id: string;
  task_id: string;
  supplier_id: string;
  status: string;
  state: LiveSessionStateJson | null;
  result: CallResultView | null;
  updated_at: string;
}

export interface TaskDetailView {
  task_id: string;
  title: string;
  profile_id: string;
  revision: number;
  spec: IntakeSpecView;
  updated_at: string;
  revisions: TaskRevisionView[];
}

export type TasksListOut = DriverOk<{
  tasks: TaskSummaryView[];
}>;

/** FR-014 · 服务端任务队列：下一家待拨打的供应商（task-queue-next 桥命令输出）。 */
export type QueueNextItemView = {
  session_id: string;
  task_id: string;
  supplier_id: string;
  supplier_name?: string;
  status: string;
  updated_at?: string;
};
export type QueueNextOut = DriverOk<{
  found: boolean;
  source?: "db" | "roster";
  reason?: string;
  queue_item?: QueueNextItemView | null;
}>;

export type TaskSaveOut = DriverOk<{
  task?: Omit<TaskDetailView, "revisions">;
  session?: SupplierSessionRecordView;
}>;

export type TaskDetailOut = DriverOk<{
  found: boolean;
  task?: TaskDetailView;
  sessions?: SupplierSessionRecordView[];
  revisions?: TaskRevisionView[];
}>;

export interface FeedbackSuggestionView {
  id: string;
  title: string;
  reason: string;
  action_type: "add_subject" | "add_field" | "relax_constraint";
  payload: Record<string, unknown>;
}

export type FeedbackAnalyzeOut = DriverOk<{
  suggestions: FeedbackSuggestionView[];
}>;

export type FeedbackApplyOut = DriverOk<{
  spec: IntakeSpecView;
  previous_revision: number;
  new_revision: number;
  applied_count: number;
  change_summary: string;
  call_tasks?: CallTaskView[];
}>;

export interface VoiceTtsConfigView {
  ok: true;
  provider: "minimax_moss" | "qwen_warm_24k";
  voice: string;
  minimax_configured: boolean;
}
