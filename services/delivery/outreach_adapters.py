"""CCGPT P4 pluggable outreach notification adapters (WeCom / SMS / Webhook) with Mock defaults."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, Protocol

from services.delivery.crm_store import CrmStore

OutreachEvent = Literal["A_intent", "B_intent", "call_finished", "hangup_sms"]


class OutreachAdapter(Protocol):
    channel: str

    def send(self, event: str, payload: dict[str, Any]) -> str:
        ...


class WebhookNotifier(Protocol):
    channel: str

    def send(self, event: str, payload: dict[str, Any]) -> str:
        ...


class WeComNotifier(Protocol):
    channel: str

    def send(self, event: str, payload: dict[str, Any]) -> str:
        ...


class SmsSender(Protocol):
    channel: str

    def send(self, event: str, payload: dict[str, Any]) -> str:
        ...


class MockWebhookNotifier:
    channel = "webhook"

    def send(self, event: str, payload: dict[str, Any]) -> str:
        return f"mock_webhook_ok:{event}"


class MockWeComNotifier:
    channel = "wecom"

    def send(self, event: str, payload: dict[str, Any]) -> str:
        return f"mock_wecom_ok:{event}"


class MockSmsSender:
    channel = "sms"

    def send(self, event: str, payload: dict[str, Any]) -> str:
        return f"mock_sms_ok:{event}"


@dataclass(frozen=True)
class DispatchRecord:
    log_id: str
    channel: str
    event: str
    status: Literal["ok", "failed"]
    detail: str


class OutreachDispatcher:
    """Dispatches outreach events across configured adapters with strict exception isolation."""

    def __init__(
        self,
        store: CrmStore,
        adapters: list[OutreachAdapter] | None = None,
    ) -> None:
        self.store = store
        self.adapters: list[OutreachAdapter] = (
            list(adapters)
            if adapters is not None
            else [MockWeComNotifier(), MockSmsSender(), MockWebhookNotifier()]
        )

    def dispatch(
        self,
        event: OutreachEvent | str,
        payload: dict[str, Any],
    ) -> list[DispatchRecord]:
        records: list[DispatchRecord] = []
        for adapter in self.adapters:
            channel = getattr(adapter, "channel", adapter.__class__.__name__)
            try:
                detail = str(adapter.send(event, payload) or "")
                status: Literal["ok", "failed"] = "ok"
            except Exception as err:  # noqa: BLE001 — isolate adapter failures
                detail = f"{type(err).__name__}: {err}"
                status = "failed"
            saved = self.store.record_outreach_log(
                channel=channel,
                event=event,
                status=status,
                payload=payload,
                detail=detail,
            )
            records.append(
                DispatchRecord(
                    log_id=saved["log_id"],
                    channel=channel,
                    event=event,
                    status=status,
                    detail=detail,
                )
            )
        return records
