"use client";

import { useCallback, useEffect, useState } from "react";

import type {
  CampaignRecordOut,
  CrmLeadRecord,
  CrmSavedFilter,
} from "@/lib/inquiry-v2/driver-client";
import { buildFilterSpec, summarizeFilterSpec, type FilterSpec } from "@/lib/inquiry-v2/s4-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s4.module.css";

async function postCrm(body: Record<string, unknown>) {
  const res = await fetch("/api/inquiry-v2/crm", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  return res.json();
}

export default function CrmPoolPage() {
  const [form, setForm] = useState({
    includeTags: "",
    includeRegion: "",
    includeCarrier: "",
    includeIndustry: "",
    excludeTags: "",
    excludeRegion: "",
  });
  const [includeGrade, setIncludeGrade] = useState<string[]>([]);
  const [excludeGrade, setExcludeGrade] = useState<string[]>([]);
  const [leads, setLeads] = useState<CrmLeadRecord[]>([]);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [filters, setFilters] = useState<CrmSavedFilter[]>([]);
  const [filterName, setFilterName] = useState("");
  const [campaigns, setCampaigns] = useState<CampaignRecordOut[]>([]);
  const [campaignId, setCampaignId] = useState("");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const spec: FilterSpec = buildFilterSpec({ ...form, includeGrade, excludeGrade });

  const runFilter = useCallback(async (s: FilterSpec) => {
    setError(null);
    const data = await postCrm({ action: "filter_run", spec: s });
    if (data?.ok) {
      setLeads(data.leads ?? []);
      setSelected(new Set());
    } else {
      setError(data?.detail || data?.error || "筛选失败");
    }
  }, []);

  const loadSide = useCallback(async () => {
    try {
      const [fRes, cRes] = await Promise.all([
        fetch("/api/inquiry-v2/crm?view=filters", { cache: "no-store" }),
        fetch("/api/inquiry-v2/workbench", { cache: "no-store" }),
      ]);
      const f = await fRes.json();
      const c = await cRes.json();
      setFilters(f?.filters ?? []);
      setCampaigns(c?.campaigns ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, []);

  useEffect(() => {
    void runFilter({ include: {}, exclude: {} });
    void loadSide();
  }, [runFilter, loadSide]);

  const toggleGrade = (list: string[], set: (v: string[]) => void, g: string) =>
    set(list.includes(g) ? list.filter((x) => x !== g) : [...list, g]);

  const handleSaveFilter = async () => {
    if (!filterName.trim()) return;
    const data = await postCrm({ action: "filter_save", name: filterName.trim(), spec });
    if (data?.ok) {
      setFilterName("");
      setNotice(`已保存筛选器：${data.filter.name}`);
      await loadSide();
    } else {
      setError(data?.detail || data?.error || "保存失败");
    }
  };

  const handleReplay = async (f: CrmSavedFilter) => {
    setNotice(`回放筛选：${summarizeFilterSpec(f.spec)}`);
    const data = await postCrm({ action: "filter_run", filter_id: f.filter_id });
    if (data?.ok) {
      setLeads(data.leads ?? []);
      setSelected(new Set());
    }
  };

  const handlePush = async () => {
    if (!campaignId || selected.size === 0) {
      setError("请先勾选线索并选择目标外呼任务");
      return;
    }
    const data = await postCrm({
      action: "push_to_campaign",
      campaign_id: campaignId,
      phones: [...selected],
    });
    if (data?.ok) {
      setNotice(`已推入 ${data.result.added} 条，自动剔除黑名单 ${data.result.skipped_blacklist} 条`);
    } else {
      setError(data?.detail || data?.error || "推送失败");
    }
  };

  const handleDedupCheck = async () => {
    const res = await postCrm({ action: "filter_run", spec: { include: {}, exclude: {} } });
    const phones = (res?.leads ?? []).map((l: CrmLeadRecord) => l.phone);
    const dup = phones.length - new Set(phones).size;
    setNotice(`排重检测完成：公海 ${phones.length} 条，重复号码 ${dup} 条（导入时按手机号规范化自动去重）`);
  };

  const toggleRow = (phone: string) => {
    const next = new Set(selected);
    if (next.has(phone)) next.delete(phone);
    else next.add(phone);
    setSelected(next);
  };

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>数据公海</h1>
            <p className={styles.subtitle}>包含 / 不包含高级筛选 · 保存筛选 · 排重 · 批量推入外呼任务（自动剔除黑名单）</p>
          </div>
        </header>

        {notice ? <div className={styles.notice}>{notice}</div> : null}
        {error ? <div className={styles.error}>{error}</div> : null}

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>高级筛选 · {summarizeFilterSpec(spec)}</h2>
          <div className={styles.row}>
            <span>包含</span>
            <input className={styles.input} placeholder="标签(逗号分隔)" value={form.includeTags} onChange={(e) => setForm({ ...form, includeTags: e.target.value })} />
            <input className={styles.input} placeholder="地区" value={form.includeRegion} onChange={(e) => setForm({ ...form, includeRegion: e.target.value })} />
            <input className={styles.input} placeholder="运营商" value={form.includeCarrier} onChange={(e) => setForm({ ...form, includeCarrier: e.target.value })} />
            <input className={styles.input} placeholder="行业" value={form.includeIndustry} onChange={(e) => setForm({ ...form, includeIndustry: e.target.value })} />
          </div>
          <div className={styles.row}>
            <span>包含意向</span>
            {["A", "B", "C", "D", "E", "F"].map((g) => (
              <label key={g}>
                <input type="checkbox" checked={includeGrade.includes(g)} onChange={() => toggleGrade(includeGrade, setIncludeGrade, g)} /> {g}
              </label>
            ))}
          </div>
          <div className={styles.row}>
            <span>不包含</span>
            <input className={styles.input} placeholder="标签" value={form.excludeTags} onChange={(e) => setForm({ ...form, excludeTags: e.target.value })} />
            <input className={styles.input} placeholder="地区" value={form.excludeRegion} onChange={(e) => setForm({ ...form, excludeRegion: e.target.value })} />
            <span>意向</span>
            {["A", "B", "C", "D", "E", "F"].map((g) => (
              <label key={g}>
                <input type="checkbox" checked={excludeGrade.includes(g)} onChange={() => toggleGrade(excludeGrade, setExcludeGrade, g)} /> {g}
              </label>
            ))}
          </div>
          <div className={styles.row}>
            <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={() => runFilter(spec)}>
              执行筛选
            </button>
            <input className={styles.input} placeholder="筛选器名称" value={filterName} onChange={(e) => setFilterName(e.target.value)} />
            <button type="button" className={styles.btn} onClick={handleSaveFilter}>
              保存筛选
            </button>
            <button type="button" className={styles.btn} onClick={handleDedupCheck}>
              排重检测
            </button>
          </div>
          {filters.length > 0 ? (
            <div className={styles.row}>
              {filters.map((f) => (
                <button key={f.filter_id} type="button" className={`${styles.btn} ${styles.badgePrimary}`} onClick={() => handleReplay(f)}>
                  ▶ {f.name}
                </button>
              ))}
            </div>
          ) : null}
        </section>

        <section className={styles.card}>
          <div className={styles.header}>
            <h2 className={styles.cardTitle}>筛选结果（{leads.length}）· 已选 {selected.size}</h2>
            <div className={styles.row}>
              <select className={styles.select} value={campaignId} onChange={(e) => setCampaignId(e.target.value)}>
                <option value="">选择外呼任务</option>
                {campaigns.map((c) => (
                  <option key={c.campaign_id} value={c.campaign_id}>
                    {c.name}
                  </option>
                ))}
              </select>
              <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handlePush}>
                批量推入外呼任务
              </button>
            </div>
          </div>
          {leads.length === 0 ? (
            <div className={styles.empty}>暂无符合条件的线索</div>
          ) : (
            <div className={styles.tableWrap}>
              <table className={styles.table}>
                <thead>
                  <tr>
                    <th />
                    <th>手机号</th>
                    <th>姓名/公司</th>
                    <th>意向</th>
                    <th>标签</th>
                    <th>地区/运营商/行业</th>
                    <th>阶段</th>
                  </tr>
                </thead>
                <tbody>
                  {leads.map((l) => (
                    <tr key={l.phone}>
                      <td>
                        <input type="checkbox" checked={selected.has(l.phone)} onChange={() => toggleRow(l.phone)} />
                      </td>
                      <td className={styles.tabular}>
                        {l.phone}
                        {l.blacklisted ? <span className={`${styles.badge} ${styles.badgeDanger}`}>黑名单</span> : null}
                      </td>
                      <td>{l.name || "-"} / {l.company || "-"}</td>
                      <td>{l.grade || "-"}</td>
                      <td>{l.tags.join(" / ") || "-"}</td>
                      <td>{[l.region, l.carrier, l.industry].filter(Boolean).join(" / ") || "-"}</td>
                      <td>{l.stage}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </section>
      </div>
    </ConsoleShell>
  );
}
