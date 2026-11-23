import asyncio
import json
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'services/agent'))
from procurement_orchestrator import ProcurementOrchestrator, QuestionOutline, EXTRACT_PROMPT

OUTLINE = {'questions': [
    {'id': 'Q1', 'goal': '确认主推型号', 'ask_variants': ['能否推荐一下？', '主打哪款？']},
    {'id': 'Q2', 'goal': '标准交期', 'ask_variants': ['交期多少天？']},
    {'id': 'Q3', 'goal': '寿命口径', 'ask_variants': ['寿命怎么测的？']},
], 'wrapup': '型号、交期、寿命口径'}


class OutlineTest(unittest.TestCase):
    def test_parses_string_and_dict_and_rejects_garbage(self):
        self.assertEqual(len(QuestionOutline(OUTLINE).items), 3)
        self.assertEqual(len(QuestionOutline(json.dumps(OUTLINE)).items), 3)
        for bad in (None, {}, {'questions': []}, 'not json'):
            with self.assertRaises(Exception):
                QuestionOutline(bad)

    def test_apply_tracks_states_and_evidence(self):
        outline = QuestionOutline(OUTLINE)
        self.assertFalse(outline.apply([]))
        self.assertFalse(outline.apply([{'id': 'Q9', 'status': 'answered'}, None, {}]))
        self.assertTrue(outline.apply([{'id': 'Q1', 'status': 'answered', 'evidence': '主打 CSG-2UK'}]))
        self.assertEqual(outline.items[0]['status'], 'answered')
        self.assertIn('主打 CSG-2UK', outline.progress_text())
        # 同样输入再次应用：无实质变化
        self.assertFalse(outline.apply([{'id': 'Q1', 'status': 'answered', 'evidence': '主打 CSG-2UK'}]))

    def test_progress_text_carries_counts_and_rules(self):
        text = QuestionOutline(OUTLINE).progress_text()
        self.assertIn('已完成 0/3', text)
        self.assertIn('禁止念出', text)
        self.assertIn('Q3[pending]', QuestionOutline(OUTLINE).snapshot())


class OrchestratorTest(unittest.TestCase):
    def _make(self, fake_llm, pushes):
        o = ProcurementOrchestrator(OUTLINE, 'BASE', audit=lambda a, payload=None: pushes.append((a, payload)))
        o.on_instructions = lambda text: pushes.append(('instructions', text)) or asyncio.sleep(0)
        async def noop_sleep(_): return
        o._llm = fake_llm
        return o

    def test_finished_turn_triggers_injection_with_progress(self):
        async def fake_llm(content):
            return {'updates': [{'id': 'Q1', 'status': 'answered', 'evidence': '主打CSG'}], 'focus_next': 'Q2'}
        pushes = []
        o = self._make(fake_llm, pushes)

        async def run():
            o.on_user_transcript('我们主打的是 CSG 系列')
            await o.pending
        asyncio.run(run())
        kinds = [k for k, _ in pushes]
        self.assertIn('flow.turn', kinds)
        self.assertIn('instructions', kinds)
        instructions = next(p for k, p in pushes if k == 'instructions')
        self.assertTrue(instructions.startswith('BASE'))
        self.assertIn('已完成 1/3', instructions)

    def test_throttles_second_push_within_window(self):
        calls = {'n': 0}
        async def fake_llm(content):
            calls['n'] += 1
            return {'updates': [{'id': f'Q{calls["n"]}', 'status': 'answered', 'evidence': f'证{calls["n"]}'}]}
        pushes = []
        o = self._make(fake_llm, pushes)

        async def run():
            o.on_user_transcript('第一轮回答')
            await o.pending
            o.on_user_transcript('第二轮回答')
            await o.pending  # 12 秒节流窗口内：不二次注入
        asyncio.run(run())
        self.assertEqual([k for k, _ in pushes].count('instructions'), 1)

    def test_llm_failure_only_audits_and_survives(self):
        async def fake_llm(content):
            raise RuntimeError('boom')
        pushes = []
        o = self._make(fake_llm, pushes)

        async def run():
            o.on_user_transcript('随便说点啥')
            await o.pending
        asyncio.run(run())
        self.assertIn('flow.error', [k for k, _ in pushes])
        self.assertNotIn('instructions', [k for k, _ in pushes])

    def test_no_change_no_push(self):
        async def fake_llm(content):
            return {'updates': [{'id': 'Q1', 'status': 'pending'}]}
        pushes = []
        o = self._make(fake_llm, pushes)

        async def run():
            o.on_user_transcript('还没聊到那题')
            await o.pending
        asyncio.run(run())
        self.assertNotIn('instructions', [k for k, _ in pushes])

    def test_close_cancels_pending(self):
        async def slow_llm(content):
            await asyncio.sleep(30)
            return {}
        o = self._make(slow_llm, [])

        async def run():
            o.on_user_transcript('长任务')
            await asyncio.sleep(0.05)
            await o.aclose()
        asyncio.run(run())
        self.assertFalse(o.enabled)


if __name__ == '__main__':
    unittest.main()


class ConsumeTest(unittest.TestCase):
    def _make(self, fake_llm):
        o = ProcurementOrchestrator(OUTLINE, 'BASE', audit=lambda a, payload=None: None)
        o._llm = fake_llm
        return o

    def test_pop_progress_is_dirty_once_per_change(self):
        async def fake_llm(content):
            return {'updates': [{'id': 'Q1', 'status': 'answered', 'evidence': '主打CSG'}]}
        o = self._make(fake_llm)
        self.assertIsNone(o.pop_progress())
        async def run():
            o.on_user_transcript('主打 CSG')
            await o.pending
        asyncio.run(run())
        first = o.pop_progress()
        self.assertIsNotNone(first)
        self.assertIn('已完成 1/3', first)
        # 没有新变化：不再重复注入
        self.assertIsNone(o.pop_progress())

    def test_wrapup_text_lists_unfinished(self):
        o = self._make(None)
        text = o.wrapup_text()
        self.assertIn('Q1', text)
        self.assertIn('Q3', text)
        o.outline.apply([{'id': 'Q1', 'status': 'answered'}, {'id': 'Q2', 'status': 'skipped'}])
        text = o.wrapup_text()
        self.assertNotIn('Q1 ', text)
        self.assertNotIn('Q2 ', text)
        self.assertIn('Q3', text)
        o.outline.apply([{'id': 'Q3', 'status': 'answered'}])
        self.assertTrue(o.wrapup_text().startswith('所有问题'))


class WrapupInstructionTest(unittest.TestCase):
    def test_wrapup_mentions_pending_items_only_when_left(self):
        from consultation_voice import VoiceController
        c = VoiceController.__new__(VoiceController)
        c.orchestrator = None
        self.assertNotIn('后续再向您补问', c.wrapup_instructions())
        self.assertTrue(c.wrapup_instructions().startswith('电话即将到达时长上限。'))
        self.assertTrue(c.wrapup_instructions(operator_end=True).startswith('业务方请求结束。'))

        class O:
            def wrapup_text(self):
                return '还没问到的题：Q3 寿命口径。'
        c.orchestrator = O()
        self.assertIn('后续再向您补问', c.wrapup_instructions())

    def test_phone_deadline_never_extends(self):
        from consultation_voice import VoiceController
        import time as _t
        c = VoiceController.__new__(VoiceController)
        c.phone_deadline = None
        c.update_phone_deadline(120)
        first = c.phone_deadline
        c.update_phone_deadline(170)  # 延迟心跳：不能延长
        self.assertEqual(first, c.phone_deadline)
        c.update_phone_deadline(30)
        self.assertLess(c.phone_deadline, first)
