"""Buyer facts card (M9-B): honest answers when the supplier asks back."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class BuyerFacts(BaseModel):
    """固定 6 项 + 可选备注 + 联系人人设的反问底牌；只能照卡回答，卡外一律「确认后回您」。

    All fields carry defaults so old tasks keep running unchanged (M9-B D1/D3).
    """

    quantity: str = Field(default="", description="采购数量，如「低配 2 台 + 高配 1 台」")
    rental_plan: str = Field(default="", description="租期计划，如「先租半年，效果好续租一年」")
    need_by: str = Field(default="", description="到位时间，如「2 周内到位」")
    usage: str = Field(default="", description="用途，如「机器人仿真与 AI 模型训练」")
    spec_floor: str = Field(default="", description="配置下限，如「低配 i7/i9 或至强 + 64G + 2TB；高配至强/线程撕裂者 + 128G + 4TB，可接受准新机」")
    delivery_invoice: str = Field(default="", description="交付与开票，如「送货深圳南山，需要 13% 增值税专票」")
    notes: str | None = Field(default=None, description="其他可如实告知的备注")
    caller_surname: str = Field(default="", description="联系人姓氏，如「何」")
    call_reason: str = Field(default="", description="一句话来电原因，如「新项目分选设备评估国产PLC替代，首批测试2到5台」")
    wechat_mode: Literal["ask_callee_for_colleague", "caller_same_number"] = Field(
        default="ask_callee_for_colleague",
        description="加微信方式：ask_callee_for_colleague（默认，主叫SIM不可登微信，由同事工作微信加对方）或 caller_same_number",
    )
    colleague_wechat_id: str = Field(default="", description="我方同事工作微信号（配置后可直接报给对方添加）")
    wechat_remark: str = Field(default="", description="加微信好友验证备注，如「觅拓PLC选型」")
    followup_eta: str = Field(default="", description="预计加微信/发资料时效，如「5分钟内」")

    def as_dict(self) -> dict[str, str]:
        data = self.model_dump(exclude_none=True)
        return {k: v for k, v in data.items() if isinstance(v, str) and v.strip()}
