# voice-design-api-references

> 来源: https://docs.bailian.console.aliyun.com/zh/model-studio/voice-design-api-references
> 抓取: 2026-11-18

音色设计 API 参考 - 阿里云百炼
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
模型 API
音色设计
使用 API
获取与配置 API Key
错误码
安装SDK
SDK Expert
SDK 1.x 历史用法参考
Base URL总览
文本生成
OpenAI兼容-Chat
OpenAI兼容-Responses
Anthropic兼容-Messages
DashScope
图像生成
千问
万相
Z-Image
可灵
Vidu
创意工具
视频生成
HappyHorse
万相
人像驱动
爱诗
可灵
Vidu
MiniMax
Realtime API
概述
实时多模态
实时语音识别
实时语音合成
实时语音对话
实时音视频翻译
AOQ SDK
多模态交互开发套件
音频（非实时）
概述
语音识别
语音合成
音频生成
音视频翻译
音色定制
音色复刻
音色设计
世界模型
HappyOyster
3D模型生成
Tripo
向量与排序
通用文本向量
多模态向量
排序模型（Rerank）
翻译模型
文本翻译
图像翻译
全模态翻译
决策模型
决策模型
更多模型
意图理解
Qwen-Deep-Research 深入研究模型
Qwen-OCR 文字提取模型
GUI-Plus 界面交互专用模型
工具包/框架
OpenAI兼容-Chat
OpenAI兼容-Responses
OpenAI兼容-Vision
OpenAI兼容-File
OpenAI兼容-Batch（文件输入）
OpenAI兼容-Batch Chat
OpenAI兼容-Embedding
OpenAI兼容-Conversations
LangChain
模型生产
吞吐预留 API参考
智能路由 API 参考
模型调优
模型部署
模型压缩
文件管理
上传文件
查询和管理文件
账单
查询账单概览
查询账单趋势
模型管理
查询模型列表
查询模型限流
更新模型限流
查询模型授权
更新模型授权
更多
生成临时API Key
管理异步任务
配置异步任务回调
子业务空间的模型调用
上传文件获取临时URL
DashScope SDK连接复用配置
首页
模型 API
音色定制
音色设计
音色设计 API 参考
本文介绍声音设计的HTTP API接口详情，包括创建音色、查询音色列表、查询音色详情和删除音色四个操作。
用户指南：
声音设计
。
​
接口地址
华北2（北京）
POST https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization
调用时请将
{WorkspaceId}
替换为真实的
Workspace ID
。
阿里云百炼为华北2（北京）地域推出了业务空间专属域名，能够为推理请求提供卓越的性能和更高的稳定性，建议迁移至新域名：
华北2（北京）地域：从
dashscope.aliyuncs.com
迁移至
{WorkspaceId}.cn-beijing.maas.aliyuncs.com
{WorkspaceId}
需要替换为真实的
Workspace ID
。现有域名仍可正常使用。
​
请求头
参数
类型
是否必选
说明
Authorization
string
是
鉴权令牌，格式为
Bearer <your_api_key>
，使用时，将"
<your_api_key>
"替换为实际的API Key。
Content-Type
string
是
请求体的媒体类型。固定为
application/json
。
​
创建音色
请求体
model
string
（必选）
声音设计模型。取值：
voice-enrollment
：Qwen-Audio-TTS/CosyVoice声音设计。
input
object
（必选）
输入参数对象。
属性
action
string
（必选）
操作类型。
Qwen-Audio-TTS/CosyVoice（
voice-enrollment
）：固定为
create_voice
。
target_model
string
（必选）
驱动音色的语音合成模型。必须与后续调用语音合成接口时使用的模型一致，否则合成会失败。
voice_prompt
string
（必选）
声音描述文本，仅支持中文和英文。
Qwen-Audio-TTS/CosyVoice（
voice-enrollment
）：最大长度500字符。
preview_text
string
（必选）
预览音频对应的文本。
Qwen-Audio-TTS/CosyVoice（
voice-enrollment
）：最小长度15字符，最大长度200字符，支持中文和英文。
prefix
string
（必选）
仅适用于Qwen-Audio-TTS/CosyVoice（model为
voice-enrollment
时）。
音色名称前缀，仅允许数字和英文字母，不超过10个字符。生成的音色名格式：
{target_model}-vd-{prefix}-{唯一标识}
language_hints
array[string]
（可选）
仅适用于Qwen-Audio-TTS/CosyVoice（model为
voice-enrollment
时）。
指定生成音色的语言倾向，影响音色的语言特征和发音倾向，建议根据实际使用场景选择对应语言代码。若使用该参数，设置的语种须与
preview_text
的语种一致。
此参数为数组，但当前版本仅处理第一个元素。
取值范围：
zh：中文
en：英文
默认值：["zh"]。
parameters
object
（可选）
声音设计的参数配置。
属性
sample_rate
int
（可选）
预览音频采样率（Hz）。
Qwen-Audio-TTS/CosyVoice支持：16000、24000、48000。
默认值：24000。
response_format
string
（可选）
预览音频格式。
Qwen-Audio-TTS/CosyVoice支持：pcm、wav、mp3。
默认值：wav。
以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
Qwen-Audio-TTS/CosyVoice声音设计
Copy
Copy
curl
-X
POST
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization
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
"model": "voice-enrollment",
"input": {
"action": "create_voice",
"target_model": "cosyvoice-v3.5-plus",
"voice_prompt": "沉稳的中年男性，音色低沉浑厚",
"preview_text": "各位听众朋友们大家好，欢迎收听本期节目",
"prefix": "announcer",
"language_hints": ["zh"]
},
"parameters": {
"sample_rate": 24000,
"response_format": "wav"
}
}'
返回体
request_id
string
本次调用的唯一标识符。
output
object
模型返回的数据。
属性
voice_id
string
音色 ID，可用于语音合成接口的
voice
参数。
preview_audio
object
预览音频数据。
属性
data
string
预览音频数据，Base64编码。
sample_rate
int
预览音频采样率（Hz）。
response_format
string
预览音频格式。
target_model
string
驱动音色的语音合成模型。
usage
object
本次请求用量信息。
属性
count
integer
创建的音色数量，固定为1。
Qwen-Audio-TTS/CosyVoice声音设计
Copy
Copy
{
"output"
: {
"preview_audio"
: {
"data"
:
"{base64_encoded_audio}"
,
"sample_rate"
:
24000
,
"response_format"
:
"wav"
},
"target_model"
:
"cosyvoice-v3.5-plus"
,
"voice_id"
:
"cosyvoice-v3.5-plus-vd-announcer-xxxxxx"
},
"usage"
: {
"count"
:
1
},
"request_id"
:
"xxxx-xxxx-xxxx"
}
​
查询音色列表
请求体
model
string
（必选）
声音设计模型。取值：
voice-enrollment
：Qwen-Audio-TTS/CosyVoice声音设计。
input
object
（必选）
输入参数对象。
属性
action
string
（必选）
固定为
list_voice
。
prefix
string
（可选）
仅适用于Qwen-Audio-TTS/CosyVoice。
按前缀筛选音色。
page_index
integer
（可选）
页码索引。
page_size
integer
（可选）
每页包含数据条数。
以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
Qwen-Audio-TTS/CosyVoice
Copy
Copy
curl
-X
POST
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization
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
"model": "voice-enrollment",
"input": {
"action": "list_voice",
"prefix": "myvoice",
"page_size": 10,
"page_index": 0
}
}'
返回体
request_id
string
本次调用的唯一标识符。
output
object
模型返回的数据。
属性
voice_list
array[object]
查询到的音色列表。
属性
voice_id
string
音色 ID，可用于语音合成接口的
voice
参数。
gmt_create
string
创建时间。
gmt_modified
string
修改时间。
status
string
仅Qwen-Audio-TTS/CosyVoice返回。
音色状态，取值参见"音色状态说明"。
voice_prompt
string
声音描述文本。
preview_text
string
预览音频文本。
usage
object
本次请求用量信息。
属性
count
integer
固定为 1。
Qwen-Audio-TTS/CosyVoice
Copy
Copy
{
"output"
: {
"voice_list"
: [
{
"voice_id"
:
"cosyvoice-v3.5-plus-vd-announcer-xxxxxx"
,
"gmt_create"
:
"2025-12-10 14:54:09"
,
"gmt_modified"
:
"2025-12-10 17:47:48"
,
"status"
:
"OK"
,
"voice_prompt"
:
"沉稳的中年男性播音员"
,
"preview_text"
:
"各位听众朋友们，大家好"
}
]
},
"usage"
: {
"count"
:
1
},
"request_id"
:
"xxxx-xxxx-xxxx"
}
​
查询音色详情
请求体
model
string
（必选）
声音设计模型。取值：
voice-enrollment
：Qwen-Audio-TTS/CosyVoice声音设计。
input
object
（必选）
输入参数对象。
属性
action
string
（必选）
固定为
query_voice
。
voice_id
string
（必选）
仅适用于Qwen-Audio-TTS/CosyVoice。
要查询的音色ID。
以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
Qwen-Audio-TTS/CosyVoice
Copy
Copy
curl
-X
POST
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization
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
"model": "voice-enrollment",
"input": {
"action": "query_voice",
"voice_id": "yourVoiceId"
}
}'
返回体
request_id
string
本次调用的唯一标识符。
output
object
模型返回的数据。
属性
voice_id
string
音色 ID，可用于语音合成接口的
voice
参数。
gmt_create
string
创建时间。
gmt_modified
string
修改时间。
status
string
仅Qwen-Audio-TTS/CosyVoice返回。
音色状态，取值参见"音色状态说明"。
target_model
string
驱动音色的语音合成模型。
voice_prompt
string
仅Qwen-Audio-TTS/CosyVoice声音设计返回。
声音描述文本。
preview_text
string
仅Qwen-Audio-TTS/CosyVoice声音设计返回。
预览音频文本。
usage
object
本次请求用量信息。
属性
count
integer
固定为1。
Qwen-Audio-TTS/CosyVoice声音设计
Copy
Copy
{
"output"
: {
"voice_id"
:
"cosyvoice-v3.5-plus-vd-announcer-xxxxxx"
,
"gmt_create"
:
"2025-12-10 14:54:09"
,
"gmt_modified"
:
"2025-12-10 17:47:48"
,
"preview_text"
:
"各位听众朋友们，大家好"
,
"target_model"
:
"cosyvoice-v3.5-plus"
,
"status"
:
"OK"
,
"voice_prompt"
:
"沉稳的中年男性播音员，音色低沉浑厚"
},
"usage"
: {
"count"
:
1
},
"request_id"
:
"xxxx-xxxx-xxxx"
}
​
删除音色
请求体
model
string
（必选）
声音设计模型。取值：
voice-enrollment
：Qwen-Audio-TTS/CosyVoice声音设计。
input
object
（必选）
输入参数对象。
属性
action
string
（必选）
固定为
delete_voice
。
voice_id
string
（必选）
仅适用于Qwen-Audio-TTS/CosyVoice。
要删除的音色ID。
以下为华北2（北京）地域的配置，调用时请将"{WorkspaceId}"替换为真实的业务空间ID，各地域的配置不同。
Qwen-Audio-TTS/CosyVoice
Copy
Copy
curl
-X
POST
https://{WorkspaceId}.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/customization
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
"model": "voice-enrollment",
"input": {
"action": "delete_voice",
"voice_id": "yourVoiceId"
}
}'
返回体
request_id
string
本次调用的唯一标识符。
output
object
模型返回的数据，为空对象。
usage
object
本次请求用量信息。
属性
count
integer
固定为1。
Qwen-Audio-TTS/CosyVoice
Copy
Copy
{
"output"
: {},
"usage"
: {
"count"
:
1
},
"request_id"
:
"xxxx-xxxx-xxxx"
}
​
音色状态说明
音色创建后会经过审核流程。以下状态适用于 Qwen-Audio-TTS/CosyVoice（
model
为
voice-enrollment
）。
状态
说明
DEPLOYING
审核中/处理中。
OK
审核通过，可正常使用。
UNDEPLOYED
审核未通过，不可使用。
上一页
HappyOyster 概述
HappyOyster 是实时交互的开放式世界模型。输入一段自然语言 Prompt 和一张首帧图，即可生成一个可实时演绎、探索、互动的数字世界，输出为可进房的实时视频流。适用于互动剧、影视预演、AI 陪伴、可玩世界等场景。
下一页
Powered by Real Knowledge Buddy
阿里云百炼
home page
中文
模型 API
使用 API
获取与配置 API Key
错误码
安装SDK
SDK Expert
SDK 1.x 历史用法参考
Base URL总览
文本生成
OpenAI兼容-Chat
OpenAI兼容-Responses
Anthropic兼容-Messages
DashScope
图像生成
千问
万相
Z-Image
可灵
Vidu
创意工具
视频生成
HappyHorse
万相
人像驱动
爱诗
可灵
Vidu
MiniMax
Realtime API
概述
实时多模态
实时语音识别
实时语音合成
实时语音对话
实时音视频翻译
AOQ SDK
多模态交互开发套件
音频（非实时）
概述
语音识别
语音合成
音频生成
音视频翻译
音色定制
音色复刻
音色设计
世界模型
HappyOyster
3D模型生成
Tripo
向量与排序
通用文本向量
多模态向量
排序模型（Rerank）
翻译模型
文本翻译
图像翻译
全模态翻译
决策模型
决策模型
更多模型
意图理解
Qwen-Deep-Research 深入研究模型
Qwen-OCR 文字提取模型
GUI-Plus 界面交互专用模型
工具包/框架
OpenAI兼容-Chat
OpenAI兼容-Responses
OpenAI兼容-Vision
OpenAI兼容-File
OpenAI兼容-Batch（文件输入）
OpenAI兼容-Batch Chat
OpenAI兼容-Embedding
OpenAI兼容-Conversations
LangChain
模型生产
吞吐预留 API参考
智能路由 API 参考
模型调优
模型部署
模型压缩
文件管理
上传文件
查询和管理文件
账单
查询账单概览
查询账单趋势
模型管理
查询模型列表
查询模型限流
更新模型限流
查询模型授权
更新模型授权
更多
生成临时API Key
管理异步任务
配置异步任务回调
子业务空间的模型调用
上传文件获取临时URL
DashScope SDK连接复用配置