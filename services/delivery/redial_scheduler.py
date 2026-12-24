"""CCGPT P4 D-grade scheduled redialer with quiet-hour deferral, blacklist guard, and dry_run gate."""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from services.delivery.crm_store import CrmStore, normalize_phone


@dataclass(frozen=True)
class RedialPolicy:
    max_retries: int = 3
    delay_minutes: int = 120
    quiet_start_hour: int = 21
    quiet_end_hour: int = 9
    dry_run: bool = True


@dataclass(frozen=True)
class RedialJob:
    job_id: str
    phone: str
    grade: str
    attempt: int
    scheduled_at: datetime
    status: str
    dry_run: bool
    reason: str = ""


def _adjust_for_quiet_hours(target: datetime, policy: RedialPolicy) -> datetime:
    """Defer any timestamp falling in quiet hours [quiet_start_hour, quiet_end_hour) to >= quiet_end_hour."""
    hour = target.hour
    if policy.quiet_start_hour > policy.quiet_end_hour:
        # Overnight quiet window (e.g. 21:00 -> 09:00)
        if hour >= policy.quiet_start_hour:
            next_day = target.date() + timedelta(days=1)
            return datetime(
                next_day.year,
                next_day.month,
                next_day.day,
                policy.quiet_end_hour,
                0,
                tzinfo=target.tzinfo,
            )
        if hour < policy.quiet_end_hour:
            return datetime(
                target.year,
                target.month,
                target.day,
                policy.quiet_end_hour,
                0,
                tzinfo=target.tzinfo,
            )
    return target


class RedialScheduler:
    """Schedules and claims D-grade redial jobs safely (dry_run=True by default)."""

    def __init__(self, store: CrmStore, policy: RedialPolicy | None = None) -> None:
        self.store = store
        self.policy = policy or RedialPolicy()

    def schedule_from_qa(
        self,
        phone: str,
        grade: str,
        *,
        now: datetime,
        reason: str = "",
    ) -> RedialJob | None:
        norm = normalize_phone(phone)
        if not norm:
            return None
        if (grade or "").strip().upper() != "D":
            return None
        # Hard guard #2: block blacklisted numbers at enqueue time.
        if self.store.is_blacklisted(norm):
            return None

        existing_count = self.store.conn.execute(
            "SELECT COUNT(*) AS c FROM redial_jobs WHERE phone = ?",
            (norm,),
        ).fetchone()["c"]
        attempt = int(existing_count or 0) + 1
        if attempt > self.policy.max_retries:
            return None

        candidate = now + timedelta(minutes=self.policy.delay_minutes)
        scheduled_dt = _adjust_for_quiet_hours(candidate, self.policy)
        # Ensure quiet-hour checks on `now` itself also don't result in an immediate overnight slot
        if _adjust_for_quiet_hours(now, self.policy) != now:
            base_window = _adjust_for_quiet_hours(now, self.policy)
            if scheduled_dt < base_window:
                scheduled_dt = base_window

        job_id = f"rd_{uuid.uuid4().hex[:12]}"
        now_iso = now.astimezone(timezone.utc).isoformat(timespec="microseconds")
        sched_iso = scheduled_dt.astimezone(timezone.utc).isoformat(timespec="microseconds")
        job_reason = reason or "grade_D_followup"

        with self.store.conn:
            self.store.conn.execute(
                """
                INSERT INTO redial_jobs (
                    job_id, phone, grade, attempt, scheduled_at,
                    status, dry_run, reason, created_at, updated_at
                )
                VALUES (?, ?, 'D', ?, ?, 'scheduled', ?, ?, ?, ?)
                """,
                (
                    job_id,
                    norm,
                    attempt,
                    sched_iso,
                    1 if self.policy.dry_run else 0,
                    job_reason,
                    now_iso,
                    now_iso,
                ),
            )

        return RedialJob(
            job_id=job_id,
            phone=norm,
            grade="D",
            attempt=attempt,
            scheduled_at=scheduled_dt,
            status="scheduled",
            dry_run=self.policy.dry_run,
            reason=job_reason,
        )

    def claim_due_jobs(self, now: datetime) -> list[RedialJob]:
        now_utc = now.astimezone(timezone.utc)
        now_iso = now_utc.isoformat(timespec="microseconds")
        rows = self.store.conn.execute(
            """
            SELECT * FROM redial_jobs
            WHERE status = 'scheduled' AND scheduled_at <= ?
            ORDER BY scheduled_at ASC, job_id ASC
            """,
            (now_iso,),
        ).fetchall()

        claimed: list[RedialJob] = []
        with self.store.conn:
            for r in rows:
                phone = r["phone"]
                job_id = r["job_id"]
                # Hard guard #3: re-check blacklist at claim time.
                if self.store.is_blacklisted(phone):
                    self.store.conn.execute(
                        "UPDATE redial_jobs SET status = 'blocked', reason = ?, updated_at = ? WHERE job_id = ?",
                        ("blacklisted_at_claim", now_iso, job_id),
                    )
                    continue

                dry_run = bool(r["dry_run"])
                new_status = "claimed_dry_run" if dry_run else "claimed"
                self.store.conn.execute(
                    "UPDATE redial_jobs SET status = ?, updated_at = ? WHERE job_id = ?",
                    (new_status, now_iso, job_id),
                )
                claimed.append(
                    RedialJob(
                        job_id=job_id,
                        phone=phone,
                        grade=r["grade"],
                        attempt=int(r["attempt"]),
                        scheduled_at=datetime.fromisoformat(r["scheduled_at"]),
                        status=new_status,
                        dry_run=dry_run,
                        reason=r["reason"],
                    )
                )
        return claimed
