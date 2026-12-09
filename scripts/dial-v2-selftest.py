#!/usr/bin/env python
"""Server-side whitelist self-call: login → readiness → dial → transcript + audit timeline.

Same code path as the「真机测试专页」dial button (admin cookie + V2 dial route +
phone console), so it can be run over SSH without a browser:

    .venv-agent/bin/python scripts/dial-v2-selftest.py --call-task call_task.json
    .venv-agent/bin/python scripts/dial-v2-selftest.py --call-task call_task.json --quick-screen
    .venv-agent/bin/python scripts/dial-v2-selftest.py --readiness-only

Reads CONSULTATION_ADMIN_PASSWORD from the project .env (never printed). The
dial route still enforces the server-side whitelist (default 19221659824) and
consent, so this can only ever call the test number.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _load_env_password() -> str:
    try:
        from dotenv import load_dotenv
    except ImportError:  # pragma: no cover
        load_dotenv = None
    if load_dotenv:
        load_dotenv(ROOT / ".env")
    import os
    return os.getenv("CONSULTATION_ADMIN_PASSWORD", "")


class Client:
    def __init__(self, base: str, origin: str) -> None:
        self.base, self.origin, self.token = base.rstrip("/"), origin, ""

    def call(self, method: str, path: str, body: dict | None = None):
        headers = {"Origin": self.origin, "x-consultation": "1"}
        if self.token:
            headers["Cookie"] = f"consultation_session={self.token}"
        data = None
        if body is not None:
            headers["Content-Type"] = "application/json"
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(self.base + path, data=data, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                payload = json.loads(resp.read().decode("utf-8") or "{}")
                return resp.status, payload, resp.headers.get_all("Set-Cookie") or []
        except urllib.error.HTTPError as error:
            try:
                payload = json.loads(error.read().decode("utf-8") or "{}")
            except ValueError:
                payload = {}
            return error.code, payload, []

    def login(self, password: str) -> None:
        status, _, cookies = self.call("POST", "/api/inquiry-v2/login", {"password": password})
        if status != 200:
            raise SystemExit(f"login failed: HTTP {status}")
        for cookie in cookies:
            if cookie.startswith("consultation_session="):
                # Secure cookie over loopback HTTP: keep the token by hand.
                self.token = cookie.split(";", 1)[0].split("=", 1)[1]
        if not self.token:
            raise SystemExit("login ok but no consultation_session cookie")


def _timeline(events: list[dict]) -> None:
    kinds = ("voice.opening_audio", "voice.speech_created", "voice.message", "voice.turn_latency",
             "voice.farewell_detected", "voice.farewell_force_close", "voice.wrapup_due",
             "voice.ending", "voice.closed", "phone.requested")
    for ev in events:
        kind = ev.get("kind", "")
        if kind not in kinds:
            continue
        payload = ev.get("payload") or {}
        at = ev.get("created_at", "")
        if kind == "voice.message":
            text = (payload.get("text") or "")[:70]
            print(f"  {at} {kind:28s} {payload.get('role'):9s}{' [interrupted]' if payload.get('interrupted') else ''} {text}")
        elif kind == "voice.turn_latency":
            print(f"  {at} {kind:28s} {json.dumps(payload, ensure_ascii=False)}")
        else:
            print(f"  {at} {kind:28s} {json.dumps(payload, ensure_ascii=False)[:160]}")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--call-task", help="CallTaskSpec JSON (from compile_call_tasks / the phone page)")
    parser.add_argument("--number", default="19221659824")
    parser.add_argument("--title", default="Zcode 自测 · 19221659824 听音验收")
    parser.add_argument("--quick-screen", action="store_true", help="force call_mode=quick_screen")
    parser.add_argument("--readiness-only", action="store_true")
    parser.add_argument("--timeout", type=int, default=240, help="seconds to wait for the call to finish")
    parser.add_argument("--base", default="http://127.0.0.1:5050")
    parser.add_argument("--origin", default="https://phone.hehaizhao.site")
    args = parser.parse_args()

    client = Client(args.base, args.origin)
    client.login(_load_env_password())
    status, ready, _ = client.call("GET", "/api/inquiry-v2/phone/readiness")
    if status != 200:
        raise SystemExit(f"readiness failed: HTTP {status} {ready}")
    print(f"readiness: dial_enabled={ready.get('dial_enabled')} gateway_online={ready.get('online')} "
          f"busy={ready.get('busy')} reason={ready.get('reason')}")
    for check in ready.get("checks", []):
        print(f"  [{'ok' if check.get('ok') else '!!'}] {check.get('label')} — {check.get('detail')}")
    if args.readiness_only:
        return 0
    if not ready.get("dial_enabled"):
        raise SystemExit("line not ready; aborting before dial")
    if not args.call_task:
        raise SystemExit("--call-task is required")

    call_task = json.loads(Path(args.call_task).read_text(encoding="utf-8"))
    if args.quick_screen:
        call_task["call_mode"] = "quick_screen"
    status, dial, _ = client.call("POST", "/api/inquiry-v2/phone/dial", {
        "number": args.number, "consent": True, "call_task": call_task,
        "title": args.title + ("（30秒初筛）" if args.quick_screen else ""),
    })
    print(f"dial: HTTP {status} {json.dumps(dial, ensure_ascii=False)}")
    if status not in (200, 201) or not dial.get("session_id"):
        return 1
    session_id = dial["session_id"]
    print(f"session_id={session_id}  (接听 {args.number} 即开始验收)")

    deadline = time.time() + args.timeout
    last_count = -1
    status_payload: dict = {}
    while time.time() < deadline:
        time.sleep(2)
        code, status_payload, _ = client.call("GET", f"/api/inquiry-v2/phone/status?session_id={session_id}")
        if code != 200:
            continue
        turns = status_payload.get("transcript") or []
        for turn in turns[last_count + 1:]:
            print(f"  [{turn['speaker']:8s}] {turn['text']}" + ("  (interrupted)" if turn.get("interrupted") else ""))
        last_count = max(last_count, len(turns) - 1)
        state = status_payload.get("phone_state") or status_payload.get("voice_state")
        if status_payload.get("call_result") or state in ("ended", "failed", "closed"):
            break
    result = (status_payload.get("call_result") or {})
    print(f"phone_state={status_payload.get('phone_state')} voice_state={status_payload.get('voice_state')} "
          f"reason={status_payload.get('reason')}")
    if result:
        print(f"call_result: outcome={result.get('call_outcome')} mode={result.get('call_mode')} offers={len(result.get('offers') or [])} "
              f"turns={result.get('turn_count')} duration={result.get('duration_seconds')}s")
    code, events, _ = client.call("GET", f"/api/consult/events?id={session_id}")
    if code == 200 and isinstance(events, list):
        print("timeline:")
        _timeline(events)
    return 0


if __name__ == "__main__":
    sys.exit(main())
