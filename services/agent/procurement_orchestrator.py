"""ReAct-style outline orchestrator for procurement phone calls (M3).

动态问题大纲的通话中编排层：听每轮用户转写 → 用便宜的文本 LLM 抽取
「哪些问题拿到了答案」→ 维护问题清单状态 → 在轮次之间把进度注回实时
会话，让模型自然衔接、优先问未完成的题。全异步尽力而为：任何一步失败
只跳过一次更新，绝不影响音频链路。
"""
import asyncio
import json
import os
import time

import aiohttp

EXTRACT_PROMPT = """你是采购电话的进度记录员。给你问题清单的当前状态和最近对话，汇报每个问题的最新完成情况。
只输出JSON：{"updates":[{"id":"Q1","status":"answered|partial|pending|skipped","evidence":"供应商原话关键句，40字内"}],"focus_next":"下一题id或空串"}
规则：供应商明确说出目标信息才算 answered；含糊、只答一半算 partial；对方明确拒答或明确说无关算 skipped；还没聊到保持 pending。evidence 必须是对方说过的原话片段，不要编造。
每轮都要输出：所有非 pending 的题目（answered/partial/skipped）都要出现在 updates 里，即使之前已汇报过（幂等，照实再报）；对方给出的任何产品信息（型号、参数、能力、价格、交期）都属于对应题目的进展，不要因为对方没被追问就算没聊到。对话里没有任何实质进展时 updates 才允许为空数组。focus_next 填下一个最该问的未完成题。"""

STATUSES = ("answered", "partial", "pending", "skipped")


class QuestionOutline:
    """大纲清单 + 逐题状态机（Observe/Update 的载体）。"""

    def __init__(self, raw):
        if isinstance(raw, str):
            raw = json.loads(raw)
        questions = raw.get("questions") if isinstance(raw, dict) else None
        if not isinstance(questions, list) or not questions:
            raise ValueError("outline_questions_missing")
        self.items = []
        for i, q in enumerate(questions):
            if not isinstance(q, dict):
                continue
            qid = str(q.get("id") or f"Q{i+1}")
            variants = q.get("ask_variants")
            goal = str(q.get("goal") or "").strip()[:80]
            self.items.append({
                "id": qid, "goal": goal,
                "asks": [str(a)[:80] for a in variants] if isinstance(variants, list) else [],
                "status": "pending", "evidence": "",
            })
        if not self.items:
            raise ValueError("outline_questions_missing")

    def snapshot(self):
        return "\n".join(
            f"{x['id']}[{x['status']}]: {x['goal']}" + (f" 已得:{x['evidence']}" if x["evidence"] else "")
            for x in self.items)

    def apply(self, updates):
        """套用抽取结果；有实质变化返回 True。"""
        changed = False
        index = {x["id"]: x for x in self.items}
        for u in updates or []:
            if not isinstance(u, dict):
                continue
            item = index.get(str(u.get("id") or ""))
            status = u.get("status")
            if not item or status not in STATUSES:
                continue
            evidence = str(u.get("evidence") or "").strip()[:60]
            if item["status"] != status or (evidence and item["evidence"] != evidence):
                item["status"] = status
                item["evidence"] = evidence or item["evidence"]
                changed = True
        return changed

    def progress_text(self):
        done = sum(1 for x in self.items if x["status"] in ("answered", "partial"))
        lines = "\n".join(
            f"{x['id']}[{x['status']}] {x['goal']}" + (f"（对方已说：{x['evidence']}）" if x["evidence"] else "")
            for x in self.items)
        return (f"【通话进度（后台核对结果，仅供你衔接话头，禁止念出）】\n"
                f"已完成 {done}/{len(self.items)}：\n{lines}\n"
                "接下来优先问未完成的题；对方主动给出重要信息时先接住，再自然回到未完成的题；"
                "跳过或拒答的题不要反复追问。")


