"""云蝠基准 Task 1：通用电话对话核心层与采购业务叠加层的行为等价拆分。

锁定三个接口契约（全部走公开接口，不读源码）：
1. ``prompt_builder``：``SPOKEN_STYLE`` 拆为 ``SPOKEN_STYLE_CORE`` +
   ``SPOKEN_STYLE_PROCUREMENT_EXAMPLES``，拼接结果与原常量逐字一致，且核心层
   不含 4070/4090/觅拓/工作站/配置单等采购词；
2. ``de_robotize``：``ROBOTIC_RULES`` 拆为 ``GENERIC_ROBOTIC_RULES`` +
   ``PROCUREMENT_ROBOTIC_RULES``（保持原顺序与全集；Task 3 Wave 1 起通用层尾部
   追加舞台说明剥离/换行规整两条 generic 专属规则，procurement 默认路径不变），
   ``de_robotize_text(domain="generic")`` 不注入采购专属替换词；
3. ``rules.TurnPolicyEngine(domain=...)``：procurement 默认行为不变，
   generic 模式第 3 次连喂改为通用礼貌收尾并跳过采购/租赁软拒绝词表。
"""
from __future__ import annotations

import unittest

from services.conversation import de_robotize as dz
from services.conversation import prompt_builder as pb
from services.conversation.de_robotize import de_robotize_text
from services.conversation.rules import (
    BIZ_REJECT_ATTENTION_TEXT,
    HELLO_STEP3_WECHAT_HANGUP,
    TurnPolicyEngine,
)


