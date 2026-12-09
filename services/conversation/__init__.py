"""services/conversation：通话循环公共底座（Phase 1，FR-001~FR-004、FR-006、FR-007）。

- ``rules``：20 条回合规则清单 + 回合策略逻辑（TurnPolicyEngine 等）；
- ``context``：统一上下文拼装与三处共用的主脑参数（TurnParams/BrainRequest）；
- ``brain``：主脑可替换接口（ChatBrain 协议 + 两个实现）；
- ``turn``：统一回合函数（plan_turn 纯决策 / run_turn 回合执行）。

依赖约束：除 brain.LiveKitPipelineBrain 外，本包不得依赖 livekit。
"""
from services.conversation.brain import (  # noqa: F401
    ChatBrain,
    LiveKitBrainRequest,
    LiveKitPipelineBrain,
    OpenAICompatibleChatBrain,
)
from services.conversation.context import (  # noqa: F401
    BrainRequest,
    TurnParams,
    assert_same_context,
    build_turn_context,
    is_decoupled_chat,
    render_facts_message,
)
from services.conversation.rules import (  # noqa: F401
    HELLO_ECHO_REPLY,
    HELLO_STEP1_REPLY,
    HELLO_STEP2_REPLY,
    HELLO_STEP3_WECHAT_HANGUP,
    INTERRUPTED_TAG,
    RULES,
    HalloEchoGate,
    TurnDecision,
    TurnPolicyEngine,
    format_turn_text_with_interruption,
    is_hello_probe,
    is_pure_backchannel,
    is_post_opening_thinking_ack,
    should_skip_extraction,
)
from services.conversation.turn import (  # noqa: F401
    TurnOutcome,
    TurnPlan,
    plan_turn,
    run_turn,
)
