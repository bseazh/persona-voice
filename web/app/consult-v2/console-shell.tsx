"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import type { ReactNode } from "react";

import { buildConsoleNavItems } from "@/lib/inquiry-v2/crm-helpers";

import styles from "./console-shell.module.css";

interface ConsoleShellProps {
  title?: string;
  topActions?: ReactNode;
  children: ReactNode;
}

export function ConsoleShell({ title, topActions, children }: ConsoleShellProps) {
  const pathname = usePathname() ?? "";
  const navItems = buildConsoleNavItems();

  return (
    <div className={styles.consoleShell}>
      <aside className={styles.sidebar} aria-label="主导航">
        <Link href="/consult-v2/home" className={styles.brandMark} title="Persona Voice">
          PV
        </Link>
        <nav className={styles.navList}>
          {navItems.map((item) => {
            const isExactTasks = item.href === "/consult-v2";
            const active = isExactTasks
              ? pathname === "/consult-v2"
              : pathname === item.href || pathname.startsWith(`${item.href}/`);
            return (
              <Link
                key={item.id}
                href={item.href}
                className={`${styles.navItem} ${active ? styles.navItemActive : ""}`}
                title={item.label}
              >
                <span className={styles.navIcon} aria-hidden="true">
                  {item.icon}
                </span>
                <span>{item.label}</span>
              </Link>
            );
          })}
        </nav>
        <div className={styles.sidebarFooter}>
          <div className={styles.avatar} title="工作台">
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
