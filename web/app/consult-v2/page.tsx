"use client";

/**
 * consult-v2 · 通用询价 Agent V2 三栏任务工作台（M3/T3.1）
 *
 * 左栏 对话澄清（① 提出需求 + ② 关键澄清）
 * 中栏 授权执行（③ 计划与授权 + ④ L1 离线执行，严禁真实外呼）
 * 右栏 GoalState 与比价（⑤ 核验比价 + ⑥ 待跟进交付）
 *
 * 自测钩子：「一键端到端自测」走完 intake→plan→run 并断言确定性结果；
 * URL 带 ?selftest=1 时挂载后自动执行。全部请求走 /api/inquiry-v2/*（offline 0-token）。
 */
import { useCallback, useEffect, useRef, useState } from "react";

import type {
  CallTaskView,
  ClarificationQuestion,
  GoalItemView,
  GoalStateView,
  GoalStatusValue,
  IntakeResultView,
  RankedRowView,
  RunOut,
} from "@/lib/inquiry-v2/types";

const SELFTEST_REQUEST =
  "帮我找深圳能租4070和4090工作站的供应商，半年和一年都要问，最好有现货。";

const GOAL_STATUS_META: Record<GoalStatusValue, { label: string; cls: string }> = {
  answered: { label: "已答", cls: "cv2-badge cv2-b-answered" },
  partial: { label: "部分", cls: "cv2-badge cv2-b-partial" },
  deferred: { label: "待跟进", cls: "cv2-badge cv2-b-deferred" },
  pending: { label: "未问到", cls: "cv2-badge cv2-b-pending" },
  not_applicable: { label: "不适用", cls: "cv2-badge cv2-b-na" },
  declined: { label: "拒答", cls: "cv2-badge cv2-b-declined" },
};

const STOCK_LABEL: Record<string, string> = {
  in_stock: "现货",
  assemble: "需组装",
  transfer: "调货",
  out_of_stock: "无货",
};

type Stage = "intake" | "clarify" | "ready" | "running" | "done";

interface SelftestCheck {
  name: string;
  pass: boolean;
  detail: string;
}

async function postJson<T>(url: string, body: unknown): Promise<T> {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const data = (await res.json()) as T & { ok?: boolean; error?: string };
  if (!res.ok || data.ok !== true) {
    throw new Error(`${url} -> ${res.status} ${data.error ?? "unknown"}`);
  }
  return data;
}

