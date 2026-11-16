# 测试证据索引

整理：2026-11-05。日常执行看 [核心测试](../CORE_TESTS.md)，排障看 [链路 Q&A](../QA.md)，计量定义看 [时延协议](../CORE_TESTS.md#latency-protocol)。本目录保存历史证据，不以早期计划中的“尚未实施”覆盖后续实测。

## 优先保留的 TTS 测试

- [千问双向流式实现及独立实测](TTS_TESTS.md#tts-duplex-v1)。
- [电话第 1 通](TTS_TESTS.md#tts-duplex-v1-1)：5 个完整回复，均值 2.910 秒。
- [电话第 2 通](TTS_TESTS.md#tts-duplex-v1-2)：3 个完整回复，均值 2.537 秒，样本偏少。
- 两份对应 `tts-duplex-v1-*-timings.json` 原样保留。上述均值是 SDK 计时，不是手机听筒端到端时延。

MiMo 的独立合成、取消恢复和房间验证见 [供应商历史](HISTORY_PROVIDERS.md#mimo-pipeline-release)，后续真实电话用量看 MiMo Token 文档。

## 目前已经发生的实验

|阶段|已有结果|原始历史入口|
|---|---|---|
|基线|7 轮均值 2.879 秒；另有短样本及未接通尝试|[流水线档案](HISTORY_PIPELINE.md#01-baseline)|
|ASR 收尾缩短|两通均值 3.032 / 3.347 秒，未见稳定收益，回退|[流水线档案](HISTORY_PIPELINE.md#02-asr)|
|TTS 双向流式|两通均值 2.910 / 2.537 秒|上方两个独立报告|
|提前生成 v1|两通 2.378 / 2.855 秒，收益不稳定|[流水线档案](HISTORY_PIPELINE.md#04-preemptive)|
|停说门控 v2|两通 3.601 / 2.820 秒|[第一通](HISTORY_PIPELINE.md#vad-gated-v2-1)、[第二通](HISTORY_PIPELINE.md#vad-gated-v2-2)|
|简短发言专项|没有独立专项实测|[历史计划](HISTORY_PIPELINE.md#05-concise)|
|千问原生实时|一通 7 轮平均 0.904 秒，计时起点不同；该通告别挂断失败|[千问电话](HISTORY_QWEN.md#qwen-duplex-phone-v1-1)|
|MiMo、百度、豆包|各自协议/房间/电话验证层级不同，费用档案含最新电话记录|下方四家独立档案|

不同阶段的问题、样本量与时钟边界未完全一致，不据此计算因果提速百分比。完整分析见 [流水线与千问比较](PIPELINE_VS_QWEN_REALTIME.md)。

## 四家独立消耗档案

[小米](../Mimo_token.md) · [百度](../baidu_token.md) · [火山豆包](../volcengine_token.md) · [千问](../qwen_token.md)。千问保留已记录 SDK 数值，但分类 usage 和金额仍缺测。

## 合并后的历史

- [链路搭建与流水线实验](HISTORY_PIPELINE.md)：早期 Q&A 原证据、基线、ASR、提前生成、结束重复与方案调研。
- [千问实时路线](HISTORY_QWEN.md)：可行性、控制器、房间、电话、告别修复和旧使用说明。
- [豆包/MiMo/百度接入](HISTORY_PROVIDERS.md)：接口协议、失败修复、房间和电话接入记录。

原文件名在对应合并档案中有目录和固定锚点，版本、会话 ID、失败结果保留。`*-timings.json`、`*-usage.json`、`measurements.json`、`issues.json` 等仍在原位置，避免破坏费用复算。私人原始转录只在忽略目录中保存。

历史 GitHub Issues #1～#8 的原评论不更改；本地档案不是新的线上验收。后续每次验证按 [结果模板](../CORE_TESTS.md#result-template) 追加脱敏证据，有发布授权时再同步 GitHub。已移除针对首次建 Issue 的一次性发布脚本。
