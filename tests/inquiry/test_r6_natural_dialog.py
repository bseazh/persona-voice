"""R6 单测：轻寒暄铺垫 + 根治编造价格数字 + 情绪优先回应 + 禁复读加微信（不碰时延链路）。

基线证据：data/call-replays/2026-12-08-鉴别包/R5复测-19221659824-完整记录.md
- R5 病灶 1：第 2 拍干甩型号、第 3 拍「您先透个底？」审讯腔 → prompt 须有寒暄铺垫与软问法。
- R5 病灶 2：模型照背例句「4070一万、4090一万四」凭空编价 → 价格数字例句必须彻底删除。
- R5 病灶 3：被吐槽「说话怪」不回应 +「加微信发配置单」连说 3 遍 → 须有情绪优先与禁复读硬规则。
"""
from __future__ import annotations

import unittest

from services.inquiry.main_agent import compile_call_tasks, parse_requirement_universal
from services.inquiry.phone_agent.prompt_builder import build_chat_brain_prompt


def _prompt() -> str:
    intake = parse_requirement_universal(
        "帮我在深圳找企业塔式工作站租赁供应商，要低配版和高配版两档一起询价，问现货和月租。",
        mode="offline",
    )
    return build_chat_brain_prompt(compile_call_tasks(intake.spec)[0])


class R6NoFabricatedPriceExamplesTests(unittest.TestCase):
    """R5 病灶 2 根治：prompt 里不允许出现任何带具体价格数字的例句。"""

    def test_no_price_number_examples(self) -> None:
        prompt = _prompt()
        for banned in ("4070一万", "一万一万四", "4090一万四", "透个底"):
            self.assertNotIn(banned, prompt, f"R5 病灶残留：{banned}")

    def test_ambiguous_number_rule_only_repeats_heard_number(self) -> None:
        prompt = _prompt()
        # 规则保留（含糊数字 + 复述确认口径口径关键词），但只许复述对方亲口说过的数
        self.assertIn("含糊数字", prompt)
        self.assertIn("复述确认口径", prompt)
        self.assertIn("亲口说过的", prompt)
        self.assertIn("严禁脑补", prompt)
        self.assertIn("没说过的第二个价格数字", prompt)

    def test_prompt_volume_guardrail_unchanged(self) -> None:
        # R6 只换话术不动体积护栏：新增 4 条规则后仍须 ≤1400（时延不退化前提）
        self.assertLessEqual(len(_prompt()), 1400)


class R6GreetingPavingTests(unittest.TestCase):
    """R5 病灶 1 根治：第 2 拍轻寒暄+项目由头，第 3 拍先接话再软问行情。"""

    def test_turn2_has_greeting_and_project_paving(self) -> None:
        prompt = _prompt()
        # R7 起寒暄压成 4~6 字气口融进问句（独立长客套句易被回声打断，R6 复测实证）
        self.assertIn("哎打扰一下哈", prompt)
        self.assertIn("我们公司最近有个项目", prompt)
        self.assertIn("寒暄", prompt)
        self.assertIn("查户口", prompt, "必须点名「不干甩型号查户口」反模式")
        self.assertNotIn("不好意思打扰您一分钟哈", prompt, "R6 的独立长客套句已废弃")

    def test_turn3_ack_first_then_soft_ask(self) -> None:
        prompt = _prompt()
        self.assertIn("先接住对方的话再软问", prompt)
        self.assertIn("什么行情", prompt)


class R6EmotionAndNoParrotTests(unittest.TestCase):
    """R5 病灶 3 根治：情绪优先回应 + 加微信同意后禁复读。"""

    def test_emotion_first_rule_present(self) -> None:
        prompt = _prompt()
        self.assertIn("你说话有点怪", prompt, "须点名 R5 原句吐槽场景")
        self.assertIn("轻松圆场", prompt)
        self.assertIn("绝不装没听见", prompt)

    def test_wechat_no_repeat_rule_present(self) -> None:
        prompt = _prompt()
        self.assertIn("严禁再重复「加微信发配置单」", prompt)
        self.assertIn("finish_consultation", prompt)
        # 样本4 收尾示范：对方应和后纯道别，不再复读推广句（小模型跟样本不跟规则）
        self.assertIn("回头微信联系哈，拜拜", prompt)

    def test_sample4_tuition_turnaround_present(self) -> None:
        # 样本4：对方吐槽 → 先轻松圆场再自然收尾（不装没听见）
        prompt = _prompt()
        self.assertIn("样本4", prompt)
        self.assertIn("哈哈不好意思", prompt)


if __name__ == "__main__":
    unittest.main()
