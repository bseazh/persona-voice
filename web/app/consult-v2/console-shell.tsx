"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent,
  type MouseEvent,
  type ReactNode,
} from "react";

import { buildMegaNavGroups, type MegaNavGroup } from "@/lib/inquiry-v2/agent-workbench-helpers";

import styles from "./console-shell.module.css";

interface ConsoleShellProps {
  title?: string;
  topActions?: ReactNode;
  children: ReactNode;
}

function RailIcon({ id }: { id: MegaNavGroup["id"] }) {
  switch (id) {
    case "home":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M3 10.5L12 3l9 7.5" />
          <path d="M5 9.5V20a1 1 0 0 0 1 1h4v-6h4v6h4a1 1 0 0 0 1-1V9.5" />
        </svg>
      );
    case "workbench":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="3" y="4" width="8" height="7" rx="1.5" />
          <rect x="13" y="4" width="8" height="7" rx="1.5" />
          <rect x="3" y="13" width="8" height="7" rx="1.5" />
          <path d="M13 16.5h8M17 13v7" />
        </svg>
      );
    case "agents":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <rect x="4" y="7" width="16" height="12" rx="3" />
          <path d="M12 3v4" />
          <circle cx="9" cy="13" r="1.2" />
          <circle cx="15" cy="13" r="1.2" />
          <path d="M9.5 16.5h5" />
        </svg>
      );
    case "crm":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <circle cx="9" cy="8" r="3.2" />
          <path d="M3.5 19c.6-3.1 2.9-4.8 5.5-4.8s4.9 1.7 5.5 4.8" />
          <circle cx="16.5" cy="9.5" r="2.3" />
          <path d="M16.5 14.5c2 0 3.7 1.2 4.2 3.5" />
        </svg>
      );
    case "lines":
      return (
        <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.75" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
          <path d="M5 4h4l2 5-2.5 1.5a11 11 0 0 0 5 5L15 13l5 2v4a2 2 0 0 1-2 2A15 15 0 0 1 3 6a2 2 0 0 1 2-2Z" />
          <path d="M15 5a4 4 0 0 1 4 4" />
          <path d="M15 2a7 7 0 0 1 7 7" />
        </svg>
      );
  }
}

function isRouteMatch(pathname: string, href: string): boolean {
  if (href === "/consult-v2") {
    return pathname === "/consult-v2" || pathname === "/consult-v2/home";
  }
  return pathname === href || pathname.startsWith(`${href}/`);
}

export function ConsoleShell({ title, topActions, children }: ConsoleShellProps) {
  const pathname = usePathname() ?? "";
  const groups = buildMegaNavGroups();
  const mainGroups = groups.filter((g) => g.placement !== "footer");
  const footerGroups = groups.filter((g) => g.placement === "footer");

  const [openGroupId, setOpenGroupId] = useState<MegaNavGroup["id"] | null>(null);
  const [popoverTop, setPopoverTop] = useState<number>(64);
  const closeTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const shellRef = useRef<HTMLDivElement | null>(null);

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current) {
      clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = setTimeout(() => {
      setOpenGroupId(null);
    }, 150);
  }, [clearCloseTimer]);

  const openForElement = useCallback(
    (groupId: MegaNavGroup["id"], el: HTMLElement | null) => {
      clearCloseTimer();
      if (el) {
        const rect = el.getBoundingClientRect();
        const maxTop = typeof window !== "undefined" ? window.innerHeight - 160 : rect.top;
        setPopoverTop(Math.max(16, Math.min(rect.top, maxTop)));
      }
      setOpenGroupId(groupId);
    },
    [clearCloseTimer],
  );

  useEffect(() => {
    return () => clearCloseTimer();
  }, [clearCloseTimer]);

  useEffect(() => {
    const onKeyDown = (e: globalThis.KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpenGroupId(null);
      }
    };
    const onPointerDown = (e: PointerEvent) => {
      if (shellRef.current && !shellRef.current.contains(e.target as Node)) {
        setOpenGroupId(null);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("pointerdown", onPointerDown);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("pointerdown", onPointerDown);
    };
  }, []);

  const activeOpenGroup = groups.find((g) => g.id === openGroupId) ?? null;

  const handleTriggerClick = (group: MegaNavGroup, e: MouseEvent<HTMLButtonElement>) => {
    if (openGroupId === group.id) {
      setOpenGroupId(null);
    } else {
      openForElement(group.id, e.currentTarget);
    }
  };

  const handleTriggerKeyDown = (group: MegaNavGroup, e: KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (openGroupId === group.id) {
        setOpenGroupId(null);
      } else {
        openForElement(group.id, e.currentTarget);
      }
    } else if (e.key === "Escape") {
      setOpenGroupId(null);
    }
  };

  const renderGroupButton = (group: MegaNavGroup) => {
    const isActive =
      isRouteMatch(pathname, group.href) ||
      group.subItems.some((sub) => isRouteMatch(pathname, sub.href));
    const isOpen = openGroupId === group.id;

    return (
      <button
        key={group.id}
        type="button"
        className={`${styles.navItem} ${isActive ? styles.navItemActive : ""} ${
          isOpen ? styles.navItemOpen : ""
        }`}
        aria-label={group.label}
        aria-expanded={isOpen}
        aria-haspopup="menu"
        title={group.label}
        onMouseEnter={(e) => openForElement(group.id, e.currentTarget)}
        onMouseLeave={scheduleClose}
        onClick={(e) => handleTriggerClick(group, e)}
        onKeyDown={(e) => handleTriggerKeyDown(group, e)}
      >
        <span className={styles.navIcon}>
          <RailIcon id={group.id} />
        </span>
        <span className={styles.navLabel}>{group.label}</span>
      </button>
    );
  };

  return (
    <div className={styles.consoleShell} ref={shellRef}>
      <aside className={styles.sidebar} aria-label="主导航">
        <Link href="/consult-v2" className={styles.brandMark} title="Persona Voice">
          PV
        </Link>
        <nav className={styles.navList}>{mainGroups.map(renderGroupButton)}</nav>
        <div className={styles.sidebarFooter}>
          {footerGroups.map(renderGroupButton)}
          <div className={styles.avatar} title="Persona Voice 工作台">
            AI
          </div>
        </div>
      </aside>

      {activeOpenGroup ? (
        <div
          className={styles.megaPopover}
          style={{ top: `${popoverTop}px` }}
          role="menu"
          aria-label={`${activeOpenGroup.label}二级菜单`}
          onMouseEnter={clearCloseTimer}
          onMouseLeave={scheduleClose}
        >
          <div className={styles.megaHeader}>{activeOpenGroup.label}</div>
          <div className={styles.megaList}>
            {activeOpenGroup.subItems.map((sub) => {
              const subActive = isRouteMatch(pathname, sub.href);
              return (
                <Link
                  key={sub.href}
                  href={sub.href}
                  role="menuitem"
                  className={`${styles.megaLink} ${subActive ? styles.megaLinkActive : ""}`}
                  onClick={() => setOpenGroupId(null)}
                >
                  <span>{sub.label}</span>
                  <span className={styles.megaArrow} aria-hidden="true">
                    →
                  </span>
                </Link>
              );
            })}
          </div>
        </div>
      ) : null}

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