export default function ConsultV2Page() {
  const [request, setRequest] = useState("");
  const [intake, setIntake] = useState<IntakeResultView | null>(null);
  const [answers, setAnswers] = useState<Record<string, string>>({});
  const [callTasks, setCallTasks] = useState<CallTaskView[] | null>(null);
  const [authorized, setAuthorized] = useState(false);
  const [runOut, setRunOut] = useState<RunOut | null>(null);
  const [revealed, setRevealed] = useState(0);
  const [stage, setStage] = useState<Stage>("intake");
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [checks, setChecks] = useState<SelftestCheck[] | null>(null);
  const [selftestMs, setSelftestMs] = useState<number | null>(null);
  const revealedTimer = useRef<ReturnType<typeof setInterval> | null>(null);

  const questions: ClarificationQuestion[] = intake?.clarification_questions ?? [];

  const handleIntake = useCallback(async () => {
    setBusy("intake");
    setError(null);
    try {
      const out = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/intake", {
        request,
      });
      setIntake(out.result);
      setCallTasks(null);
      setRunOut(null);
      setAuthorized(false);
      setChecks(null);
      const nextAnswers: Record<string, string> = {};
      for (const q of out.result.clarification_questions) nextAnswers[q.field] = q.default_value;
      setAnswers(nextAnswers);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [request]);

  const handleClarify = useCallback(async () => {
    if (!intake) return;
    setBusy("clarify");
    setError(null);
    try {
      const out = await postJson<{ result: IntakeResultView }>("/api/inquiry-v2/clarify", {
        result: intake,
        answers,
      });
      setIntake(out.result);
      const nextAnswers: Record<string, string> = {};
      for (const q of out.result.clarification_questions) nextAnswers[q.field] = q.default_value;
      setAnswers(nextAnswers);
      setStage(out.result.clarification_questions.length ? "clarify" : "ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [answers, intake]);

  const handlePlan = useCallback(async () => {
    if (!intake) return;
    setBusy("plan");
    setError(null);
    try {
      const out = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intake,
      });
      setCallTasks(out.call_tasks);
      setAuthorized(false);
      setStage("ready");
    } catch (err) {
      setError(String(err));
    } finally {
      setBusy(null);
    }
  }, [intake]);

  const startReveal = useCallback((total: number) => {
    if (revealedTimer.current) clearInterval(revealedTimer.current);
    setRevealed(0);
    revealedTimer.current = setInterval(() => {
      setRevealed((prev) => {
        if (prev >= total) {
          if (revealedTimer.current) clearInterval(revealedTimer.current);
          return prev;
        }
        return prev + 1;
      });
    }, 350);
  }, []);

  const handleRun = useCallback(async () => {
    if (!intake || !callTasks) return;
    setBusy("run");
    setError(null);
    setStage("running");
    try {
      const out = await postJson<RunOut>("/api/inquiry-v2/run", { result: intake });
      setRunOut(out);
      startReveal(out.goal_states.length);
      setStage("done");
    } catch (err) {
      setError(String(err));
      setStage("ready");
    } finally {
      setBusy(null);
    }
  }, [callTasks, intake, startReveal]);

  // 内置端到端自测：intake → plan → run 全链路 + 确定性断言。
  const runSelftest = useCallback(async () => {
    setBusy("selftest");
    setError(null);
    const started = performance.now();
    const collected: SelftestCheck[] = [];
    const check = (name: string, pass: boolean, detail = "") =>
      collected.push({ name, pass, detail });

    try {
      setRequest(SELFTEST_REQUEST);
      const intakeOut = await postJson<{ result: IntakeResultView }>(
        "/api/inquiry-v2/intake",
        { request: SELFTEST_REQUEST },
      );
      const spec = intakeOut.result.spec;
      check("intake: 匹配 workstation_rental profile", spec.profile_id === "workstation_rental", spec.profile_id);
      check(
        "intake: 交付城市=深圳 被自动提取",
        spec.constraints["delivery_city"] === "深圳",
        JSON.stringify(spec.constraints["delivery_city"]),
      );
      check(
        "intake: 条件齐全时 0 个澄清问题",
        intakeOut.result.clarification_questions.length === 0,
        `questions=${intakeOut.result.clarification_questions.length}`,
      );
      setIntake(intakeOut.result);
      setAnswers({});

      const planOut = await postJson<{ call_tasks: CallTaskView[] }>("/api/inquiry-v2/plan", {
        result: intakeOut.result,
      });
      const tasks = planOut.call_tasks;
      check("plan: 编译出首轮 4 家 CallTaskSpec", tasks.length === 4, `count=${tasks.length}`);
      const taskBlob = JSON.stringify(tasks);
      check(
        "plan: CallTaskSpec 不含 internal_scoring / internal_budget（物理隔离）",
        !taskBlob.includes("internal_scoring") && !taskBlob.includes("internal_budget"),
      );
      check(
        "plan: 红线默认关闭（禁下单 / 禁泄预算）",
        tasks.every(
          (t) => !t.guardrails.allow_order_commitment && !t.guardrails.allow_budget_disclosure,
        ),
      );
      setCallTasks(tasks);
      setAuthorized(true);

      const run = await postJson<RunOut>("/api/inquiry-v2/run", { result: intakeOut.result });
      check("run: 4 家 L1 离线通话全部返回", run.results.length === 4, `results=${run.results.length}`);
      const xinanyun = run.results.find((r) => r.supplier_id === "sup_xinanyun");
      check(
        "run: 只卖不租供应商 1 轮止损（not_matched）",
        xinanyun?.business_match === "not_matched" && xinanyun.turn_count === 1,
        xinanyun ? `match=${xinanyun.business_match} turns=${xinanyun.turn_count}` : "missing",
      );
      const edianyun = run.results.find((r) => r.supplier_id === "sup_edianyun");
      check(
        "run: 查库房供应商进入待跟进",
        edianyun?.followup_required === true,
        edianyun?.followup_reason ?? "",
      );
      check(
        "run: 替代型号（5080）单列不混入主档排名",
        run.ranked_rows.some((row) => row.is_alternative),
        `alt_rows=${run.ranked_rows.filter((r) => r.is_alternative).length}`,
      );
      check(
        "run: 每家 GoalState 进度非空",
        run.goal_states.every((g) => g.progress.total > 0),
      );
      check(
        "run: 比价表含 4070 档位行",
        run.ranked_rows.some((row) => row.offer_id.includes("4070")),
      );
      const failed = collected.filter((c) => !c.pass);
      check(
        "run: 响应不含 internal 预算字段",
        !JSON.stringify(run).includes("internal_budget"),
      );
      setRunOut(run);
      startReveal(run.goal_states.length);
      setStage("done");
      setChecks(collected);
      setSelftestMs(Math.round(performance.now() - started));
      if (failed.length) {
        setError(`自测存在 ${failed.length} 项失败`);
      }
    } catch (err) {
      setError(String(err));
      setChecks([...collected, { name: "链路执行", pass: false, detail: String(err) }]);
      setSelftestMs(Math.round(performance.now() - started));
    } finally {
      setBusy(null);
    }
  }, [startReveal]);

  // ?selftest=1 挂载后自动触发（浏览器端到端自测钩子）。
  useEffect(() => {
    if (typeof window !== "undefined" && window.location.search.includes("selftest=1")) {
      void runSelftest();
    }
    return () => {
      if (revealedTimer.current) clearInterval(revealedTimer.current);
    };
  }, [runSelftest]);

  const passCount = checks?.filter((c) => c.pass).length ?? 0;
  const failCount = checks ? checks.length - passCount : 0;

  return (
    <main className="cv2-shell">
      <style>{CSS}</style>

      <header className="cv2-topbar">
        <div>
          <div className="cv2-eyebrow">Universal Inquiry Agent V2 · Milestone 3</div>
          <h1 className="cv2-title">询价工作台 V2</h1>
          <div className="cv2-sub">对话澄清 → 授权执行 → GoalState 与比价（L1 离线模拟，不外呼）</div>
        </div>
        <div className="cv2-top-actions">
          {checks && (
            <span className={`cv2-pill ${failCount ? "cv2-pill-bad" : "cv2-pill-good"}`}>
              自测 {passCount}/{checks.length} 通过
              {failCount ? ` · ${failCount} 失败` : ""}
              {selftestMs != null ? ` · ${selftestMs}ms` : ""}
            </span>
          )}
          <button className="cv2-btn cv2-btn-accent" onClick={() => void runSelftest()} disabled={busy !== null}>
            {busy === "selftest" ? "自测运行中…" : "▶ 一键端到端自测"}
          </button>
        </div>
      </header>

      {error && <div className="cv2-error">⚠ {error}</div>}

      <div className="cv2-grid">
        {/* 左栏：对话澄清 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">① 对话澄清</h2>

          <label className="cv2-label">提出需求（自然语言）</label>
          <textarea
            className="cv2-textarea"
            rows={4}
            placeholder="例：帮我找深圳能租 4070 和 4090 工作站的供应商，半年和一年都要问…"
            value={request}
            onChange={(e) => setRequest(e.target.value)}
          />
          <button
            className="cv2-btn cv2-btn-primary"
            onClick={() => void handleIntake()}
            disabled={busy !== null || !request.trim()}
          >
            {busy === "intake" ? "解析中…" : "解析需求"}
          </button>

          {questions.length > 0 && (
            <div className="cv2-card">
              <div className="cv2-card-head">关键澄清（{questions.length} 问，绝不让你手填表单）</div>
              {questions.map((q) => (
                <div className="cv2-q" key={q.field}>
                  <div className="cv2-q-text">{q.question}</div>
                  <div className="cv2-q-row">
                    <input
                      className="cv2-input"
                      value={answers[q.field] ?? q.default_value}
                      onChange={(e) => setAnswers({ ...answers, [q.field]: e.target.value })}
                    />
                    <button
                      className="cv2-btn"
                      onClick={() => setAnswers({ ...answers, [q.field]: q.default_value })}
                    >
                      用默认「{q.default_value}」
                    </button>
                  </div>
                </div>
              ))}
              <button
                className="cv2-btn cv2-btn-primary"
                onClick={() => void handleClarify()}
                disabled={busy !== null}
              >
                {busy === "clarify" ? "合并中…" : "提交回答，进入下一轮"}
              </button>
            </div>
          )}

          {intake && questions.length === 0 && (
            <SpecSummary intake={intake} onPlan={handlePlan} planning={busy === "plan"} />
          )}
        </section>

        {/* 中栏：授权执行 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">③ 授权执行</h2>

          {callTasks ? (
            <>
              <div className="cv2-card">
                <div className="cv2-card-head">首轮供应商名单（{callTasks.length} 家）</div>
                <table className="cv2-table">
                  <thead>
                    <tr>
                      <th>供应商</th>
                      <th>电话</th>
                      <th>首通重点</th>
                    </tr>
                  </thead>
                  <tbody>
                    {callTasks.map((t) => (
                      <tr key={t.call_task_id}>
                        <td>{t.supplier.name}</td>
                        <td className="cv2-mono">{t.supplier.phone}</td>
                        <td className="cv2-notes">{t.supplier.notes ?? "—"}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <GuardrailPanel callTasks={callTasks} />

              <label className="cv2-auth">
                <input
                  type="checkbox"
                  checked={authorized}
                  onChange={(e) => setAuthorized(e.target.checked)}
                  disabled={stage === "running" || stage === "done"}
                />
                我已确认授权范围：仅询价记录，不下单、不付定金、不透露预算
              </label>
              <button
                className="cv2-btn cv2-btn-primary"
                onClick={() => void handleRun()}
                disabled={busy !== null || !authorized || stage === "running"}
              >
                {busy === "run"
                  ? "L1 离线执行中…"
                  : stage === "running"
                    ? "执行中…"
                    : `授权并启动询价（L1 离线模拟 · ${callTasks.length} 家）`}
              </button>
            </>
          ) : (
            <div className="cv2-empty">完成左栏澄清后，这里会生成供应商名单与红线授权面板。</div>
          )}

          {runOut && (
            <div className="cv2-card">
              <div className="cv2-card-head">执行进度（L1 文字模拟）</div>
              {runOut.goal_states.slice(0, revealed).map((state) => (
                <ExecRow key={state.supplier_id} state={state} />
              ))}
              {revealed < runOut.goal_states.length && (
                <div className="cv2-empty">正在拨打下一家…（模拟）</div>
              )}
            </div>
          )}
        </section>

        {/* 右栏：GoalState 与比价 */}
        <section className="cv2-col">
          <h2 className="cv2-col-title">GoalState 与比价</h2>

          {runOut ? (
            <>
              {runOut.goal_states.slice(0, revealed).map((state) => (
                <GoalStateCard key={state.supplier_id} state={state} />
              ))}

              <CompareTable rows={runOut.ranked_rows} weights={runOut.weights} />

              <FollowupList runOut={runOut} />

              <details className="cv2-details">
                <summary>查看 60/40 Markdown 报告原文</summary>
                <pre className="cv2-pre">{runOut.markdown}</pre>
              </details>
            </>
          ) : (
            <div className="cv2-empty">执行完成后，这里展示动态 GoalState、60/40 比价表与待跟进清单。</div>
          )}
        </section>
      </div>

      {checks && <SelftestReport checks={checks} ms={selftestMs} />}
    </main>
  );
}

function SpecSummary({
  intake,
  onPlan,
  planning,
}: {
  intake: IntakeResultView;
  onPlan: () => void;
  planning: boolean;
}) {
  const spec = intake.spec;
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">需求已确认 · 询价任务摘要</div>
      <div className="cv2-kv">
        <span className="cv2-k">标的</span>
        <span>{spec.objective}</span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">档位</span>
        <span className="cv2-chips">
          {spec.subjects.map((s) => (
            <span className="cv2-chip" key={s.id}>
              {s.label}
            </span>
          ))}
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">条件</span>
        <span className="cv2-chips">
          {Object.entries(spec.constraints).map(([k, v]) => (
            <span className="cv2-chip" key={k}>
              {k}={String(v)}
            </span>
          ))}
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">目标字段</span>
        <span>
          {spec.target_fields.length} 个（必填 {spec.target_fields.filter((f) => f.priority === "required").length}
          ）
        </span>
      </div>
      <div className="cv2-kv">
        <span className="cv2-k">红线</span>
        <span>
          最多 {spec.execution_limits.max_suppliers} 家 · 单通 ≤ {spec.execution_limits.max_call_seconds}s ·
          审批授权={spec.execution_limits.approval_required ? "需要" : "不需要"}
        </span>
      </div>
      <button className="cv2-btn cv2-btn-primary" onClick={onPlan} disabled={planning}>
        {planning ? "编译中…" : "生成询价名单（编译 CallTaskSpec）"}
      </button>
    </div>
  );
}

function GuardrailPanel({ callTasks }: { callTasks: CallTaskView[] }) {
  const g = callTasks[0]?.guardrails;
  if (!g) return null;
  const items: [string, boolean][] = [
    ["禁口头下单", !g.allow_order_commitment],
    ["禁付定金", !g.allow_payment_commitment],
    ["禁透露预算", !g.allow_budget_disclosure],
    ["接受替代型号记录", g.allow_alternative_offers],
    ["关键数字复述确认", g.confirm_critical_numbers],
  ];
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">通话红线（CallGuardrails · 物理下发）</div>
      <div className="cv2-chips">
        {items.map(([label, on]) => (
          <span className={`cv2-chip ${on ? "cv2-chip-ok" : "cv2-chip-off"}`} key={label}>
            {on ? "✓" : "✕"} {label}
          </span>
        ))}
        <span className="cv2-chip">
          单通 ≤ {g.max_duration_seconds}s · 收尾缓冲 {g.closing_buffer_seconds}s
        </span>
      </div>
    </div>
  );
}

