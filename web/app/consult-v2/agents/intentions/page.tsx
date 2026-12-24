"use client";

import { useCallback, useEffect, useState } from "react";

import type { IntentionGroupOut } from "@/lib/inquiry-v2/driver-client";
import { defaultIntentionColors } from "@/lib/inquiry-v2/s3-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s3.module.css";

export default function IntentionsPage() {
  const [groups, setGroups] = useState<IntentionGroupOut[]>([]);
  const [scopeFilter, setScopeFilter] = useState<"" | "public" | "personal">("");
  const [newName, setNewName] = useState("");
  const [newScope, setNewScope] = useState<"public" | "personal">("personal");
  const [fallbackGrade, setFallbackGrade] = useState("C");
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const colors = defaultIntentionColors();

  const loadGroups = useCallback(async () => {
    try {
      const qs = scopeFilter ? `?scope=${scopeFilter}` : "";
      const res = await fetch(`/api/inquiry-v2/intentions${qs}`, { cache: "no-store" });
      const data = await res.json();
      if (!data?.ok) throw new Error(data?.detail || data?.error || "load_failed");
      setGroups(data.groups ?? []);
    } catch (err) {
      setError(String(err));
    }
  }, [scopeFilter]);

  useEffect(() => {
    void loadGroups();
  }, [loadGroups]);

  const handleSave = async () => {
    if (!newName.trim()) return;
    setError(null);
    const res = await fetch("/api/inquiry-v2/intentions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "save",
        name: newName.trim(),
        scope: newScope,
        fallback_grade: fallbackGrade,
      }),
    });
    const data = await res.json();
    if (data?.ok) {
      setNewName("");
      setNotice(`已创建意向标签组：${data.group.name}`);
      await loadGroups();
    } else {
      setError(data?.detail || data?.error || "保存失败");
    }
  };

  const handleDelete = async (groupId: string) => {
    setError(null);
    const res = await fetch("/api/inquiry-v2/intentions", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "delete", group_id: groupId }),
    });
    const data = await res.json();
    if (data?.ok) {
      setNotice("已删除意向标签组");
      await loadGroups();
    } else {
      setError(data?.detail || data?.error || "删除失败");
    }
  };

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>意向标签库</h1>
            <p className={styles.subtitle}>
              个人 / 公共 A–F 标签组配置 · 触发关键词 · 兜底等级（默认公共组受保护禁止删除）
            </p>
          </div>
          <div className={styles.row}>
            <select
              className={styles.select}
              value={scopeFilter}
              onChange={(e) => setScopeFilter(e.target.value as "" | "public" | "personal")}
            >
              <option value="">全部作用域</option>
              <option value="public">公共</option>
              <option value="personal">个人</option>
            </select>
          </div>
        </header>

        {notice ? <div className={styles.notice}>{notice}</div> : null}
        {error ? <div className={styles.error}>{error}</div> : null}

        <section className={styles.card}>
          <h2 className={styles.cardTitle}>新建意向标签组</h2>
          <div className={styles.row}>
            <input
              className={styles.input}
              style={{ flex: 1, minWidth: 200 }}
              placeholder="标签组名称（如：设备租赁专用）"
              value={newName}
              onChange={(e) => setNewName(e.target.value)}
            />
            <select
              className={styles.select}
              value={newScope}
              onChange={(e) => setNewScope(e.target.value as "public" | "personal")}
            >
              <option value="personal">个人</option>
              <option value="public">公共</option>
            </select>
            <select
              className={styles.select}
              value={fallbackGrade}
              onChange={(e) => setFallbackGrade(e.target.value)}
            >
              {(["A", "B", "C", "D", "E", "F"] as const).map((g) => (
                <option key={g} value={g}>
                  兜底等级 {g}
                </option>
              ))}
            </select>
            <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleSave}>
              创建标签组
            </button>
          </div>
        </section>

        <div className={styles.gridCards}>
          {groups.map((grp) => (
            <section key={grp.group_id} className={styles.card}>
              <div className={styles.row} style={{ justifyContent: "space-between" }}>
                <strong>{grp.name}</strong>
                <span className={`${styles.badge} ${grp.is_default ? styles.badgePrimary : ""}`}>
                  {grp.is_default ? "默认受保护" : grp.scope === "personal" ? "个人" : "公共"}
                </span>
              </div>
              <div className={styles.subtitle}>兜底等级：{grp.fallback_grade}</div>
              <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                {grp.tags.map((tag) => (
                  <div key={tag.grade} className={styles.row} style={{ fontSize: 12 }}>
                    <span
                      style={{
                        display: "inline-flex",
                        width: 22,
                        height: 22,
                        borderRadius: 4,
                        alignItems: "center",
                        justifyContent: "center",
                        fontWeight: 700,
                        color: "#ffffff",
                        background: tag.color || colors[tag.grade] || "#7f838f",
                      }}
                    >
                      {tag.grade}
                    </span>
                    <strong>{tag.label}</strong>
                    <span style={{ color: "#7f838f" }}>{(tag.keywords ?? []).join(" / ") || "-"}</span>
                  </div>
                ))}
              </div>
              <div className={styles.row} style={{ justifyContent: "flex-end" }}>
                <button
                  type="button"
                  className={`${styles.btn} ${styles.btnDanger}`}
                  onClick={() => handleDelete(grp.group_id)}
                >
                  删除
                </button>
              </div>
            </section>
          ))}
        </div>
      </div>
    </ConsoleShell>
  );
}
