/**
 * Shared view types between the consult-v2 workbench UI and the python_bridge driver.
 * These mirror (a subset of) services/inquiry/schemas — the M0 contract stays read-only
 * for the workbench domain; every payload is re-validated inside driver.py.
 */

export interface ClarificationQuestion {
  field: string;
  question: string;
  default_value: string;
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
  objective: string;
  buyer_identity: string;
  supplier: SupplierRefView;
  guardrails: GuardrailsView;
  subjects: SubjectView[];
  target_fields: FieldSpecView[];
}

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

export interface CallResultView {
  call_task_id: string;
  parent_task_id: string;
  supplier_id: string;
  supplier_name: string;
  channel: "l1_text" | "l2_web_voice" | "l3_sip_phone";
  business_match: "matched" | "not_matched" | "unknown";
  hangup_reason: string;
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

export type IntakeOut = DriverOk<{ result: IntakeResultView }>;
export type ClarifyOut = IntakeOut;
export type PlanOut = DriverOk<{ call_tasks: CallTaskView[] }>;
export type RunOut = DriverOk<{
  results: CallResultView[];
  goal_states: GoalStateView[];
  ranked_rows: RankedRowView[];
  markdown: string;
  weights: { price_weight: number; delivery_weight: number };
}>;