function ExecRow({ state }: { state: GoalStateView }) {
  const pct = state.progress.total ? Math.round((state.progress.done / state.progress.total) * 100) : 0;
  return (
    <div className="cv2-exec">
      <span className={`cv2-dot ${state.business_match === "matched" ? "cv2-dot-ok" : "cv2-dot-bad"}`} />
      <span className="cv2-exec-name">{state.supplier_name}</span>
      <span className="cv2-exec-meta cv2-mono">
        {state.business_match === "matched" ? "匹配" : "不匹配"} · {state.hangup_reason} · {state.turn_count} 轮
      </span>
      <span className="cv2-exec-bar">
        <span style={{ width: `${pct}%` }} />
      </span>
      <span className="cv2-exec-meta cv2-mono">
        目标 {state.progress.done}/{state.progress.total}
      </span>
    </div>
  );
}

function GoalStateCard({ state }: { state: GoalStateView }) {
  const byOffer = new Map<string, GoalItemView[]>();
  for (const g of state.goals) {
    if (g.is_alternative) continue;
    const list = byOffer.get(g.offer_id) ?? [];
    list.push(g);
    byOffer.set(g.offer_id, list);
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">
        GoalState · {state.supplier_name}
        <span className="cv2-muted cv2-head-meta">
          {state.progress.done}/{state.progress.total} 已解决 · {state.hangup_reason}
        </span>
      </div>
      {[...byOffer.entries()].map(([offerId, goals]) => (
        <div className="cv2-offer" key={offerId}>
          <div className="cv2-offer-name">{state.offer_labels[offerId] ?? offerId}</div>
          <ul className="cv2-goals">
            {goals.map((g) => {
              const meta = GOAL_STATUS_META[g.status];
              const value = g.value == null ? "" : `${g.value}${g.unit ?? ""}`;
              return (
                <li key={g.key} className="cv2-goal">
                  <span className={meta.cls}>{meta.label}</span>
                  <span className="cv2-goal-label">{g.label}</span>
                  <span className="cv2-goal-value">
                    {value}
                    {g.status === "partial" && g.missing_detail ? `（待补：${g.missing_detail}）` : ""}
                    {g.status === "deferred" && g.missing_detail ? `（${g.missing_detail}）` : ""}
                  </span>
                </li>
              );
            })}
          </ul>
        </div>
      ))}
      {state.alternative_offer_ids.length > 0 && (
        <div className="cv2-alt-line">
          替代方案单列：
          {state.alternative_offer_ids.map((id) => (
            <span className="cv2-chip cv2-chip-alt" key={id}>
              {state.offer_labels[id] ?? id}
            </span>
          ))}
        </div>
      )}
    </div>
  );
}

