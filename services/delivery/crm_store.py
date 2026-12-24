"""CCGPT P4 CRM Lead Pool, Blacklist, QA Writeback, KB Candidate Review, and Dashboard KPI Store.

Reuses the existing SQLite database managed by ``services.task.runtime.checkpointer.SQLiteCheckpointer``
via the 5 P4 tables:
- ``crm_leads``
- ``crm_blacklist``
- ``redial_jobs``
- ``outreach_logs``
- ``kb_candidates``
"""
from __future__ import annotations

import json
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Literal

from services.task.runtime.checkpointer import SQLiteCheckpointer

VALID_GRADES = ("A", "B", "C", "D", "E", "F")


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="microseconds")


def normalize_phone(raw: str) -> str:
    """Normalize a phone string by stripping whitespace, dashes, parens, and leading China country code."""
    text = (raw or "").strip()
    if not text:
        return ""
    digits = re.sub(r"\D+", "", text)
    if digits.startswith("0086") and len(digits) > 11:
        digits = digits[4:]
    elif digits.startswith("86") and len(digits) == 13:
        digits = digits[2:]
    return digits


@dataclass(frozen=True)
class ImportResult:
    inserted: int
    deduped: int
    blocked: int


class CrmStore:
    """SQLite-backed CRM lead pool, blacklist, KB candidate review pool, and dashboard KPIs."""

    def __init__(self, db_path: str | Path | None = None) -> None:
        self._cp = SQLiteCheckpointer(db_path=db_path)
        self.db_path = self._cp.db_path

    @property
    def conn(self):
        return self._cp.connection

    def close(self) -> None:
        self._cp.close()

    def __enter__(self) -> "CrmStore":
        return self

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Blacklist
    # ------------------------------------------------------------------

    def is_blacklisted(self, phone: str) -> bool:
        norm = normalize_phone(phone)
        if not norm:
            return False
        row = self.conn.execute(
            "SELECT 1 FROM crm_blacklist WHERE phone = ? LIMIT 1",
            (norm,),
        ).fetchone()
        return row is not None

    def set_blacklist(self, phone: str, *, blocked: bool = True, reason: str = "") -> dict[str, Any]:
        norm = normalize_phone(phone)
        if not norm:
            raise ValueError("phone must be non-empty")
        now = _utc_now_iso()
        with self.conn:
            if blocked:
                self.conn.execute(
                    """
                    INSERT INTO crm_blacklist (phone, reason, created_at)
                    VALUES (?, ?, ?)
                    ON CONFLICT(phone) DO UPDATE SET
                        reason = excluded.reason
                    """,
                    (norm, str(reason or ""), now),
                )
            else:
                self.conn.execute("DELETE FROM crm_blacklist WHERE phone = ?", (norm,))
        return {"phone": norm, "blocked": bool(blocked), "reason": str(reason or "")}

    def list_blacklist(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT phone, reason, created_at FROM crm_blacklist ORDER BY created_at DESC, phone ASC"
        ).fetchall()
        return [
            {"phone": r["phone"], "reason": r["reason"], "created_at": r["created_at"]}
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Lead pool import, query, QA writeback
    # ------------------------------------------------------------------

    def import_leads(self, rows: list[dict[str, Any]]) -> ImportResult:
        inserted = 0
        deduped = 0
        blocked = 0
        now = _utc_now_iso()

        with self.conn:
            for row in rows:
                norm = normalize_phone(str(row.get("phone") or ""))
                if not norm:
                    continue
                if self.is_blacklisted(norm):
                    blocked += 1
                    continue
                existing = self.conn.execute(
                    "SELECT phone FROM crm_leads WHERE phone = ?",
                    (norm,),
                ).fetchone()
                if existing is not None:
                    deduped += 1
                    continue
                name = str(row.get("name") or "").strip()
                company = str(row.get("company") or "").strip()
                notes = str(row.get("notes") or "").strip()
                direction = str(row.get("direction") or "outbound").strip()
                if direction not in ("outbound", "inbound"):
                    direction = "outbound"
                source = str(row.get("source") or "import").strip()
                grade = str(row.get("grade") or "").strip().upper()
                if grade not in VALID_GRADES:
                    grade = ""
                tags_json = json.dumps(list(row.get("tags") or []), ensure_ascii=False)
                extracted_json = json.dumps(dict(row.get("extracted_fields") or {}), ensure_ascii=False)
                duration_s = float(row.get("duration_s") or 0.0)
                call_count = int(row.get("call_count") or 0)

                self.conn.execute(
                    """
                    INSERT INTO crm_leads (
                        phone, name, company, notes, grade, tags_json,
                        reason_summary, extracted_json, direction,
                        duration_s, call_count, source, created_at, updated_at,
                        region, carrier, industry, group_id, owner
                    )
                    VALUES (?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        norm,
                        name,
                        company,
                        notes,
                        grade,
                        tags_json,
                        extracted_json,
                        direction,
                        duration_s,
                        call_count,
                        source,
                        now,
                        now,
                        str(row.get("region") or "").strip(),
                        str(row.get("carrier") or "").strip(),
                        str(row.get("industry") or "").strip(),
                        str(row.get("group_id") or "").strip(),
                        str(row.get("owner") or "").strip(),
                    ),
                )
                inserted += 1

        return ImportResult(inserted=inserted, deduped=deduped, blocked=blocked)

    def _row_to_lead(self, row: Any, *, blacklisted: bool = False) -> dict[str, Any]:
        return {
            "phone": row["phone"],
            "name": row["name"],
            "company": row["company"],
            "notes": row["notes"],
            "grade": row["grade"],
            "tags": json.loads(row["tags_json"] or "[]"),
            "reason_summary": row["reason_summary"],
            "extracted_fields": json.loads(row["extracted_json"] or "{}"),
            "direction": row["direction"],
            "duration_s": float(row["duration_s"] or 0.0),
            "call_count": int(row["call_count"] or 0),
            "source": row["source"],
            "stage": row["stage"],
            "owner": row["owner"],
            "follow_status": row["follow_status"],
            "group_id": row["group_id"],
            "region": row["region"],
            "carrier": row["carrier"],
            "industry": row["industry"],
            "blacklisted": blacklisted,
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def get_lead(self, phone: str) -> dict[str, Any] | None:
        norm = normalize_phone(phone)
        if not norm:
            return None
        row = self.conn.execute("SELECT * FROM crm_leads WHERE phone = ?", (norm,)).fetchone()
        if row is None:
            return None
        return self._row_to_lead(row, blacklisted=self.is_blacklisted(norm))

    def list_leads(
        self,
        *,
        grade: str | None = None,
        tag: str | None = None,
        search: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if grade:
            clauses.append("grade = ?")
            params.append(grade.strip().upper())
        if search:
            like = f"%{search.strip()}%"
            clauses.append("(phone LIKE ? OR name LIKE ? OR company LIKE ? OR notes LIKE ?)")
            params.extend([like, like, like, like])
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        rows = self.conn.execute(
            f"SELECT * FROM crm_leads {where_sql} ORDER BY updated_at DESC, phone ASC LIMIT ?",
            tuple(params),
        ).fetchall()
        bl_phones = {
            r["phone"] for r in self.conn.execute("SELECT phone FROM crm_blacklist").fetchall()
        }
        out = [self._row_to_lead(r, blacklisted=r["phone"] in bl_phones) for r in rows]
        if tag:
            wanted = tag.strip()
            out = [lead for lead in out if wanted in lead["tags"]]
        return out

    def apply_qa_result(
        self,
        phone: str,
        *,
        grade: str,
        tags: list[str],
        reason_summary: str,
        extracted_fields: dict[str, Any] | None = None,
        duration_s: float | None = None,
    ) -> dict[str, Any]:
        norm = normalize_phone(phone)
        if not norm:
            raise ValueError("phone must be non-empty")
        clean_grade = (grade or "").strip().upper()
        if clean_grade not in VALID_GRADES:
            raise ValueError(f"invalid QA grade: {grade!r}")
        now = _utc_now_iso()
        tags_list = [str(t).strip() for t in (tags or []) if str(t).strip()]
        tags_json = json.dumps(tags_list, ensure_ascii=False)
        existing = self.conn.execute("SELECT * FROM crm_leads WHERE phone = ?", (norm,)).fetchone()

        with self.conn:
            if existing is None:
                extracted_json = json.dumps(dict(extracted_fields or {}), ensure_ascii=False)
                self.conn.execute(
                    """
                    INSERT INTO crm_leads (
                        phone, name, company, notes, grade, tags_json,
                        reason_summary, extracted_json, direction,
                        duration_s, call_count, source, created_at, updated_at
                    )
                    VALUES (?, '', '', '', ?, ?, ?, ?, 'outbound', ?, 1, 'qa', ?, ?)
                    """,
                    (
                        norm,
                        clean_grade,
                        tags_json,
                        str(reason_summary or ""),
                        extracted_json,
                        float(duration_s or 0.0),
                        now,
                        now,
                    ),
                )
            else:
                merged_extracted = json.loads(existing["extracted_json"] or "{}")
                if extracted_fields:
                    merged_extracted.update(extracted_fields)
                new_duration = float(existing["duration_s"] or 0.0)
                if duration_s is not None and duration_s > 0:
                    new_duration = float(duration_s)
                self.conn.execute(
                    """
                    UPDATE crm_leads
                    SET grade = ?,
                        tags_json = ?,
                        reason_summary = ?,
                        extracted_json = ?,
                        duration_s = ?,
                        call_count = call_count + 1,
                        updated_at = ?
                    WHERE phone = ?
                    """,
                    (
                        clean_grade,
                        tags_json,
                        str(reason_summary or ""),
                        json.dumps(merged_extracted, ensure_ascii=False),
                        new_duration,
                        now,
                        norm,
                    ),
                )

        lead = self.get_lead(norm)
        assert lead is not None
        return lead

    # ------------------------------------------------------------------
    # KB Candidates Review Pool
    # ------------------------------------------------------------------

    def add_kb_candidate(
        self,
        question: str,
        *,
        session_id: str = "",
        answer_draft: str = "",
    ) -> dict[str, Any]:
        q = str(question or "").strip()
        if not q:
            raise ValueError("question must be non-empty")
        cid = f"kbc_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO kb_candidates (
                    candidate_id, session_id, question, answer_draft, status, created_at, reviewed_at
                )
                VALUES (?, ?, ?, ?, 'pending', ?, NULL)
                """,
                (cid, str(session_id or ""), q, str(answer_draft or ""), now),
            )
        return {
            "candidate_id": cid,
            "session_id": str(session_id or ""),
            "question": q,
            "answer_draft": str(answer_draft or ""),
            "status": "pending",
            "created_at": now,
            "reviewed_at": None,
        }

    def list_kb_candidates(self, *, status: str | None = None) -> list[dict[str, Any]]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM kb_candidates WHERE status = ? ORDER BY created_at DESC, candidate_id ASC",
                (status.strip(),),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM kb_candidates ORDER BY created_at DESC, candidate_id ASC"
            ).fetchall()
        return [
            {
                "candidate_id": r["candidate_id"],
                "session_id": r["session_id"],
                "question": r["question"],
                "answer_draft": r["answer_draft"],
                "status": r["status"],
                "created_at": r["created_at"],
                "reviewed_at": r["reviewed_at"],
            }
            for r in rows
        ]

    def review_kb_candidate(
        self,
        candidate_id: str,
        action: Literal["approve", "reject"],
    ) -> dict[str, Any]:
        if action not in ("approve", "reject"):
            raise ValueError(f"invalid action: {action!r}")
        new_status = "approved" if action == "approve" else "rejected"
        now = _utc_now_iso()
        with self.conn:
            cur = self.conn.execute(
                "UPDATE kb_candidates SET status = ?, reviewed_at = ? WHERE candidate_id = ?",
                (new_status, now, candidate_id),
            )
            if cur.rowcount == 0:
                raise KeyError(f"kb_candidate not found: {candidate_id}")
        row = self.conn.execute(
            "SELECT * FROM kb_candidates WHERE candidate_id = ?",
            (candidate_id,),
        ).fetchone()
        return {
            "candidate_id": row["candidate_id"],
            "session_id": row["session_id"],
            "question": row["question"],
            "answer_draft": row["answer_draft"],
            "status": row["status"],
            "created_at": row["created_at"],
            "reviewed_at": row["reviewed_at"],
        }

    def list_published_kb(self) -> list[dict[str, Any]]:
        return self.list_kb_candidates(status="approved")

    # ------------------------------------------------------------------
    # Read helpers for redial_jobs & outreach_logs
    # ------------------------------------------------------------------

    def list_redial_jobs(self, *, status: str | None = None, limit: int = 200) -> list[dict[str, Any]]:
        if status:
            rows = self.conn.execute(
                "SELECT * FROM redial_jobs WHERE status = ? ORDER BY scheduled_at ASC, job_id ASC LIMIT ?",
                (status, int(limit)),
            ).fetchall()
        else:
            rows = self.conn.execute(
                "SELECT * FROM redial_jobs ORDER BY scheduled_at ASC, job_id ASC LIMIT ?",
                (int(limit),),
            ).fetchall()
        return [
            {
                "job_id": r["job_id"],
                "phone": r["phone"],
                "grade": r["grade"],
                "attempt": int(r["attempt"]),
                "scheduled_at": r["scheduled_at"],
                "status": r["status"],
                "dry_run": bool(r["dry_run"]),
                "reason": r["reason"],
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def record_outreach_log(
        self,
        *,
        channel: str,
        event: str,
        status: str,
        payload: dict[str, Any] | None = None,
        detail: str = "",
    ) -> dict[str, Any]:
        log_id = f"out_{uuid.uuid4().hex[:12]}"
        now = _utc_now_iso()
        payload_json = json.dumps(payload or {}, ensure_ascii=False, default=str)
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO outreach_logs (log_id, channel, event, status, payload_json, detail, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (log_id, channel, event, status, payload_json, str(detail or ""), now),
            )
        return {
            "log_id": log_id,
            "channel": channel,
            "event": event,
            "status": status,
            "payload": payload or {},
            "detail": str(detail or ""),
            "created_at": now,
        }

    def list_outreach_logs(self, *, limit: int = 100) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM outreach_logs ORDER BY created_at DESC, log_id ASC LIMIT ?",
            (int(limit),),
        ).fetchall()
        return [
            {
                "log_id": r["log_id"],
                "channel": r["channel"],
                "event": r["event"],
                "status": r["status"],
                "payload": json.loads(r["payload_json"] or "{}"),
                "detail": r["detail"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    # ------------------------------------------------------------------
    # Dashboard KPIs
    # ------------------------------------------------------------------

    def compute_dashboard_kpis(
        self,
        *,
        direction: Literal["outbound", "inbound"] = "outbound",
    ) -> dict[str, Any]:
        dir_val = "inbound" if direction == "inbound" else "outbound"
        rows = self.conn.execute(
            "SELECT grade, duration_s, call_count FROM crm_leads WHERE direction = ?",
            (dir_val,),
        ).fetchall()
        grades: dict[str, int] = {g: 0 for g in VALID_GRADES}
        connected_count = 0
        total_duration = 0.0
        duration_samples = 0

        for r in rows:
            g = (r["grade"] or "").strip().upper()
            if g in grades:
                grades[g] += 1
            if int(r["call_count"] or 0) > 0:
                connected_count += 1
            dur = float(r["duration_s"] or 0.0)
            if dur > 0:
                total_duration += dur
                duration_samples += 1

        avg_duration = round(total_duration / duration_samples, 1) if duration_samples else 0.0

        active_tasks = self.conn.execute("SELECT COUNT(*) AS c FROM inquiry_tasks").fetchone()["c"]
        return {
            "direction": dir_val,
            "connected_count": connected_count,
            "avg_duration_s": avg_duration,
            "active_agents": int(active_tasks or 0),
            "grades": grades,
        }

    # ------------------------------------------------------------------
    # S4: advanced filters, saved filters, stage flow, report, campaign push
    # ------------------------------------------------------------------

    _SCALAR_FILTER_COLUMNS = ("grade", "region", "carrier", "industry", "stage", "group_id", "owner", "source")
    STAGE_TRANSITIONS: dict[str, tuple[str, ...]] = {
        "pool": ("following",),
        "following": ("quoted", "signed", "return_to_pool"),
        "quoted": ("following", "signed", "return_to_pool"),
        "signed": ("return_to_pool",),
    }
    FUNNEL_STAGES = ("pool", "following", "quoted", "signed")

    def filter_leads(self, spec: dict[str, Any], *, limit: int = 500) -> list[dict[str, Any]]:
        """Include / exclude advanced filter. Column names come from a whitelist; values are bound params."""
        clauses: list[str] = []
        params: list[Any] = []
        for mode in ("include", "exclude"):
            block = (spec or {}).get(mode) or {}
            negate = mode == "exclude"
            for field, raw_values in block.items():
                values = [str(v) for v in (raw_values or []) if str(v) != ""]
                if not values:
                    continue
                marks = ",".join("?" for _ in values)
                if field == "tags":
                    expr = f"EXISTS (SELECT 1 FROM json_each(crm_leads.tags_json) WHERE value IN ({marks}))"
                elif field in self._SCALAR_FILTER_COLUMNS:
                    expr = f"crm_leads.{field} IN ({marks})"
                else:
                    raise ValueError(f"unsupported_filter_field:{field}")
                clauses.append(f"NOT ({expr})" if negate else expr)
                params.extend(values)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(int(limit))
        rows = self.conn.execute(
            f"SELECT * FROM crm_leads {where_sql} ORDER BY phone ASC LIMIT ?",
            tuple(params),
        ).fetchall()
        bl = {r["phone"] for r in self.conn.execute("SELECT phone FROM crm_blacklist").fetchall()}
        return [self._row_to_lead(r, blacklisted=r["phone"] in bl) for r in rows]

    def save_filter(self, name: str, spec: dict[str, Any], *, filter_id: str | None = None) -> dict[str, Any]:
        clean = str(name or "").strip()
        if not clean:
            raise ValueError("filter name is required")
        fid = (filter_id or "").strip() or f"flt_{uuid.uuid4().hex[:10]}"
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                """
                INSERT INTO crm_saved_filters (filter_id, name, spec_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(filter_id) DO UPDATE SET
                    name = excluded.name, spec_json = excluded.spec_json, updated_at = excluded.updated_at
                """,
                (fid, clean, json.dumps(spec or {}, ensure_ascii=False), now, now),
            )
        return {"filter_id": fid, "name": clean, "spec": spec or {}, "updated_at": now}

    def list_filters(self) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM crm_saved_filters ORDER BY updated_at DESC, filter_id ASC"
        ).fetchall()
        return [
            {
                "filter_id": r["filter_id"],
                "name": r["name"],
                "spec": json.loads(r["spec_json"] or "{}"),
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]

    def run_saved_filter(self, filter_id: str) -> list[dict[str, Any]]:
        row = self.conn.execute(
            "SELECT spec_json FROM crm_saved_filters WHERE filter_id = ?", (filter_id,)
        ).fetchone()
        if row is None:
            raise KeyError(f"saved filter not found: {filter_id}")
        return self.filter_leads(json.loads(row["spec_json"] or "{}"))

    def update_stage(
        self,
        phone: str,
        to_stage: str,
        *,
        owner: str = "",
        note: str = "",
    ) -> dict[str, Any]:
        norm = normalize_phone(phone)
        row = self.conn.execute("SELECT stage, owner FROM crm_leads WHERE phone = ?", (norm,)).fetchone()
        if row is None:
            raise KeyError(f"lead not found: {phone}")
        from_stage = row["stage"] or "pool"
        if to_stage not in self.STAGE_TRANSITIONS.get(from_stage, ()):
            raise ValueError("invalid_stage_transition")
        new_stage = "pool" if to_stage == "return_to_pool" else to_stage
        new_owner = "" if to_stage == "return_to_pool" else (owner or row["owner"])
        now = _utc_now_iso()
        with self.conn:
            self.conn.execute(
                "UPDATE crm_leads SET stage = ?, owner = ?, follow_status = ?, updated_at = ? WHERE phone = ?",
                (new_stage, new_owner, to_stage, now, norm),
            )
            self.conn.execute(
                """
                INSERT INTO crm_follow_logs (phone, from_stage, to_stage, owner, note, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (norm, from_stage, to_stage, new_owner, str(note or ""), now),
            )
        lead = self.get_lead(norm)
        assert lead is not None
        return lead

    def list_follow_logs(self, phone: str) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM crm_follow_logs WHERE phone = ? ORDER BY id ASC",
            (normalize_phone(phone),),
        ).fetchall()
        return [
            {
                "id": int(r["id"]),
                "phone": r["phone"],
                "from_stage": r["from_stage"],
                "to_stage": r["to_stage"],
                "owner": r["owner"],
                "note": r["note"],
                "created_at": r["created_at"],
            }
            for r in rows
        ]

    def compute_crm_report(self, *, goal_target: int = 10) -> dict[str, Any]:
        """8-item briefing, alerts, sales funnel and goal progress. Empty DB yields all zeros."""
        stage_counts = {s: 0 for s in self.FUNNEL_STAGES}
        for r in self.conn.execute("SELECT stage, COUNT(*) AS c FROM crm_leads GROUP BY stage").fetchall():
            if r["stage"] in stage_counts:
                stage_counts[r["stage"]] = int(r["c"])
        total = sum(stage_counts.values())
        grade_a = int(
            self.conn.execute("SELECT COUNT(*) AS c FROM crm_leads WHERE grade = 'A'").fetchone()["c"]
        )
        blacklist_n = int(self.conn.execute("SELECT COUNT(*) AS c FROM crm_blacklist").fetchone()["c"])
        signed = stage_counts["signed"]
        sign_rate = round(signed * 100.0 / total, 1) if total > 0 else 0.0
        briefing = [
            {"key": "total", "label": "线索总数", "value": total},
            {"key": "pool", "label": "公海线索", "value": stage_counts["pool"]},
            {"key": "following", "label": "跟进中", "value": stage_counts["following"]},
            {"key": "quoted", "label": "已报价", "value": stage_counts["quoted"]},
            {"key": "signed", "label": "签约客户", "value": signed},
            {"key": "sign_rate", "label": "签约转化率(%)", "value": sign_rate},
            {"key": "grade_a", "label": "A级意向", "value": grade_a},
            {"key": "blacklist", "label": "黑名单数", "value": blacklist_n},
        ]
        funnel = [
            {
                "stage": s,
                "count": stage_counts[s],
                "rate": round(stage_counts[s] * 100.0 / total, 1) if total > 0 else 0.0,
            }
            for s in self.FUNNEL_STAGES
        ]
        stale_cutoff = datetime.now(timezone.utc).timestamp() - 7 * 86400
        expiring = 0
        for r in self.conn.execute("SELECT updated_at FROM crm_leads WHERE stage = 'following'").fetchall():
            try:
                if datetime.fromisoformat(r["updated_at"]).timestamp() < stale_cutoff:
                    expiring += 1
            except ValueError:
                continue
        target = max(int(goal_target), 1)
        return {
            "briefing": briefing,
            "alerts": {
                "pending_follow": stage_counts["following"],
                "expected_deals": stage_counts["quoted"],
                "expiring": expiring,
            },
            "funnel": funnel,
            "goal_progress": {
                "target": target,
                "achieved": signed,
                "percent": min(100.0, round(signed * 100.0 / target, 1)),
            },
        }

    def push_to_campaign(self, campaign_id: str, phones: list[str]) -> dict[str, Any]:
        """Push selected leads into an S2 campaign; blacklisted numbers are skipped."""
        from services.task.campaign_store import create_campaign, get_campaign

        camp = get_campaign(campaign_id, cp=self._cp)
        if camp is None:
            raise KeyError(f"campaign not found: {campaign_id}")
        existing = {normalize_phone(str(l.get("phone", ""))) for l in camp["leads"]}
        leads = list(camp["leads"])
        added = 0
        skipped = 0
        for raw in phones:
            norm = normalize_phone(str(raw))
            if not norm or norm in existing:
                continue
            if self.is_blacklisted(norm):
                skipped += 1
                continue
            lead = self.get_lead(norm)
            if lead is None:
                continue
            leads.append({"phone": norm, "name": lead["name"]})
            existing.add(norm)
            added += 1
        if added:
            create_campaign(
                name=camp["name"],
                agent_id=camp["agent_id"],
                group_id=camp["group_id"],
                leads=leads,
                is_test=camp["is_test"],
                dry_run=camp["dry_run"],
                config=camp["config"],
                campaign_id=campaign_id,
                cp=self._cp,
            )
        return {"added": added, "skipped_blacklist": skipped}