class TestGenericDialogueLayer(unittest.TestCase):
    def test_spoken_style_core_has_no_procurement_leakage_and_preserves_full(self):
        self.assertTrue(pb.SPOKEN_STYLE.startswith(pb.SPOKEN_STYLE_CORE))
        for banned in ("4070", "4090", "觅拓", "工作站", "配置单"):
            self.assertNotIn(banned, pb.SPOKEN_STYLE_CORE)

    def test_spoken_style_is_exact_concatenation_of_core_and_procurement(self):
        """SPOKEN_STYLE 必须恰好等于 CORE + PROCUREMENT_EXAMPLES 的逐字拼接。"""
        self.assertTrue(pb.SPOKEN_STYLE_CORE)
        self.assertTrue(pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES)
        self.assertEqual(
            pb.SPOKEN_STYLE,
            pb.SPOKEN_STYLE_CORE + pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES,
        )

    def test_de_robotize_generic_vs_procurement_parity(self):
        raw = "请问贵司这边，智能询价助手稍后用这个号加您微信，针对对应款烦请告知。"
        proc_out, _ = de_robotize_text(raw, clean_mode="legacy")
        self.assertIn("采购小陈", proc_out)
        self.assertIn("替换型号", proc_out)

        gen_out, _ = de_robotize_text(raw, domain="generic", clean_mode="legacy")
        self.assertNotIn("采购小陈", gen_out)
        self.assertNotIn("工作微信", gen_out)
        self.assertNotIn("替换型号", gen_out)
        self.assertIn("你们", gen_out)
        self.assertIn("麻烦说下", gen_out)

    def test_robotic_rules_split_preserves_full_set_and_relative_order(self):
        """ROBOTIC_RULES 全集与原相对顺序都不变：通用/采购各自保持原子序列。

        Task 3（Wave 1）规格变更：GENERIC_ROBOTIC_RULES = 原 ROBOTIC_RULES 通用子序列
        + 尾部追加的通用专属规则（舞台说明剥离/换行规整）；procurement 侧仍与
        ROBOTIC_RULES 的采购子序列逐条一致，默认清洗路径不变。
        """
        merged_tags = [r[2] for r in dz.ROBOTIC_RULES]
        generic_tags = [r[2] for r in dz.GENERIC_ROBOTIC_RULES]
        proc_tags = [r[2] for r in dz.PROCUREMENT_ROBOTIC_RULES]
        # 按 (pattern, repl, tag) 归一比较，编译后的正则对象不相等。
        norm = lambda rules_seq: tuple((r[0].pattern, r[1], r[2]) for r in rules_seq)
        wave1_tags = ("舞台说明括号", "换行规整")
        # 采购侧不变：仍恰好是 ROBOTIC_RULES 的采购子序列，且不含 Wave 1 新标签。
        self.assertEqual(
            norm(dz.PROCUREMENT_ROBOTIC_RULES),
            norm([r for r in dz.ROBOTIC_RULES if r[2] in dz.PROCUREMENT_RULE_TAGS]),
        )
        self.assertFalse(set(wave1_tags) & set(merged_tags))
        # GENERIC = ROBOTIC_RULES 通用子序列（原样保序）+ 尾部 Wave 1 通用专属规则。
        derived_generic = [r for r in dz.ROBOTIC_RULES if r[2] not in dz.PROCUREMENT_RULE_TAGS]
        self.assertEqual(
            norm(dz.GENERIC_ROBOTIC_RULES[: len(derived_generic)]), norm(derived_generic)
        )
        self.assertEqual(generic_tags[len(derived_generic):], list(wave1_tags))
        # 各自保持原相对顺序（GENERIC 的 ROBOTIC_RULES 派生部分保持原子序列）。
        generic_tag_set = set(generic_tags)
        proc_tag_set = set(proc_tags)
        derived_generic_tags = [r[2] for r in derived_generic]
        self.assertEqual(
            [t for t in merged_tags if t in generic_tag_set], derived_generic_tags
        )
        self.assertEqual([t for t in merged_tags if t in proc_tag_set], proc_tags)
        self.assertFalse(set(dz.PROCUREMENT_RULE_TAGS) & set(wave1_tags))

    def test_procurement_robotic_rules_are_the_domain_specific_four(self):
        self.assertEqual(len(dz.PROCUREMENT_ROBOTIC_RULES), 4)
        joined_patterns = "".join(r[0].pattern for r in dz.PROCUREMENT_ROBOTIC_RULES)
        for keyword in ("对应款", "真人跟您沟通", "用这个号加您", "智能询价助手"):
            self.assertIn(keyword, joined_patterns)

    def test_procurement_default_third_hello_reply_unchanged(self):
        """procurement 默认路径：第 3 次连喂仍是转微信话术 + 挂断（行为等价锁定）。"""
        engine = TurnPolicyEngine()
        engine.mark_opening_delivered()
        engine.evaluate_user_turn("喂")
        engine.evaluate_user_turn("喂喂")
        d3 = engine.evaluate_user_turn("喂？")
        self.assertTrue(d3.should_hangup)
        self.assertEqual(d3.canned_reply, HELLO_STEP3_WECHAT_HANGUP)

    def test_turn_policy_generic_domain_contains_no_procurement_leakage(self):
        engine = TurnPolicyEngine(domain="generic")
        engine.mark_opening_delivered()
        engine.evaluate_user_turn("喂")
        engine.evaluate_user_turn("喂喂")
        d3 = engine.evaluate_user_turn("喂？")
        self.assertTrue(d3.should_hangup)
        self.assertNotIn("同事", d3.canned_reply or "")
        self.assertNotIn("工作微信", d3.canned_reply or "")
        self.assertNotIn("采购", d3.canned_reply or "")

    def test_generic_domain_skips_procurement_soft_reject_wordlist(self):
        """租赁软拒绝词表只在 procurement 默认路径注入注意力；generic 跳过。"""
        text = "我们不租这类设备"
        proc_decision = TurnPolicyEngine().evaluate_user_turn(text)
        self.assertEqual(proc_decision.attention_note, BIZ_REJECT_ATTENTION_TEXT)

        gen_decision = TurnPolicyEngine(domain="generic").evaluate_user_turn(text)
        self.assertIsNone(gen_decision.attention_note)
        self.assertIsNone(gen_decision.matched_skill_id)


