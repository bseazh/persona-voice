import asyncio
from pathlib import Path
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'services/agent'))
from consultation_voice import VoiceController, completed_farewell, ConsultationAssistant


class EndingTests(unittest.IsolatedAsyncioTestCase):
    async def test_same_turn_farewell_not_played_twice(self):
        text='好的，那今天就到这里，谢谢你和我聊这些。'
        farewell='好的，那今天就到这里，谢谢你和我聊这些，再见。'
        speech=SimpleNamespace(interrupted=False, chat_items=[
            SimpleNamespace(role='assistant',text_content=text,interrupted=False)])
        events=[]
        played=asyncio.Event()
        session=SimpleNamespace(input=SimpleNamespace(set_audio_enabled=lambda _:None),
            say=lambda *a,**kw:self.fail('must not synthesize duplicate farewell'), shutdown=lambda **kw:None)
        journal=SimpleNamespace(emit=lambda kind,payload=None:events.append(kind),flush=AsyncMock())
        ctx=SimpleNamespace(room=SimpleNamespace(name='consult-test'),api=SimpleNamespace(room=SimpleNamespace(delete_room=AsyncMock())))
        controller=VoiceController(ctx,session,journal)
        assistant=ConsultationAssistant(controller)
        context=SimpleNamespace(disallow_interruptions=lambda:None,wait_for_playout=played.wait,speech_handle=speech)
        task=asyncio.create_task(assistant.finish_consultation(context,farewell))
        await asyncio.sleep(0)
        self.assertFalse(controller.closed)
        played.set()
        await task
        self.assertIn('farewell_reused',events)
        self.assertLess(events.index('farewell_played'),events.index('closed'))
        await controller.finish(farewell)
        self.assertEqual(events.count('closed'),1)

    def test_unrelated_or_interrupted_speech_is_not_reused(self):
        for text,interrupted in [('好的',False),('这是完全不相关的普通回答',False),('谢谢你今天和我聊天',True)]:
            speech=SimpleNamespace(interrupted=False,chat_items=[SimpleNamespace(
                role='assistant',text_content=text,interrupted=interrupted)])
            self.assertIsNone(completed_farewell(speech,'谢谢你今天和我聊天，再见。'))

    async def test_archive_waits_for_farewell_playback(self):
        played=asyncio.Event()
        events=[]
        session=SimpleNamespace(input=SimpleNamespace(set_audio_enabled=lambda enabled:events.append(('input',enabled))),
            say=lambda text,allow_interruptions:SimpleNamespace(wait_for_playout=played.wait),
            shutdown=lambda **kwargs:events.append(('shutdown',None)))
        journal=SimpleNamespace(emit=lambda kind,payload=None:events.append((kind,payload)),flush=AsyncMock())
        delete=AsyncMock()
        ctx=SimpleNamespace(room=SimpleNamespace(name='consult-test'),api=SimpleNamespace(room=SimpleNamespace(delete_room=delete)))
        controller=VoiceController(ctx,session,journal)
        task=asyncio.create_task(controller.finish('这是模型生成结束语的测试输入'))
        await asyncio.sleep(0)
        self.assertFalse(controller.closed)
        self.assertNotIn('closed',[kind for kind,_ in events])
        played.set()
        await task
        kinds=[kind for kind,_ in events]
        self.assertLess(kinds.index('farewell_played'),kinds.index('closed'))
        self.assertLess(kinds.index('closed'),kinds.index('shutdown'))
        delete.assert_awaited_once()
        await controller.close_room('duplicate')
        self.assertEqual(kinds.count('closed'),1)

    async def test_failed_playback_is_not_claimed_as_played(self):
        async def fail():raise RuntimeError('audio failure')
        events=[]
        session=SimpleNamespace(input=SimpleNamespace(set_audio_enabled=lambda _:None),
            say=lambda *a,**kw:SimpleNamespace(wait_for_playout=fail),shutdown=lambda **kw:None)
        journal=SimpleNamespace(emit=lambda kind,payload=None:events.append((kind,payload)),flush=AsyncMock())
        ctx=SimpleNamespace(room=SimpleNamespace(name='consult-test'),api=SimpleNamespace(room=SimpleNamespace(delete_room=AsyncMock())))
        await VoiceController(ctx,session,journal).finish('再见')
        self.assertNotIn('farewell_played',[kind for kind,_ in events])
        self.assertEqual([payload['reason'] for kind,payload in events if kind=='closed'],['farewell_playback_failed'])

if __name__=='__main__':unittest.main()


class ChatBrainFactsMessageTests(unittest.TestCase):
    """第一轮改造③：电话路线 decoupled 下给主脑注入「纯事实」system 消息。"""

    def test_facts_message_injected_from_orchestrator_ledger(self) -> None:
        sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
        from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
        from services.inquiry.goal_manager.ledger import GoalLedger
        from services.inquiry.goal_manager.reducer import StateReducer
        from services.inquiry.phone_agent.session_core import PhoneSessionCore
        from consultation_voice import chat_brain_facts_message

        intake = parse_requirement_universal(
            "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
            mode="offline",
        )
        task = compile_call_tasks(intake.spec)[0]
        core = PhoneSessionCore(task)
        StateReducer.apply_batch(core.ledger, [
            __import__("services.inquiry.schemas", fromlist=["GoalEvent"]).GoalEvent(
                offer_id="low_spec", field_id="monthly_rent",
                event_type=__import__("services.inquiry.schemas", fromlist=["GoalEventType"]).GoalEventType.FIELD_OBSERVED,
                value=1000, evidence="4070月租1000含税", turn_id=1,
            ),
        ])
        orchestrator = SimpleNamespace(core=core)
        message = chat_brain_facts_message(orchestrator)
        self.assertIsNotNone(message)
        self.assertIn("1000", message)
        self.assertIn("只读背景", message)
        for banned in ("建议焦点", "必须问", "两档一起问"):
            self.assertNotIn(banned, message)

    def test_facts_message_none_without_ledger(self) -> None:
        from types import SimpleNamespace as NS
        from consultation_voice import chat_brain_facts_message
        self.assertIsNone(chat_brain_facts_message(NS()))
        self.assertIsNone(chat_brain_facts_message(NS(core=NS())))
