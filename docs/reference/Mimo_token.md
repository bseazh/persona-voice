# 小米 MiMo：Token 与费用简表

整理日期：2026-11-05。基于已有测试及原文已记录单价离线复算，本次没有新拨号、调用模型或重新联网核价。金额为人民币，按单价测算，不是账户实扣；不含 SIM、服务器和归档报告费用。

[四家全局比较](TOKEN_COSTS.md)。已用路线：`mimo-v2.5-asr` → **DeepSeek** → `mimo-v2.5-tts`，是流水线，不是原生全双工。ASR 在 VAD 分段后上传 WAV；TTS 按句提交、SSE 输出音频。

|项目|两通用量合计|每通话分钟|计价|
|---|---:|---:|---|
|MiMo ASR|1078 Token；91 个计费秒|266.69 Token；22.51 计费秒|¥0.5/输入音频小时|
|MiMo TTS|已记录 3779 Token|已记录 934.90 Token|限时免费|
|语音小计|已记录 4857 Token；¥0.01263889|**1201.59 Token；¥0.003127**|不含 DeepSeek|
|实际 DeepSeek LLM|输入 8094 / 输出 436 Token|输入 2002.39 / 输出 107.86|分类单价/缓存待核对，不编造费用|

两通 62.658 / 179.872 秒，合计 242.529622 秒。ASR 按供应商 usage.seconds 收费，不按 Token。TTS 两通各缺一次 usage，因此展示已记录量，不宣称全量。当前免费不代表以后永久免费。

## 换成 MiMo LLM 的候选预算

|候选 LLM|输入未命中 / 输出单价（元/百万 Token）|语音＋LLM 加权费用/分钟|
|---|---|---:|
|mimo-v2.6-pro|3 / 6；缓存命中输入 0.025|**¥0.009781**|
|mimo-v2.6-pro-ultraspeed|30 / 60；缓存命中输入 0.25|**¥0.069670**|

借用两通 DeepSeek 输入/输出量计算，输入全部按未命中；没有实际更换 LLM。公式：`（91×0.5÷3600＋输入Token×输入价÷百万＋输出Token×输出价÷百万）×60÷242.529622`。新模型实际用量可能不同。

## 怎么测

真实手机电话经 SIP/LiveKit 调用 MiMo ASR、DeepSeek、MiMo TTS；按 attempt ID 去重 ASR 请求，取供应商计费秒数，TTS 保存已返回 usage，LLM 独立汇总。第一通 ASR/TTS/LLM Token 为 287/1367/3256，第二通为 791/2412/5274；不能把这些计数统一乘某个 LLM 单价。

私人原始文件：`BigApple输出/latency-benchmark/mimo-all-minute-v1-1.json`、`mimo-all-three-min-v1-1.json`；复算脚本 `scripts/archive/report-mimo-call.py`。历史接口/房间测试见 [接入档案](performance/HISTORY_PROVIDERS.md#mimo-pipeline-release)。

[官方价格](https://mimo.mi.com/static/docs/price/pay-as-you-go.md)（原文核对 2026-11-05）。

## TTS 方案总价

**ASR＋TTS 合计：¥0.003127/分钟。** 若采用总表约定的 DeepSeek Flash 用量与高峰未缓存价，完整 ASR＋LLM＋TTS 参考预算为 **¥0.007994/分钟**；这是预算，不是已核对的现用 DeepSeek 账单。计费假设与两方案并列表见 [总表](TOKEN_COSTS.md)。