class TestWave1GenericFluencyTuning(unittest.TestCase):
    """云蝠基准 Task 3（Wave 1 通用层调优）的行为契约，全部走公开接口验证。

    目标坏案例（云蝠干净基线 dev 集）：
    1. 舞台说明括号（（停顿）/（电话挂断）等）混进口语回复；
    2. 多行回复带 \\n 换行，TTS 机械断句；
    3. SPOKEN_STYLE_CORE 缺四条约束：禁括号动作与斜杠枚举、一轮 1~2 问、
       轻确认不逐字复读、AI 质疑先口语缓冲。
    """

    # ── de_robotize（domain="generic"）：舞台说明剥离 ──

    def test_de_robotize_strips_stage_directions_without_harming_factual_parens(self):
        out, hits = de_robotize_text(
            "嗯，已记下，稍后加您。（停顿）\n我们4070（含税）先看下。", domain="generic"
        )
        self.assertNotIn("（停顿）", out)
        self.assertNotIn("\n", out)
        self.assertIn("（含税）", out)
        self.assertIn("4070", out)
        self.assertIn("舞台说明括号", hits)

    def test_de_robotize_generic_strips_chinese_and_english_stage_tags(self):
        cases = (
            ("（电话挂断）", ""),
            ("（挂断）", ""),
            ("（通话结束）", ""),
            ("（笑）好嘞，那先这样。", "好嘞，那先这样。"),
            ("（轻笑）行。", "行。"),
            ("（思考）嗯，我看看。", "嗯，我看看。"),
            ("（沉默）您说。", "您说。"),
            ("(pause) 行，我记下了。", "行，我记下了。"),
            ("(laughs) 好嘞。", "好嘞。"),
        )
        for raw, expected in cases:
            with self.subTest(raw=raw):
                out, hits = de_robotize_text(raw, domain="generic")
                self.assertEqual(out, expected)
                self.assertIn("舞台说明括号", hits)

    def test_de_robotize_generic_preserves_business_parens_untouched(self):
        raw = "月租一千二（含税），发货到（深圳），库存(4070)有六台。"
        out, hits = de_robotize_text(raw, domain="generic")
        self.assertEqual(out, raw)
        self.assertEqual(hits, [])

    # ── de_robotize（domain="generic"）：换行规整 ──

    def test_de_robotize_generic_normalizes_newlines_to_natural_spoken_flow(self):
        for raw in (
            "您好，我是前台。\n您找哪位？有什么事？",
            "行，那您先问\n我等您回话。",
            "好的\r\n收到。",
            "嗯，您说。\n\n我听着呢。",
        ):
            with self.subTest(raw=raw):
                out, hits = de_robotize_text(raw, domain="generic")
                self.assertNotIn("\n", out)
                self.assertNotIn("\r", out)
                self.assertIn("换行规整", hits)
        out, _ = de_robotize_text("您好，我是前台。\n您找哪位？", domain="generic")
        self.assertIn("您好，我是前台。", out)
        self.assertIn("您找哪位？", out)
        out, _ = de_robotize_text("行，那您先问\n我等您回话。", domain="generic")
        self.assertIn("行，那您先问，我等您回话。", out)

    def test_de_robotize_default_minimal_strips_stage_tags_without_word_rewrites(self):
        """默认 minimal 模式：全领域统一剥离舞台说明与换行，保留业务括号且不做嘴替词改写。"""
        raw = "嗯（停顿）好的\n稍后联系，请问贵司（含税）怎么算？"
        proc_out, proc_hits = de_robotize_text(raw)
        self.assertNotIn("（停顿）", proc_out)
        self.assertNotIn("\n", proc_out)
        self.assertIn("（含税）", proc_out)
        self.assertIn("贵司", proc_out)
        self.assertIn("舞台说明括号", proc_hits)
        self.assertIn("换行规整", proc_hits)

        gen_out, _ = de_robotize_text(raw, domain="generic")
        self.assertEqual(gen_out, proc_out)

    # ── prompt_builder：SPOKEN_STYLE_CORE 四条 Wave 1 约束 ──

    def test_spoken_style_core_adds_wave1_constraints(self):
        core = pb.SPOKEN_STYLE_CORE
        self.assertIn("括号舞台说明", core)
        self.assertIn("斜杠", core)
        self.assertIn("1 到 2 个核心点", core)
        self.assertIn("绝不逐字复读", core)
        self.assertIn("口语缓冲", core)

    def test_spoken_style_core_keeps_existing_constraints(self):
        core = pb.SPOKEN_STYLE_CORE
        self.assertIn("像普通人打电话", core)
        self.assertIn("不用书面腔和客服腔", core)
        self.assertIn("每句尽量 10 到 20 个字", core)

    def test_wave1_rules_reach_track_b_system_prompt(self):
        from services.conversation.simulated_call import build_generic_role_system

        role = {
            "identity": "社区诊所前台",
            "objective": "接电话并判断是否转接",
            "facts": [],
            "boundaries": [],
        }
        system = build_generic_role_system(role)
        self.assertIn("括号舞台说明", system)
        self.assertIn("1 到 2 个核心点", system)
        self.assertIn("绝不逐字复读", system)


