"""Evidence-backed slot collection; question order is application-owned."""
import json
import time
from typing import Literal

from livekit.agents import RunContext, function_tool
from pydantic import BaseModel, Field

QUESTIONS = {
    'model': '你们主要提供哪款滚筒筛？',
    'application': '这款主要适合什么物料和工况？',
    'dimensions': '筛筒长度和直径分别是多少？',
    'price': '先按一台询价，大概多少钱，含税吗？',
    'services': '运输和安装费用包含吗？',
    'delivery': '正常多久发货，从什么时间开始算？',
}
INSTRUCTIONS = '''
本次采用应用控制的六项采集流程。AI是采购方，用户是设备供应商。
同意沟通后先问型号；用户提供供应信息时，用 record_supplier_answers 一次提交本轮明确回答的所有字段及逐字原话。
一个字段只有其问题的必要内容均明确时才标 answered，否则标 partial；用户不知道或不愿答标 deferred，避免反复问。
预算、询问、假设、知识库资料和AI自己的话不能记为供应商已回答。更正应提交最新原话。
工具返回 next_question 后只口语化地问这一项，不念题号或整张表，不重复已回答项。全部处理完则简短核对，不承诺下单。
用户反问时先直接回答；采购条件只用任务表，未填写就说待确认。不为每个反问调用记录工具。
用户要求结束或不方便时立即结束，不为了填字段继续问。技术答疑先给结论，再补一句必要限定；通常两句以内。
'''


class SupplierAnswer(BaseModel):
    field: Literal['model', 'application', 'dimensions', 'price', 'services', 'delivery']
    quote: str = Field(min_length=1, max_length=600)
    status: Literal['answered', 'partial', 'deferred']


class ProcurementFlow:
    def __init__(self, audit=None):
        self.audit = audit or (lambda *_: None)
        self.slots = {}

    def record(self, answers, user_id, user_text):
        accepted, rejected = [], []
        # Validate the complete batch before committing. Never use model paraphrases as evidence.
        for answer in answers:
            if answer.quote not in user_text or not user_id:
                rejected.append(answer.field)
        if rejected:
            return {'status': 'invalid_evidence', 'rejected': rejected}
        for answer in answers:
            self.slots[answer.field] = {**answer.model_dump(), 'source_message_id': user_id}
            accepted.append(answer.field)
        missing = next((k for k in QUESTIONS if self.slots.get(k, {}).get('status') not in ('answered', 'deferred')), None)
        result = {'status': 'ok', 'accepted': accepted, 'next_field': missing,
                  'next_question': QUESTIONS.get(missing, '简短核对已知和待补事项，询问是否还有补充。')}
        self.audit('procurement.flow', {'at': time.time(), 'slots': self.slots.copy(), **result})
        return result

    def tool(self):
        @function_tool(name='record_supplier_answers', description='记录供应商本轮原文并返回下一问题。answers_json为JSON数组，每项field是model/application/dimensions/price/services/delivery之一，quote为逐字原文，status为answered/partial/deferred之一。不能记知识库或采购背景。')
        async def record_supplier_answers(context: RunContext, answers_json: str) -> str:
            """answers_json为JSON数组，每项包含field（model/application/dimensions/price/services/delivery）、quote（供应商逐字原话）、status（answered/partial/deferred）。"""
            try:
                self.audit('procurement.flow_input', {'at':time.time(),'arguments':answers_json[:6000]})
                if len(answers_json)>6000:return json.dumps({'status':'invalid_batch'})
                raw = json.loads(answers_json)
                if not isinstance(raw, list) or not 1 <= len(raw) <= 6:
                    return json.dumps({'status': 'invalid_batch'})
                answers = [SupplierAnswer.model_validate(a) for a in raw]
            except (ValueError, TypeError):
                return json.dumps({'status': 'invalid_arguments'})
            items = context.session.history.items
            user = next((i for i in reversed(items) if getattr(i, 'role', None) == 'user'), None)
            if not answers or len(answers) > 6:
                return json.dumps({'status': 'invalid_batch'})
            result=self.record(answers, user.id if user else None,user.text_content if user else '')
            self.audit('procurement.flow_output', {'at':time.time(),**result})
            return json.dumps(result, ensure_ascii=False)
        return record_supplier_answers
