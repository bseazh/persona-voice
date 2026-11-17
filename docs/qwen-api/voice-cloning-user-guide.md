# voice-cloning-user-guide

> 来源: https://docs.bailian.console.aliyun.com/zh/model-studio/voice-cloning-user-guide
> 抓取: 2026-11-18

音色复刻 - 阿里云百炼
Documentation Index
Fetch the complete documentation index at:
/llms.txt
Use this file to discover all available pages before exploring further.
Skip to main content
阿里云百炼
home page
中文
搜索
⌘K
控制台
控制台
Token Plan
模型
Agent
模型 API
Agent API
CLI
产品动态
模型
音色复刻
开始使用
模型服务概览
选择模型
错误码
限流
地域和服务部署范围
qwen4-max（最新模型）
模型列表
模型计费
新人免费额度
模型调用计费
模型训练与部署计费
吞吐预留计费
节省计划与资源包
账单查询与成本管理
预算管理
模型调用
文本
视觉
语音
语音识别
语音合成
语音合成概述
实时语音合成
非实时语音合成
音色列表
音色定制
音色复刻
音色设计
SSML 与 LaTeX
语音合成最佳实践
音频生成
语音转语音
向量
全模态
模型推理
Prime 模式
吞吐预留
批量推理
专属部署
智能路由
模型训练
数据管理
模型调优
模型评测
模型压缩
我的模型
用量监控
模型用量
监控告警
资产中心
资产中心
安全合规
权限管理
API Key 防泄漏最佳实践
API Key 泄漏排查
传输安全
私网访问配置
输入输出 AI 安全护栏
模型备案信息公示
应用合规备案
合规资质与隐私说明
实践教程
文生文Prompt指南
文生图Prompt指南
万相3.0视频生成Prompt指南
视频生成Prompt指南
基于LlamaIndex构建RAG应用
自定义模型最佳实践
借助大模型将文档转换为视频
限流应对最佳实践
显式缓存最佳实践
三方模型调用教程
实时音视频接入
技术解决方案
历史模型指南
服务支持
常见问题
相关协议
售后说明
首页
模型
模型调用
语音
语音合成
音色定制
音色复刻
音色复刻
根据音频样本创建自定义音色，用于语音合成或实时语音对话。
​
功能介绍
音色复刻适用于个性化语音助手、品牌专属播报和有声内容定制等场景，无需训练模型。
如需通过自然语言描述创建音色，无需提供音频样本，请使用
音色设计
。
​
准备工作
获取 API Key
，并将其配置到环境变量
DASHSCOPE_API_KEY
。
获取业务空间 ID，将示例中的
YOUR_WORKSPACE_ID
（SDK 示例中的
{WorkspaceId}
）替换为真实值。获取方式请参见
地域与接入域名
。
使用 HTTP 方式时，安装 Python HTTP 库
requests
：
Copy
Copy
pip
install
requests
使用 Python SDK 方式时，安装
DashScope SDK
（需 2.0.1 及以上版本）：
Copy
Copy
# 本文档示例基于 DashScope Python SDK 2.0 编写，需 2.0.1 及以上版本
pip
install
-U
"dashscope>=2.0.1"
准备符合
音频要求
的音频文件。Qwen-Audio-TTS、Qwen-Audio-Realtime 和 CosyVoice 支持公网 URL 或 Base64 Data URI；MiniMax 仍使用公网 URL。以下示例使用
示例音频
的 URL，本地音频的编码和传参方式请参见
HTTP API
。
​
开始使用
Qwen-Audio-TTS / Qwen-Audio-Realtime / CosyVoice 的复刻音色在创建时绑定到
target_model
，不能跨模型使用。如需让多个模型使用同一段音频的声音，应为每个模型分别创建音色。
Qwen-Audio-TTS / CosyVoice
Qwen-Audio-Realtime
MiniMax
Qwen-Audio-TTS 和 CosyVoice 使用相同的音色创建和基础合成流程。以下以 qwen-audio-3.1-tts-plus 为例。
创建音色
：传入参考音频 URL（HTTP 方式还支持 Base64 Data URI，SDK 方式使用公网 URL），
target_model
指定目标模型，
prefix
为音色名称前缀。
合成语音
：将返回的音色 ID 传入
voice
，使用同一个目标模型合成语音并保存音频。
Python SDK
HTTP
Copy
Copy
import
os
import
dashscope
# 以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
client
=
dashscope.Client(
# 若没有将API Key配置到环境变量中，请将下行替换为自己的API Key：api_key="sk-xxx"
api_key
=
os.getenv(
"DASHSCOPE_API_KEY"
),
workspace
=
"
{WorkspaceId}
"
,
region
=
"cn-beijing"
,
)
target_model
=
"qwen-audio-3.1-tts-plus"
# 创建音色。
voice
=
client.audio.voices.create(
target_model
=
target_model,
prefix
=
"myvoice"
,
url
=
"https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/cosyvoice/cosyvoice-zeroshot-sample.wav"
,
)
voice_id
=
voice.voice_id
print
(
f
"voice_id:
{
voice_id
}
"
)
# 使用绑定模型和返回的音色 ID 合成语音。
audio
=
client.audio.tts.synthesize(
"今天天气晴朗，适合外出散步。祝你度过愉快的一天。"
,
model
=
target_model,
voice
=
voice_id,
format
=
"wav"
,
sample_rate
=
24000
,
)
with
open
(
"output.wav"
,
"wb"
)
as
f:
f.write(audio)
Copy
Copy
import
os
import
time
import
requests
workspace_id
=
"YOUR_WORKSPACE_ID"
target_model
=
"qwen-audio-3.1-tts-plus"
base_url
=
f
"https://
{
workspace_id
}
.cn-beijing.maas.aliyuncs.com/api/v1"
headers
=
{
"Authorization"
:
f
"Bearer
{
os.environ[
'DASHSCOPE_API_KEY'
]
}
"
}
response
=
requests.post(
f
"
{
base_url
}
/services/audio/tts/customization"
,
headers
=
headers,
json
=
{
"model"
:
"voice-enrollment"
,
"input"
: {
"action"
:
"create_voice"
,
"target_model"
: target_model,
"prefix"
:
"myvoice"
,
"audio"
:
"https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/cosyvoice/cosyvoice-zeroshot-sample.wav"
,
},
},
timeout
=
60
,
)
response.raise_for_status()
voice_id
=
response.json()[
"output"
][
"voice_id"
]
print
(
f
"voice_id:
{
voice_id
}
"
)
for
_
in
range
(
30
):
response
=
requests.post(
f
"
{
base_url
}
/services/audio/tts/customization"
,
headers
=
headers,
json
=
{
"model"
:
"voice-enrollment"
,
"input"
: {
"action"
:
"query_voice"
,
"voice_id"
: voice_id},
},
timeout
=
60
,
)
response.raise_for_status()
status
=
response.json()[
"output"
][
"status"
]
if
status
==
"OK"
:
break
if
status
!=
"DEPLOYING"
:
raise
RuntimeError
(
f
"Voice status:
{
status
}
"
)
time.sleep(
1
)
else
:
raise
TimeoutError
(
"Voice is not ready"
)
response
=
requests.post(
f
"
{
base_url
}
/services/audio/tts/SpeechSynthesizer"
,
headers
=
headers,
json
=
{
"model"
: target_model,
"input"
: {
"text"
:
"今天天气晴朗，适合外出散步。祝你度过愉快的一天。"
,
"voice"
: voice_id,
"format"
:
"wav"
,
"sample_rate"
:
24000
,
},
},
timeout
=
60
,
)
response.raise_for_status()
audio_url
=
response.json()[
"output"
][
"audio"
][
"url"
]
audio_response
=
requests.get(audio_url,
timeout
=
60
)
audio_response.raise_for_status()
with
open
(
"output.wav"
,
"wb"
)
as
f:
f.write(audio_response.content)
运行后，合成音频保存为
output.wav
。保存打印的音色 ID，后续可继续使用。
Qwen-Audio-Realtime 的复刻音色用于自定义实时语音对话的回复声音。以下以 qwen-audio-3.1-realtime-plus 为例创建音色。
Python SDK
HTTP
Copy
Copy
import
os
import
dashscope
# 以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
client
=
dashscope.Client(
# 若没有将API Key配置到环境变量中，请将下行替换为自己的API Key：api_key="sk-xxx"
api_key
=
os.getenv(
"DASHSCOPE_API_KEY"
),
workspace
=
"
{WorkspaceId}
"
,
region
=
"cn-beijing"
,
)
target_model
=
"qwen-audio-3.1-realtime-plus"
# 创建音色。
voice
=
client.audio.voices.create(
target_model
=
target_model,
prefix
=
"myvoice"
,
url
=
"https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/cosyvoice/cosyvoice-zeroshot-sample.wav"
,
)
print
(
f
"voice_id:
{
voice.voice_id
}
"
)
Copy
Copy
import
os
import
time
import
requests
workspace_id
=
"YOUR_WORKSPACE_ID"
target_model
=
"qwen-audio-3.1-realtime-plus"
base_url
=
f
"https://
{
workspace_id
}
.cn-beijing.maas.aliyuncs.com/api/v1"
headers
=
{
"Authorization"
:
f
"Bearer
{
os.environ[
'DASHSCOPE_API_KEY'
]
}
"
}
response
=
requests.post(
f
"
{
base_url
}
/services/audio/tts/customization"
,
headers
=
headers,
json
=
{
"model"
:
"voice-enrollment"
,
"input"
: {
"action"
:
"create_voice"
,
"target_model"
: target_model,
"prefix"
:
"myvoice"
,
"audio"
:
"https://dashscope.oss-cn-beijing.aliyuncs.com/samples/audio/cosyvoice/cosyvoice-zeroshot-sample.wav"
,
},
},
timeout
=
60
,
)
response.raise_for_status()
voice_id
=
response.json()[
"output"
][
"voice_id"
]
print
(
f
"voice_id:
{
voice_id
}
"
)
for
_
in
range
(
30
):
response
=
requests.post(
f
"
{
base_url
}
/services/audio/tts/customization"
,
headers
=
headers,
json
=
{
"model"
:
"voice-enrollment"
,
"input"
: {
"action"
:
"query_voice"
,
"voice_id"
: voice_id},
},
timeout
=
60
,
)
response.raise_for_status()
status
=
response.json()[
"output"
][
"status"
]
if
status
==
"OK"
:
break
if
status
!=
"DEPLOYING"
:
raise
RuntimeError
(
f
"Voice status:
{
status
}
"
)
time.sleep(
1
)
else
:
raise
TimeoutError
(
"Voice is not ready"
)
建立实时语音对话连接后，在
首次
session.update
事件中，将
session.voice
设置为返回的音色 ID（替换下方的
VOICE_ID
）。会话模型必须与创建音色时的
target_model
一致。
Copy
Copy
{
"type"
:
"session.update"
,
"session"
: {
"voice"
:
"VOICE_ID"
}
}
MiniMax 通过 HTTP API 创建音色，并支持非实时语音合成。
创建音色
：用
voice_id
指定新音色的 ID，
audio_url
指定可访问的音频 URL，
text
指定试听文本。请求返回试听音频，费用见
计费说明
。
Copy
Copy
curl
-X
POST
'https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation'
\
-H
"Authorization: Bearer
$DASHSCOPE_API_KEY
"
\
-H
'Content-Type: application/json; charset=utf-8'
\
-d
'{
"input": {
"action": "voice_clone",
"voice_id": "my-custom-voice",
"audio_url": "https://your-audio-url.wav",
"text": "你说是什么就是什么"
},
"model": "MiniMax/speech-2.8-turbo"
}'
合成语音
：将创建时指定的
voice_id
传入
voice_setting.voice_id
。
Copy
Copy
curl
-X
POST
"https://dashscope.aliyuncs.com/api/v1/services/aigc/multimodal-generation/generation"
\
-H
"Authorization: Bearer
$DASHSCOPE_API_KEY
"
\
-H
"Content-Type: application/json"
\
-d
'{
"model": "MiniMax/speech-2.8-turbo",
"input": {
"text": "今天天气怎么样？",
"voice_setting": {
"voice_id": "my-custom-voice",
"speed": 1,
"vol": 1,
"pitch": 0
},
"audio_setting": {
"sample_rate": 32000,
"bitrate": 128000,
"format": "mp3",
"channel": 1
}
}
}'
更多音色复刻参数与示例请参见
HTTP API
、
Python SDK
和
Java SDK
。
使用复刻音色进行语音合成或实时语音对话的调用方式，请参见：
Qwen-Audio-TTS
：
WebSocket 接入
、
AOQ 接入
CosyVoice
：
WebSocket 接入
、
AOQ 接入
Qwen-Audio-Realtime
：
WebSocket 接入
、
WebRTC 接入
、
AOQ 接入
MiniMax
：
非实时语音合成 API 参考
​
音频要求
输入音频的质量会影响音色的相似度和自然度。按目标模型的规格准备样本，并参照下方录音建议减少噪声、混响和其他人声。
Qwen-Audio-TTS / Qwen-Audio-Realtime / CosyVoice
MiniMax
项目
要求
支持格式
WAV（16-bit）、MP3、M4A
音频时长
推荐 10～20 秒，最长不超过 60 秒。
文件大小
≤ 10 MB
采样率
≥ 16 kHz
声道
单声道或双声道。双声道音频仅处理首声道，首声道需包含有效人声。
内容
至少包含 5 秒连续清晰的朗读内容，其余部分仅允许短暂停顿（≤ 2 秒）。避免背景音乐、环境噪声和其他人声。使用正常语速的说话音频，不使用歌曲或唱歌录音。
支持语言
Qwen-Audio-TTS / Qwen-Audio-Realtime
：中文（普通话、广东话、重庆话、东北话、甘肃话、贵州话、浙江话、河北话、河南话、湖北话、湖南话、江西话、宁波话、宁夏话、青岛话、陕西话、山西话、山东话、上海话、四川话、云南话）、英语、日语、韩语、俄语、法语、德语、葡萄牙语、泰语、印尼语、越南语、西班牙语、意大利语、马来西亚语、菲律宾语、阿拉伯语
CosyVoice
：参考音频支持的语言因驱动音色的目标模型而异。
点击查看 CosyVoice 各模型支持的语言
cosyvoice-v3.5-plus、cosyvoice-v3.5-flash、cosyvoice-v3-flash
：中文（普通话、广东话、东北话、甘肃话、贵州话、河南话、湖北话、江西话、闽南话、宁夏话、山西话、陕西话、山东话、上海话、四川话、天津话、云南话）、英文、法语、德语、日语、韩语、俄语、葡萄牙语、泰语、印尼语、越南语
cosyvoice-v3-plus
：中文（普通话、广东话、东北话、甘肃话、贵州话、河南话、湖北话、江西话、闽南话、宁夏话、山西话、陕西话、山东话、上海话、四川话、天津话、云南话）、英文、法语、德语、日语、韩语、俄语
cosyvoice-v2
：中文（普通话）、英文
项目
要求
支持格式
MP3、M4A、WAV
音频时长
不低于 10 秒，最长不超过 5 分钟
文件大小
≤ 20 MB
内容
音频应包含连续清晰的朗读内容（无背景音），停顿时长不超过 2 秒。整段音频应避免出现背景音乐、环境噪音或其他人声。请使用正常语速的说话音频，不要上传歌曲或唱歌录音。
支持语言
无特殊限制
清晰、自然的录音有助于获得高质量的参考音频并保留声音特征。录音前可参考以下录音与操作建议。
点击查看录音与操作建议
录音设备
可使用手机、数字录音笔、专业录音机等。建议使用支持高采样率（≥ 24 kHz）录音的设备，以满足音频要求。
录音环境
场地
建议在 10 平方米以内的小型封闭空间录音。
优先选择配有吸音材料（如吸音棉、地毯、窗帘）的房间。
避免空旷大厅、会议室、教室等高混响场所。
噪音控制
室外噪音：关闭门窗，避免交通、施工等干扰。
室内噪音：关闭空调、风扇、日光灯镇流器等设备；可通过手机录制环境音并放大播放，识别潜在噪音源。
混响控制
混响会导致声音模糊、清晰度下降。
减少光滑表面反射：拉上窗帘、打开衣柜门、铺放衣物或床单覆盖桌面/柜面。
利用不规则物体（如书架、软包家具）实现声波漫反射。
录音文案
内容无特殊限制，建议与目标应用场景一致。
避免短句（如你好、是的），应使用完整句子。
保持语义连贯，朗读时避免频繁停顿（建议至少连续 3 秒无中断）。
录音全程保持一致的语速，避免开头或结尾语速过快导致合成时出现卡顿。
可加入适当情绪表达（如温暖、亲切、严肃），避免机械朗读。
不包含敏感词汇（如政治、色情、暴力相关内容），否则会导致复刻失败。
操作建议
以普通卧室为例，完成降噪和混响控制后：
提前熟悉文案，设定角色语气，自然演绎。
与录音设备保持约 10 厘米距离，避免喷麦或信号过弱。
​
音色管理
Qwen-Audio-TTS、Qwen-Audio-Realtime 和 CosyVoice 使用相同的音色查询、更新与删除接口。具体接口与参数请参见
音色复刻 HTTP API 参考
。
查询音色列表
：查看账号下已有的自定义音色。
查询音色详情
：查看创建时间、绑定模型等信息。
更新音色
：替换参考音频，保留原有音色 ID。
删除音色
：删除不再使用的音色，释放配额。
创建的音色默认长期有效。保存音色 ID，需要时可通过查询接口确认音色是否可用。
MiniMax 的音色查询与删除请参见
声音管理
。
​
支持模型
华北2（北京）
新加坡
Qwen-Audio-TTS
：qwen-audio-3.1-tts-plus、qwen-audio-3.1-tts-flash、qwen-audio-3.0-tts-plus、qwen-audio-3.0-tts-flash
Qwen-Audio-Realtime
：qwen-audio-3.1-realtime-plus、qwen-audio-3.1-realtime-flash、qwen-audio-3.0-realtime-plus、qwen-audio-3.0-realtime-flash
CosyVoice
：cosyvoice-v3.5-plus、cosyvoice-v3.5-flash、cosyvoice-v3-plus、cosyvoice-v3-flash、cosyvoice-v2
MiniMax
：MiniMax/speech-2.8-hd、MiniMax/speech-02-hd、MiniMax/speech-2.8-turbo、MiniMax/speech-02-turbo
Qwen-Audio-TTS
：qwen-audio-3.1-tts-plus、qwen-audio-3.1-tts-flash、qwen-audio-3.0-tts-plus、qwen-audio-3.0-tts-flash
CosyVoice
：cosyvoice-v3-plus、cosyvoice-v3-flash
​
配额与限制
音色数量
：每个阿里云百炼账号的自定义音色总数上限为 1000 个。音色复刻和音色设计共用该配额，不按模型分别计算。
达到上限后，新的音色复刻或音色设计创建请求将失败。需先删除不再使用的音色，释放配额后再创建。
MiniMax 创建的音色不受上述数量配额约束。
​
计费说明
Qwen-Audio-TTS / Qwen-Audio-Realtime / CosyVoice
：创建音色免费。使用复刻音色合成语音或进行实时语音对话时，按目标模型计费。具体费用请参见
模型计费
。
MiniMax
：音色复刻本身不计费。复刻请求生成的试听音频按同步语音合成单价计费；首次使用复刻音色进行语音合成时，扣除 9.9 元音色解锁费用，且无免费额度。
上一页
音色设计
通过自然语言描述创建自定义音色，试听预览后用于语音合成。
下一页
本页目录
功能介绍
准备工作
开始使用
音频要求
音色管理
支持模型
配额与限制
计费说明
Powered by Real Knowledge Buddy
阿里云百炼
home page
中文
模型
开始使用
模型服务概览
选择模型
错误码
限流
地域和服务部署范围
qwen4-max（最新模型）
模型列表
模型计费
新人免费额度
模型调用计费
模型训练与部署计费
吞吐预留计费
节省计划与资源包
账单查询与成本管理
预算管理
模型调用
文本
视觉
语音
语音识别
语音合成
语音合成概述
实时语音合成
非实时语音合成
音色列表
音色定制
音色复刻
音色设计
SSML 与 LaTeX
语音合成最佳实践
音频生成
语音转语音
向量
全模态
模型推理
Prime 模式
吞吐预留
批量推理
专属部署
智能路由
模型训练
数据管理
模型调优
模型评测
模型压缩
我的模型
用量监控
模型用量
监控告警
资产中心
资产中心
安全合规
权限管理
API Key 防泄漏最佳实践
API Key 泄漏排查
传输安全
私网访问配置
输入输出 AI 安全护栏
模型备案信息公示
应用合规备案
合规资质与隐私说明
实践教程
文生文Prompt指南
文生图Prompt指南
万相3.0视频生成Prompt指南
视频生成Prompt指南
基于LlamaIndex构建RAG应用
自定义模型最佳实践
借助大模型将文档转换为视频
限流应对最佳实践
显式缓存最佳实践
三方模型调用教程
实时音视频接入
技术解决方案
历史模型指南
服务支持
常见问题
相关协议
售后说明