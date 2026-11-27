# Qwen 全双工真实电话复测

日期：2026-11-05。会话：`dcfb5341-b1bf-4b69-a2e2-8ba6d5f6a25f`。本次用户明确要求拨号，只拨一通，接听号码尾号 2347。

|项目|结果|
|---|---|
|实际路线|qwen-realtime|
|模型|qwen-audio-3.1-realtime-flash|
|音色|longanqian（2026-11-05 时点，现为克隆音色）|
|停顿参数|server VAD 500ms|
|接通到服务端通道关闭|44.464 秒|
|保存双方消息|9 条|
|已记录 SDK total_tokens|2,432；无完整模态细分，不能直接算本通费用|
|结束原因|participant_disconnected；电话侧 channel_closed|
|结束语 / 主动释放事件|本次未观察到，不能判定主动挂断验收通过|
|检查时活动通话|0|

本次已确认接通并产生双方文字记录；实际听感由接听方确认。未记录 voice.error 不等于完整业务验收通过。参与者断开的具体发起方未独立确认，不能写成 AI 自动挂断成功。

原始私人事件保存在项目 BigApple输出/latency-benchmark/qwen-duplex-recipient-2347-1.json，不在报告中公开对话全文或完整手机号。本次未新增第二通拨号。
