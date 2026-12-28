"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import {
  buildMinimalNavItems,
  isMinimalNavActive,
  type MinimalNavItem,
} from "@/lib/inquiry-v2/agent-workbench-helpers";

import styles from "./console-shell.module.css";

interface ConsoleShellProps {
  title?: string;
  topActions?: ReactNode;
  children: ReactNode;
}

function RailIcon({ id }: { id: MinimalNavItem["id"] }) {
  switch (id) {
    case "personas":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="4" y="7" width="16" height="12" rx="3" />
          <path d="M12 3v4" />
          <circle cx="9" cy="13" r="1.2" />
          <circle cx="15" cy="13" r="1.2" />
          <path d="M9.5 16.5h5" />
        </svg>
      );
    case "phone":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A15 15 0 0 1 3 6a2 2 0 0 1 2-2Z" />
          <path d="M15 5a4 4 0 0 1 4 4" />
          <path d="M15 2a7 7 0 0 1 7 7" />
        </svg>
      );
    case "calls":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="4" y="4" width="16" height="16" rx="2.5" />
          <path d="M8 9h8" />
          <path d="M8 13h8" />
          <path d="M8 17h5" />
        </svg>
      );
  }
}

export function ConsoleShell({ title, topActions, children }: ConsoleShellProps) {
  const pathname = usePathname() ?? "";
  const navItems = buildMinimalNavItems();

  return (
    <div className={styles.consoleShell}>
      <aside className={styles.sidebar} aria-label="主导航">
        <Link href="/consult-v2" className={styles.brandMark} title="Persona Voice">
          PV
        </Link>
        <nav className={styles.navList}>
          {navItems.map((item) => {
            const isActive = isMinimalNavActive(pathname, item);
            return (
              <Link
                key={item.id}
                href={item.href}
                className={`${styles.navItem} ${isActive ? styles.navItemActive : ""}`}
                aria-current={isActive ? "page" : undefined}
                title={item.label}
              >
                <span className={styles.navIcon}>
                  <RailIcon id={item.id} />
                </span>
                <span className={styles.navLabel}>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className={styles.sidebarFooter}>
          <div className={styles.avatar} title="Persona Voice 工作台">
            AI
          </div>
        </div>
      </aside>

      <div className={styles.mainArea}>
        {(title || topActions) && (
          <header className={styles.topBar}>
            <div className={styles.topTitle}>{title ?? ""}</div>
            {topActions ? <div className={styles.topActions}>{topActions}</div> : null}
          </header>
        )}
        <main className={styles.content}>{children}</main>
      </div>
    </div>
  );
}