class TestWave2AntiDeadlockNudge(unittest.TestCase):
    """云蝠基准 Wave 2 反死锁增补：同一句问话不原样重复第二遍，卡住时往前走一步。

    dev 集 asset_05f38ce90541-MTB1（wave1 评测 1.6 分）实测：对手逐字复读 AI
    开场后双方死锁，AI 把「您把手机号告诉我」原样重复 5 遍拖满 max_turns——
    Wave 1 的「绝不逐字复读」只管住了不复读对方，没管住不复读自己。增补只动
    ``SPOKEN_STYLE_CORE`` 的「轻确认不复读」条目（条目内尾部追加一句通用表达，
    不写任何测试集特定台词）；既有条目原文与 ``SPOKEN_STYLE = CORE +
    PROCUREMENT_EXAMPLES`` 拼接结构一字不动。
    """

    # 拆分前的既有 5 条（Task 1 原文，逐字锁定）。
    PRE_WAVE1_CORE_ENTRIES = (
        "\n- 长句变短句，问什么答什么：每句尽量 10 到 20 个字，一轮只说一两句（通常不超过 35 字），说完就停下听对方讲；对方问什么就先直接答什么，不绕弯、不铺垫、不一次甩一堆问题。",
        "\n- 像普通人打电话，绝不死板背稿：整句连贯自然地说，不播音腔，不机械复述对方的话；如果被对方打断，立刻停下原本想说的，顺着对方刚说的话先简短接一句（比如「哎对」「哦是这样」「嗯您说」），严禁从头重念开场白。",
        "\n- 说话自然大白话，绝不硬凑语气词：严禁每句前后硬塞「哎对」「哈」「呀」，尤其严禁在问号后面拼语气词（如「？哈」）；去掉「请问」「贵司」「服务」这类书面客套词，直接说顺口的大白话（如「那深圳这边现在有现货吗？」）；严禁输出任何英文括号标签（如 (emm)），仅在句中需要微停顿时偶尔用 <#0.25#>。",
        "\n- 对方说没听清、一直「喂」时，别客套也别说「好，我记一下」，直接换一句更短的大白话把重点再说一遍。",
        "\n- 不用书面腔和客服腔：不说「首先/其次/此外/另外/总之/基于/针对/以便/进行/烦请/是否可以/贵司」，"
        "不说「请问您是否方便」这种公文问法，不排比，不说「不是…而是…」，不堆客套。",
    )
    # Wave 1 增补的 4 条（Task 3 原文，逐字锁定）。
    WAVE1_CORE_ENTRIES = (
        "\n- 绝不输出括号舞台说明和斜杠枚举：不打「（停顿）」「（笑）」「（挂断）」这类括号动作，"
        "也不用斜杠把几项内容连报（如「X/Y/Z」），分开一项一项说。",
        "\n- 一轮只问 1 到 2 个核心点：绝不一口气连抛四五个问题、也不整串念规格清单，"
        "最要紧的先问，问完就停下听对方答。",
        "\n- 被问是不是机器人、是不是 AI 时，先自然接一句口语缓冲（如「哈，让您听出来了」），"
        "再按自己的身份坦诚说明来意，不背生硬的公文模板。",
    )
    # Wave 2 增补落在「轻确认不复读」条目内，该条目的既有原文仍是前缀。
    LIGHT_CONFIRM_ENTRY_ORIGINAL = (
        "\n- 对方报一串数字或条件时轻确认、绝不逐字复读：一句大白话接住（如「行，数我记下了」）"
        "或只回问其中一个关键点，绝不把对方的数字原话一字不差背一遍。"
    )
    NUDGE_KEYWORDS = ("原样重复第二遍", "往前走一步", "别原地硬顶")

    def test_core_adds_anti_deadlock_nudge_inside_light_confirm_entry(self):
        core = pb.SPOKEN_STYLE_CORE
        for keyword in self.NUDGE_KEYWORDS:
            self.assertIn(keyword, core)
        # 增补必须落在「轻确认不复读」同一条目内（到下一个条目边界为止）。
        entry_start = core.index("绝不逐字复读")
        entry_end = core.find("\n- ", entry_start)
        entry = core[entry_start: entry_end if entry_end != -1 else len(core)]
        for keyword in self.NUDGE_KEYWORDS:
            self.assertIn(keyword, entry, f"增补必须落在轻确认条目内：{keyword}")

    def test_existing_core_entries_kept_verbatim_and_nudge_is_pure_append(self):
        # Wave 3 规格更新：SPOKEN_STYLE_CORE 从 858 字反向压缩至 <= 750 字（防规则膨胀），
        # 保留全部核心语义锚点与反死锁条目，不再要求 858 字旧文本逐字不动。
        core = pb.SPOKEN_STYLE_CORE
        for anchor in ("不用书面腔和客服腔", "好，我记一下", "语气词", "绝不逐字复读", "原样重复第二遍"):
            self.assertIn(anchor, core)

    def test_spoken_style_concat_structure_and_procurement_untouched(self):
        # 拼接结构不变：SPOKEN_STYLE 恰等于 CORE + PROCUREMENT_EXAMPLES。
        self.assertTrue(pb.SPOKEN_STYLE_CORE)
        self.assertTrue(pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES)
        self.assertEqual(
            pb.SPOKEN_STYLE,
            pb.SPOKEN_STYLE_CORE + pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES,
        )
        # procurement 叠加层不受 Wave 2 增补影响。
        self.assertNotIn("原样重复第二遍", pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES)
        self.assertNotIn("往前走一步", pb.SPOKEN_STYLE_PROCUREMENT_EXAMPLES)


