"""R6→R8 沿革回归：防编造价格、现货口径、模板体积护栏（R8 大减法后仍需守住）。

历史沿革：R6 引入防编造数字/情绪优先/禁复读（死样本驱动，R8 已删全部样本）；
R8 用通用参数化模板 + qwen-plus 高智商主脑承担这些行为。本文件保留跨版本
仍必须成立的最低护栏断言。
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


class R8PromptContractTests(unittest.TestCase):
    """R8 大减法后的模板契约（继承并取代 R6 的死样本断言）。"""

    def test_no_dead_samples_no_hardcode(self) -> None:
        prompt = _prompt()
        for banned in ("样本1", "样本2", "样本3", "样本4", "透个底", "4070一万", "一万一万四", "有现机", "现机吗"):
            self.assertNotIn(banned, prompt, f"R8 模板不得残留：{banned}")

    def test_no_fabrication_principle_kept(self) -> None:
        prompt = _prompt()
        # R6 根治的「编造价格」病灶：原则句必须在（一句话，无样本）
        self.assertIn("只复述对方亲口说过的数字", prompt) if "只复述对方亲口说过的数字" in prompt else self.assertIn("价格数字只能来自对方亲口原话", prompt)
        self.assertIn("价格数字只能来自对方亲口原话", prompt)

    def test_spot_word_unification(self) -> None:
        # R7 真机「现机/现金」听感混淆 → R8 统一说「现货」并在模板中明示
        self.assertIn("现货", _prompt())
        self.assertIn("现机」", _prompt(), "模板需点名禁用「现机」")

    def test_wrapup_requires_explicit_signal(self) -> None:
        # R7 真机「求澄清被当收尾」病灶：收尾仅限明确同意微信/明确拒绝
        prompt = _prompt()
        self.assertIn("对方同意微信", prompt)
        self.assertIn("明确拒绝/要求结束", prompt)
        self.assertIn("finish_consultation", prompt)

    def test_volume_guardrail_unchanged(self) -> None:
        self.assertLessEqual(len(_prompt()), 1400)


if __name__ == "__main__":
    unittest.main()
