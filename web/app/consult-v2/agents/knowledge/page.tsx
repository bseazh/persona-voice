"use client";

import { useCallback, useEffect, useMemo, useState } from "react";

import type { KbItemOut, KbSearchResultOut, KnowledgeBaseOut } from "@/lib/inquiry-v2/driver-client";
import { previewSentenceChunks } from "@/lib/inquiry-v2/s3-helpers";

import { ConsoleShell } from "../../console-shell";
import styles from "../s3.module.css";

export default function KnowledgeBasePage() {
  const [bases, setBases] = useState<KnowledgeBaseOut[]>([]);
  const [items, setItems] = useState<KbItemOut[]>([]);
  const [selectedKbId, setSelectedKbId] = useState<string>("");
  const [newKbName, setNewKbName] = useState("");
  const [qaQuestion, setQaQuestion] = useState("");
  const [qaAnswer, setQaAnswer] = useState("");
  const [docTitle, setDocTitle] = useState("");
  const [docContent, setDocContent] = useState("");
  const [searchQuery, setSearchQuery] = useState("");
  const [searchResults, setSearchResults] = useState<KbSearchResultOut[] | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const loadData = useCallback(async (kbId?: string) => {
    try {
      const qs = kbId ? `?kb_id=${encodeURIComponent(kbId)}` : "";
      const res = await fetch(`/api/inquiry-v2/knowledge${qs}`, { cache: "no-store" });
      const data = await res.json();
      if (!data?.ok) throw new Error(data?.detail || data?.error || "load_failed");
      setBases(data.bases ?? []);
      setItems(data.items ?? []);
      if (!kbId && !selectedKbId && data.bases?.length > 0) {
        setSelectedKbId(data.bases[0].kb_id);
      }
    } catch (err) {
      setError(String(err));
    }
  }, [selectedKbId]);

  useEffect(() => {
    void loadData(selectedKbId || undefined);
  }, [loadData, selectedKbId]);

  const docPreviewChunks = useMemo(() => previewSentenceChunks(docContent, 500), [docContent]);

  const handleCreateKb = async () => {
    if (!newKbName.trim()) return;
    setError(null);
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "base_save", name: newKbName.trim() }),
    });
    const data = await res.json();
    if (data?.ok) {
      setNewKbName("");
      setSelectedKbId(data.kb.kb_id);
      setNotice(`已创建知识库：${data.kb.name}`);
      await loadData(data.kb.kb_id);
    } else {
      setError(data?.detail || data?.error || "创建失败");
    }
  };

  const handleAddQa = async () => {
    if (!selectedKbId) {
      setError("请先在左侧选择或创建一个知识库分组");
      return;
    }
    setError(null);
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "add_qa",
        kb_id: selectedKbId,
        question: qaQuestion,
        answer: qaAnswer,
      }),
    });
    const data = await res.json();
    if (data?.ok) {
      setQaQuestion("");
      setQaAnswer("");
      setNotice("已新增 QA 问答条目");
      await loadData(selectedKbId);
    } else {
      setError(data?.detail || data?.error || "添加 QA 失败");
    }
  };

  const handleAddDoc = async () => {
    if (!selectedKbId) {
      setError("请先在左侧选择或创建一个知识库分组");
      return;
    }
    setError(null);
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        action: "add_doc",
        kb_id: selectedKbId,
        title: docTitle || "上传文档",
        content: docContent,
      }),
    });
    const data = await res.json();
    if (data?.ok) {
      setDocTitle("");
      setDocContent("");
      setNotice(`已按中文句界自动切片并写入 ${data.chunks?.length ?? 0} 块（单块 ≤ 500 字）`);
      await loadData(selectedKbId);
    } else {
      setError(data?.detail || data?.error || "文档切片失败");
    }
  };

  const handleSearch = async () => {
    if (!searchQuery.trim()) {
      setSearchResults(null);
      return;
    }
    const res = await fetch(
      `/api/inquiry-v2/knowledge?view=search&q=${encodeURIComponent(searchQuery.trim())}`,
      { cache: "no-store" },
    );
    const data = await res.json();
    if (data?.ok) {
      setSearchResults(data.results ?? []);
    } else {
      setError(data?.detail || data?.error || "检索失败");
    }
  };

  const handleDeleteItem = async (itemId: string) => {
    const res = await fetch("/api/inquiry-v2/knowledge", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "item_delete", item_id: itemId }),
    });
    const data = await res.json();
    if (data?.ok) {
      await loadData(selectedKbId || undefined);
    }
  };

  return (
    <ConsoleShell>
      <div className={styles.container}>
        <header className={styles.header}>
          <div>
            <h1 className={styles.title}>知识库管理</h1>
            <p className={styles.subtitle}>
              分组树 · QA 问答 · 长文档中文句界自动切片（≤ 500 字 / 重叠 50 字）· 承接 P4 已审核候选
            </p>
          </div>
          <div className={styles.row}>
            <input
              className={styles.input}
              placeholder="离线检索测试（QA / 文档 / 已审核候选）"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
            />
            <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleSearch}>
              检索
            </button>
          </div>
        </header>

        {notice ? <div className={styles.notice}>{notice}</div> : null}
        {error ? <div className={styles.error}>{error}</div> : null}

        {searchResults !== null ? (
          <section className={styles.card}>
            <div className={styles.header}>
              <h2 className={styles.cardTitle}>检索命中（{searchResults.length}）</h2>
              <button type="button" className={styles.btn} onClick={() => setSearchResults(null)}>
                关闭
              </button>
            </div>
            {searchResults.length === 0 ? (
              <div className={styles.empty}>未命中相关知识（未审核的候选问题不会参与检索）</div>
            ) : (
              searchResults.map((hit) => (
                <div key={hit.id} className={styles.chunkBox}>
                  <div className={styles.row} style={{ marginBottom: 4 }}>
                    <span className={`${styles.badge} ${styles.badgePrimary}`}>{hit.source}</span>
                    <strong>{hit.title}</strong>
                    <span className={styles.tabular}>相关分 {hit.score}</span>
                  </div>
                  <div>{hit.content}</div>
                </div>
              ))
            )}
          </section>
        ) : null}

        <div className={styles.splitGrid}>
          <aside className={styles.card}>
            <h2 className={styles.cardTitle}>知识库分组（{bases.length}）</h2>
            <div className={styles.row}>
              <input
                className={styles.input}
                style={{ flex: 1, minWidth: 0 }}
                placeholder="新建分组名称"
                value={newKbName}
                onChange={(e) => setNewKbName(e.target.value)}
              />
              <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleCreateKb}>
                新建
              </button>
            </div>
            {bases.length === 0 ? (
              <div className={styles.empty}>暂无分组</div>
            ) : (
              bases.map((kb) => (
                <button
                  key={kb.kb_id}
                  type="button"
                  className={`${styles.groupItem} ${selectedKbId === kb.kb_id ? styles.groupItemActive : ""}`}
                  onClick={() => setSelectedKbId(kb.kb_id)}
                >
                  <span>{kb.name}</span>
                  <span className={styles.tabCount}>{kb.item_count ?? 0}</span>
                </button>
              ))
            )}
          </aside>

          <main style={{ display: "flex", flexDirection: "column", gap: 16 }}>
            <section className={styles.card}>
              <h2 className={styles.cardTitle}>新增 QA 问答</h2>
              <input
                className={styles.input}
                placeholder="标准问题（例如：工作站停机怎么算租金？）"
                value={qaQuestion}
                onChange={(e) => setQaQuestion(e.target.value)}
              />
              <textarea
                className={styles.textarea}
                placeholder="标准回答"
                value={qaAnswer}
                onChange={(e) => setQaAnswer(e.target.value)}
              />
              <div className={styles.row}>
                <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleAddQa}>
                  保存 QA
                </button>
              </div>
            </section>

            <section className={styles.card}>
              <h2 className={styles.cardTitle}>长文档自动切片导入</h2>
              <input
                className={styles.input}
                placeholder="文档标题"
                value={docTitle}
                onChange={(e) => setDocTitle(e.target.value)}
              />
              <textarea
                className={styles.textarea}
                placeholder="粘贴长文档正文，自动按段落与中文句界（。！？换行）切分，单块不超过 500 字"
                value={docContent}
                onChange={(e) => setDocContent(e.target.value)}
              />
              {docPreviewChunks.length > 0 ? (
                <div style={{ display: "flex", flexDirection: "column", gap: 6 }}>
                  <div className={styles.subtitle}>切片预览：共 {docPreviewChunks.length} 块</div>
                  {docPreviewChunks.slice(0, 3).map((c, idx) => (
                    <div key={idx} className={styles.chunkBox}>
                      #{idx + 1}（{c.length} 字）：{c.slice(0, 120)}
                      {c.length > 120 ? "…" : ""}
                    </div>
                  ))}
                </div>
              ) : null}
              <div className={styles.row}>
                <button type="button" className={`${styles.btn} ${styles.btnPrimary}`} onClick={handleAddDoc}>
                  切片并写入知识库
                </button>
              </div>
            </section>

            <section className={styles.card}>
              <h2 className={styles.cardTitle}>当前条目（{items.length}）</h2>
              {items.length === 0 ? (
                <div className={styles.empty}>暂无 QA 或文档切片</div>
              ) : (
                <div className={styles.tableWrap}>
                  <table className={styles.table}>
                    <thead>
                      <tr>
                        <th>类型</th>
                        <th>标题 / 问题</th>
                        <th>内容</th>
                        <th>操作</th>
                      </tr>
                    </thead>
                    <tbody>
                      {items.map((item) => (
                        <tr key={item.item_id}>
                          <td>
                            <span className={`${styles.badge} ${item.kind === "qa" ? styles.badgeOk : styles.badgePrimary}`}>
                              {item.kind === "qa" ? "QA" : `切片#${item.chunk_index + 1}`}
                            </span>
                          </td>
                          <td>{item.question || item.title}</td>
                          <td>{item.content.slice(0, 140)}{item.content.length > 140 ? "…" : ""}</td>
                          <td>
                            <button
                              type="button"
                              className={`${styles.btn} ${styles.btnDanger}`}
                              onClick={() => handleDeleteItem(item.item_id)}
                            >
                              删除
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </section>
          </main>
        </div>
      </div>
    </ConsoleShell>
  );
}