class ProcurementOrchestrator:
    """Think/Act：每轮转写后异步抽取槽位，节流注回 session。"""

    def __init__(self, outline, base_instructions, audit=None):
        self.outline = QuestionOutline(outline)
        self.base = base_instructions or ""
        self.audit = audit
        self.on_instructions = None  # async (instructions_text) -> None，由 agent.py 接线
        self.pending = None  # in-flight extraction task
        self.turns = []      # 最近 (role, text)
        self.last_push = 0.0
        self.enabled = True
        self.pushed = 0
        self.dirty = False  # 进度有实质变化且尚未被消费（pipeline 路线由 llm_node 读取）

    # ---- 消费接口 ----
    def pop_progress(self):
        """pipeline 路线：下一轮生成前读取一次最新进度；没变化返回 None。"""
        if not self.dirty:
            return None
        self.dirty = False
        return self.outline.progress_text()

    def wrapup_text(self):
        """收尾前强制核对：列出仍未完成的题，供结束语点名「后续补问」。"""
        left = [x for x in self.outline.items if x["status"] in ("pending", "partial")]
        if not left:
            return "所有问题都已问到。"
        return "还没问到的题：" + "、".join(f"{x['id']} {x['goal']}" for x in left) + "。"

    # ---- Observe ----
    def on_user_transcript(self, text):
        """用户转写完成回调（可与 explicit_end 检测链式）。"""
        text = (text or "").strip()
        if not text or not self.enabled:
            return
        self.turns.append(("对方", text[:200]))
        if len(self.turns) > 8:
            self.turns.pop(0)
        if self.pending and not self.pending.done():
            return  # 上一轮抽取还在路上，跳过本轮（清单允许滞后一轮）
        self.pending = asyncio.create_task(self._extract())

    def note_assistant(self, text):
        text = (text or "").strip()
        if text:
            self.turns.append(("我", text[:160]))
            if len(self.turns) > 8:
                self.turns.pop(0)

    # ---- Think ----
    async def _llm(self, content):
        base = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com/v1")
        key = os.getenv("DASHSCOPE_API_KEY") or os.getenv("DEEPSEEK_API_KEY")
        if not key:
            raise RuntimeError("orchestrator_llm_key_missing")
        async with aiohttp.ClientSession() as http:
            async with http.post(
                base + "/chat/completions",
                json={
                    "model": os.getenv("LLM_MODEL", "qwen-flash"),
                    "messages": [
                        {"role": "system", "content": EXTRACT_PROMPT},
                        {"role": "user", "content": content},
                    ],
                    "response_format": {"type": "json_object"},
                    "temperature": 0.2,
                    "max_tokens": 600,
                },
                headers={"Authorization": "Bearer " + key},
                timeout=aiohttp.ClientTimeout(total=20),
            ) as r:
                if r.status != 200:
                    raise RuntimeError(f"orchestrator_llm_status_{r.status}")
                data = await r.json()
        return json.loads(data["choices"][0]["message"]["content"])

    async def _extract(self):
        try:
            await asyncio.sleep(2.5)  # 让本轮 AI 口播先跑，避免与打断窗口竞争
            transcript = "\n".join(f"{role}：{text}" for role, text in self.turns[-6:])
            data = await self._llm(
                f"问题清单：\n{self.outline.snapshot()}\n\n最近对话：\n{transcript}")
            updates = data.get("updates") if isinstance(data, dict) else None
            changed = self.outline.apply(updates)
            if self.audit:
                self.audit("flow.turn", {"at": time.time(),
                    "updates": json.dumps(updates or [], ensure_ascii=False)[:300],
                    "changed": changed})
            # ---- Update / Act ----
            if changed:
                self.dirty = True
                # 进度事件每次变化都落库（Web 清单进度读取它）；注回模型仍按 12s 节流。
                if self.audit:
                    self.audit("flow.updated", {"at": time.time(), "pushed": self.pushed,
                        "states": self.outline.snapshot()[:1000]})
                if self.on_instructions and time.monotonic() - self.last_push >= 12:
                    self.last_push = time.monotonic()
                    self.pushed += 1
                    self.dirty = False
                    await self.on_instructions(self.base + "\n\n" + self.outline.progress_text())
        except Exception as e:  # 尽力而为：抽取失败只少一次进度更新
            if self.audit:
                self.audit("flow.error", {"at": time.time(), "reason": str(e)[:100]})

    async def aclose(self):
        self.enabled = False
        if self.pending:
            try:
                await asyncio.wait_for(asyncio.shield(self.pending), timeout=6)
            except Exception:
                self.pending.cancel()
