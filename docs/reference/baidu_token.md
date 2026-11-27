# 百度：Token 与费用简表

整理日期：2026-11-05。基于已有测试及原文已记录单价离线复算，本次没有新拨号、调用模型或重新联网核价。金额为人民币，按单价测算，不是账户实扣；不含 SIM、服务器和归档报告费用。

[四家全局比较](TOKEN_COSTS.md)。公司：百度智能云。已测模型 `audio-mini-realtime-near`（Lite），原生实时/全双工；Pro 是等量估算，具体 API 型号待核对。独立流式 TTS 另计字符，不与全双工混为一条路线。

|项目|两通合计 Token|Lite 单价：元/百万|Lite 费用（元）|
|---|---:|---:|---:|
|输入音频|1388|16|0.022208|
|输入文本|11034|2|0.022068|
|输出音频|3913|60|0.234780|
|输出文本|757|16|0.012112|
|合计|17092|按类别计算|0.291168|

**总接通 244.528 秒：4193.88 Token/分钟，Lite ¥0.071444/分钟；同量套 Pro 价为 ¥0.285776/分钟。** Pro 四类单价依次为 64、8、240、64 元/百万 Token，没有实测 Pro 用量。

测试方法：两通授权真实手机电话，经 SIP/LiveKit 接入百度；17 个 response.done 均返回 usage，按 response_id 去重，输入/输出的音频/文本分项计算。费用不扣免费额度；搜索增强 ¥0.036/次，调用次数缺失，需额外核对。

独立流式 TTS：基础/精品/大模型臻品分别 ¥2/2.7/3.5 每万字符。以 200 字符/通话分钟估算为 **¥0.040/0.054/0.070**，不是 Token 计价，也没有包含 ASR 和 LLM。依据两通转录共 719 字符（约 176.42/分钟）选取便于规划的 200 字符，实际提交量和取消重试仍可能不同。

资源包价格及限制统一见 [套餐表](TOKEN_COSTS.md#五百度套餐单列)；不能默认套餐比按量便宜。历史预算在实测值上留余量为约 5,033 Token/分钟、Lite ¥0.086、Pro ¥0.343，主表统一展示不加余量的结果。

证据：[第1通](performance/baidu-lite-1-usage.json)、[第2通](performance/baidu-lite-2-usage.json)、[TTS 字符估算](performance/baidu-tts-budget.json)。采集/复算：`benchmark-phone.cjs`、`report-baidu-call.py`、`report-baidu-tts-budget.mjs`。

价格来源（原文核对 2026-11-05）：[实时模型](https://cloud.baidu.com/doc/SPEECH/s/Tmq8y6vdh)、[独立 TTS](https://cloud.baidu.com/doc/SPEECH/s/Ql9misjot)。