function CompareTable({ rows, weights }: { rows: RankedRowView[]; weights: { price_weight: number; delivery_weight: number } }) {
  const groups = new Map<string, RankedRowView[]>();
  for (const row of rows) {
    const list = groups.get(row.group_key) ?? [];
    list.push(row);
    groups.set(row.group_key, list);
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">
        60/40 比价表（价格 {weights.price_weight} / 到货 {weights.delivery_weight} · 同档位×租期分组）
      </div>
      {[...groups.entries()].map(([groupKey, groupRows]) => (
        <div className="cv2-group" key={groupKey}>
          <div className="cv2-group-title">{groupKey}</div>
          <table className="cv2-table">
            <thead>
              <tr>
                <th>供应商</th>
                <th>月租</th>
                <th>含税总成本</th>
                <th>押金</th>
                <th>到场</th>
                <th>得分</th>
                <th>状态</th>
              </tr>
            </thead>
            <tbody>
              {groupRows.map((row) => (
                <tr key={`${row.supplier_id}-${row.offer_id}-${row.term_months ?? "x"}`}>
                  <td>{row.supplier_name}</td>
                  <td className="cv2-mono">{row.monthly_rent != null ? `¥${row.monthly_rent}` : "—"}</td>
                  <td className="cv2-mono">{row.total_cost != null ? `¥${row.total_cost}` : "—"}</td>
                  <td className="cv2-mono">{row.refundable_deposit != null ? `¥${row.refundable_deposit}` : "—"}</td>
                  <td className="cv2-mono">
                    {row.lead_time_days != null ? `${row.lead_time_days}天` : "—"}
                    {row.stock_status ? ` · ${STOCK_LABEL[row.stock_status] ?? row.stock_status}` : ""}
                  </td>
                  <td className="cv2-mono cv2-score">{row.score != null ? row.score.toFixed(1) : "—"}</td>
                  <td>
                    <details className="cv2-ev">
                      <summary>{row.status_label}</summary>
                      <div className="cv2-ev-reason">{row.reason}</div>
                      {row.evidence_quotes.length > 0 && (
                        <ul className="cv2-ev-list">
                          {row.evidence_quotes.map((quote, i) => (
                            <li key={i}>“{quote}”</li>
                          ))}
                        </ul>
                      )}
                    </details>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}

function FollowupList({ runOut }: { runOut: RunOut }) {
  const followups = runOut.goal_states.filter((s) => s.followup_required);
  if (!followups.length) {
    return (
      <div className="cv2-card">
        <div className="cv2-card-head">待跟进清单</div>
        <div className="cv2-empty">本轮无需跟进。</div>
      </div>
    );
  }
  return (
    <div className="cv2-card">
      <div className="cv2-card-head">待跟进清单（{followups.length}）</div>
      {followups.map((s) => (
        <div className="cv2-followup" key={s.supplier_id}>
          <div>
            <strong>{s.supplier_name}</strong>
            <span className="cv2-muted"> · {s.followup_reason}</span>
          </div>
          <div className="cv2-muted cv2-mono">
            联系人 {s.contact_person ?? "—"} · 回复渠道 {s.reply_channel ?? "—"}
          </div>
        </div>
      ))}
    </div>
  );
}

function SelftestReport({ checks, ms }: { checks: SelftestCheck[]; ms: number | null }) {
  const pass = checks.filter((c) => c.pass).length;
  return (
    <section className="cv2-selftest">
      <h2 className="cv2-col-title">
        端到端自测报告（{pass}/{checks.length} 通过 · {ms ?? "?"}ms · offline 0-token）
      </h2>
      <ul className="cv2-checks">
        {checks.map((c) => (
          <li key={c.name} className={c.pass ? "cv2-check-ok" : "cv2-check-bad"}>
            <span className="cv2-check-mark">{c.pass ? "PASS" : "FAIL"}</span>
            {c.name}
            {c.detail && <span className="cv2-muted"> — {c.detail}</span>}
          </li>
        ))}
      </ul>
    </section>
  );
}

const CSS = `
.cv2-shell { min-height: 100svh; padding: 20px clamp(16px, 3vw, 36px) 60px; }
.cv2-topbar { display: flex; justify-content: space-between; align-items: flex-start; gap: 16px; margin-bottom: 14px; }
.cv2-eyebrow { color: var(--green); font-size: 11px; letter-spacing: 0.14em; text-transform: uppercase; font-weight: 700; }
.cv2-title { margin: 4px 0 2px; font-size: 26px; letter-spacing: -0.03em; }
.cv2-sub { color: var(--muted); font-size: 13px; }
.cv2-top-actions { display: flex; align-items: center; gap: 10px; flex-shrink: 0; }
.cv2-pill { font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px solid var(--line); }
.cv2-pill-good { color: var(--green); border-color: rgba(97, 215, 164, 0.4); }
.cv2-pill-bad { color: var(--danger); border-color: rgba(255, 123, 117, 0.4); }
.cv2-error { margin: 0 0 12px; padding: 10px 14px; border: 1px solid rgba(255,123,117,0.45); border-radius: 10px; color: var(--danger); font-size: 13px; background: rgba(255,123,117,0.08); }
.cv2-grid { display: grid; grid-template-columns: minmax(280px, 1fr) minmax(300px, 1.1fr) minmax(340px, 1.35fr); gap: 14px; align-items: start; }
@media (max-width: 1080px) { .cv2-grid { grid-template-columns: 1fr; } }
.cv2-col { border: 1px solid var(--line); border-radius: 14px; padding: 16px; background: var(--panel); backdrop-filter: blur(14px); display: flex; flex-direction: column; gap: 12px; }
.cv2-col-title { margin: 0; font-size: 15px; letter-spacing: -0.01em; }
.cv2-label { color: var(--muted); font-size: 12px; }
.cv2-textarea { width: 100%; resize: vertical; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; font-size: 13px; line-height: 1.6; }
.cv2-btn { border: 1px solid var(--line); border-radius: 10px; padding: 8px 14px; background: rgba(255,255,255,0.05); color: var(--ink); font-size: 13px; }
.cv2-btn:disabled { opacity: 0.45; cursor: not-allowed; }
.cv2-btn-primary { background: rgba(97,215,164,0.16); border-color: rgba(97,215,164,0.5); color: var(--green); font-weight: 600; }
.cv2-btn-accent { background: var(--green); border-color: var(--green); color: #07100c; font-weight: 700; }
.cv2-card { border: 1px solid var(--line); border-radius: 12px; padding: 12px; display: flex; flex-direction: column; gap: 10px; background: rgba(255,255,255,0.02); }
.cv2-card-head { font-size: 13px; font-weight: 700; display: flex; justify-content: space-between; gap: 8px; }
.cv2-head-meta { font-weight: 400; font-size: 12px; }
.cv2-muted { color: var(--muted); }
.cv2-mono { font-variant-numeric: tabular-nums; font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12px; }
.cv2-q { display: flex; flex-direction: column; gap: 6px; padding-bottom: 10px; border-bottom: 1px dashed var(--line); }
.cv2-q-text { font-size: 13px; }
.cv2-q-row { display: flex; gap: 8px; }
.cv2-input { flex: 1; min-width: 0; background: rgba(255,255,255,0.04); color: var(--ink); border: 1px solid var(--line); border-radius: 8px; padding: 7px 10px; font-size: 13px; }
.cv2-kv { display: flex; gap: 10px; font-size: 12.5px; line-height: 1.6; align-items: baseline; }
.cv2-k { color: var(--muted); flex-shrink: 0; width: 62px; }
.cv2-chips { display: flex; flex-wrap: wrap; gap: 6px; }
.cv2-chip { border: 1px solid var(--line); border-radius: 999px; padding: 2px 9px; font-size: 11.5px; color: var(--muted); }
.cv2-chip-ok { color: var(--green); border-color: rgba(97,215,164,0.45); }
.cv2-chip-off { color: var(--danger); border-color: rgba(255,123,117,0.45); }
.cv2-chip-alt { color: #b7a9ff; border-color: rgba(183,169,255,0.45); }
.cv2-table { width: 100%; border-collapse: collapse; font-size: 12.5px; }
.cv2-table th { text-align: left; color: var(--muted); font-weight: 500; font-size: 11.5px; padding: 5px 8px; border-bottom: 1px solid var(--line); white-space: nowrap; }
.cv2-table td { padding: 6px 8px; border-bottom: 1px dashed rgba(255,255,255,0.06); vertical-align: top; }
.cv2-notes { color: var(--muted); font-size: 12px; }
.cv2-auth { display: flex; gap: 8px; align-items: flex-start; font-size: 12.5px; color: var(--muted); line-height: 1.5; }
.cv2-auth input { margin-top: 2px; }
.cv2-empty { color: var(--muted); font-size: 12.5px; padding: 10px; border: 1px dashed var(--line); border-radius: 10px; text-align: center; }
.cv2-exec { display: grid; grid-template-columns: 10px 1fr auto 72px auto; gap: 8px; align-items: center; padding: 7px 0; border-bottom: 1px dashed rgba(255,255,255,0.06); }
.cv2-dot { width: 9px; height: 9px; border-radius: 50%; background: var(--muted); }
.cv2-dot-ok { background: var(--green); box-shadow: 0 0 0 4px rgba(97,215,164,0.12); }
.cv2-dot-bad { background: var(--danger); box-shadow: 0 0 0 4px rgba(255,123,117,0.12); }
.cv2-exec-name { font-size: 13px; font-weight: 600; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.cv2-exec-meta { color: var(--muted); white-space: nowrap; }
.cv2-exec-bar { display: block; height: 6px; border-radius: 4px; background: rgba(255,255,255,0.08); overflow: hidden; }
.cv2-exec-bar span { display: block; height: 100%; background: var(--green); transition: width 0.4s ease; }
.cv2-offer { padding-top: 8px; }
.cv2-offer-name { font-size: 12px; color: var(--green); font-weight: 700; margin-bottom: 6px; }
.cv2-goals { list-style: none; margin: 0; padding: 0; display: flex; flex-direction: column; gap: 4px; }
.cv2-goal { display: flex; gap: 8px; align-items: baseline; font-size: 12.5px; }
.cv2-goal-label { flex-shrink: 0; }
.cv2-goal-value { color: var(--muted); min-width: 0; overflow-wrap: anywhere; }
.cv2-badge { flex-shrink: 0; font-size: 10.5px; padding: 1px 7px; border-radius: 999px; border: 1px solid var(--line); }
.cv2-b-answered { color: var(--green); border-color: rgba(97,215,164,0.5); background: rgba(97,215,164,0.1); }
.cv2-b-partial { color: #ffcf7d; border-color: rgba(255,207,125,0.5); background: rgba(255,207,125,0.08); }
.cv2-b-deferred { color: #7dc4ff; border-color: rgba(125,196,255,0.5); background: rgba(125,196,255,0.08); }
.cv2-b-pending { color: var(--muted); }
.cv2-b-na { color: #b7a9ff; border-color: rgba(183,169,255,0.5); }
.cv2-b-declined { color: var(--danger); border-color: rgba(255,123,117,0.5); }
.cv2-alt-line { display: flex; gap: 6px; align-items: center; font-size: 12px; color: var(--muted); flex-wrap: wrap; }
.cv2-group { margin-top: 8px; }
.cv2-group-title { font-size: 12.5px; font-weight: 700; color: var(--green); margin-bottom: 4px; }
.cv2-score { color: var(--green); font-weight: 700; }
.cv2-ev summary { cursor: pointer; font-size: 12px; color: var(--muted); }
.cv2-ev-reason { color: var(--muted); font-size: 12px; padding: 6px 2px; }
.cv2-ev-list { margin: 4px 0 0; padding-left: 16px; font-size: 12px; color: var(--muted); display: flex; flex-direction: column; gap: 4px; }
.cv2-followup { display: flex; flex-direction: column; gap: 2px; font-size: 12.5px; padding: 6px 0; border-bottom: 1px dashed rgba(255,255,255,0.06); }
.cv2-details summary { cursor: pointer; color: var(--muted); font-size: 12.5px; }
.cv2-pre { margin: 8px 0 0; padding: 10px; border: 1px solid var(--line); border-radius: 10px; background: rgba(0,0,0,0.25); font-size: 11.5px; line-height: 1.55; overflow: auto; max-height: 320px; color: var(--muted); white-space: pre-wrap; }
.cv2-selftest { margin-top: 16px; border: 1px solid var(--line); border-radius: 14px; padding: 16px; background: var(--panel); }
.cv2-checks { list-style: none; margin: 10px 0 0; padding: 0; display: grid; grid-template-columns: repeat(auto-fill, minmax(360px, 1fr)); gap: 6px 18px; }
.cv2-checks li { font-size: 12.5px; display: flex; gap: 8px; align-items: baseline; padding: 3px 0; }
.cv2-check-mark { font-family: ui-monospace, Menlo, monospace; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 5px; flex-shrink: 0; }
.cv2-check-ok .cv2-check-mark { color: var(--green); background: rgba(97,215,164,0.12); }
.cv2-check-bad .cv2-check-mark { color: var(--danger); background: rgba(255,123,117,0.12); }
`;