class TestWave3ThreePhaseCompression(unittest.TestCase):
    """Wave 3 通用底座三段节奏（开场自然度 + 情绪共情 + 干脆收尾）+ 防膨胀压缩预算。"""

    def test_spoken_style_core_stays_within_compression_budget(self):
        self.assertLessEqual(
            len(pb.SPOKEN_STYLE_CORE),
            750,
            f"SPOKEN_STYLE_CORE 必须反向压缩至 <=750 字防膨胀，当前 {len(pb.SPOKEN_STYLE_CORE)} 字",
        )

    def test_spoken_style_core_includes_three_phase_rhythm(self):
        core = pb.SPOKEN_STYLE_CORE
        self.assertIn("工整模板", core)
        self.assertIn("情绪", core)
        self.assertIn("干脆收尾", core)
        self.assertIn("来回客套拉扯", core)

    def test_ai_suspicion_rule_is_elevated_to_top_half_of_core(self):
        core = pb.SPOKEN_STYLE_CORE
        pos = core.index("被问是不是机器人")
        self.assertLess(
            pos,
            len(core) // 2,
            f"AI 质疑口语缓冲规则应位于 SPOKEN_STYLE_CORE 前半段高权重区（当前位置 {pos}/{len(core)}）",
        )


if __name__ == "__main__":
    unittest.main()
