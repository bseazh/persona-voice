"use client";

/**
 * FR-015 · 新工作台登录页（/consult-v2/login）
 *
 * 沿用 consult_auth 表与 /api/inquiry-v2/login 接口（consultation.ts 的 login()），
 * 不再依赖旧工作台 /consult。登录成功后跳转 /consult-v2/phone。
 */
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

export default function LoginPage() {
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [next, setNext] = useState("/consult-v2/phone");

  useEffect(() => {
    const params = new URLSearchParams(window.location.search);
    const n = params.get("next");
    if (n && n.startsWith("/consult-v2")) setNext(n);
  }, []);

  const doLogin = useCallback(async () => {
    if (busy) return;
    setBusy(true);
    setError(null);
    try {
      const res = await fetch("/api/inquiry-v2/login", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Consultation": "1" },
        body: JSON.stringify({ password }),
      });
      const data = (await res.json().catch(() => ({}))) as { error?: string };
      if (!res.ok) throw new Error(data.error || "登录失败");
      window.location.href = next;
    } catch (err) {
      setError(String((err as Error).message || err));
      setBusy(false);
    }
  }, [busy, next, password]);

  return (
    <main
      data-testid="login-page"
      style={{
        minHeight: "100vh",
        background: "#0b1622",
        color: "#e8eef7",
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        padding: 20,
      }}
    >
      <form
        data-testid="login-form"
        onSubmit={(e) => {
          e.preventDefault();
          void doLogin();
        }}
        style={{
          background: "#101f30",
          border: "1px solid #23405e",
          borderRadius: 14,
          padding: 28,
          width: 360,
          display: "flex",
          flexDirection: "column",
          gap: 14,
        }}
      >
        <h1 style={{ fontSize: 20, margin: 0 }}>🔒 询价工作台登录</h1>
        <p style={{ margin: 0, fontSize: 13, color: "#9fb3cc" }}>
          内部使用 · 通话文字只保存在自己的服务器
        </p>
        <input
          data-testid="login-password"
          type="password"
          value={password}
          onChange={(e) => setPassword(e.target.value)}
          placeholder="管理员密码"
          autoFocus
          style={{
            background: "#0b1622",
            border: "1px solid #23405e",
            borderRadius: 8,
            color: "#e8eef7",
            padding: "10px 12px",
            fontSize: 14,
          }}
        />
        {error && (
          <div data-testid="login-error" style={{ color: "#f87171", fontSize: 13 }}>
            ⚠ {error}
          </div>
        )}
        <button
          data-testid="login-submit"
          type="submit"
          disabled={busy || !password}
          style={{
            background: busy || !password ? "#23405e" : "#2563eb",
            border: "none",
            borderRadius: 8,
            color: "#fff",
            cursor: busy || !password ? "not-allowed" : "pointer",
            padding: "10px 0",
            fontSize: 14,
          }}
        >
          {busy ? "登录中…" : "登录"}
        </button>
        <Link
          href="/consult-v2"
          style={{ color: "#93c5fd", fontSize: 13, textDecoration: "none" }}
        >
          ← 返回工作台
        </Link>
      </form>
    </main>
  );
}
