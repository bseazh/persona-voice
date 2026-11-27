# realtime-api-overview

> 来源: https://docs.bailian.console.aliyun.com/zh/model-studio/realtime-api-overview
> 抓取: 2026-11-18

Realtime API 概述 - 阿里云百炼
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
概述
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
Realtime API
概述
Realtime API 概述
了解 Realtime API 支持的模型、接入方式、鉴权流程及现有教程和 Demo。
Realtime API 支持实时多模态交互、语音识别、语音合成、语音对话和音视频翻译。先查找所需模型支持的接入方式，再根据应用场景选择并进入对应的接入文档。
​
模型与协议支持
下表列出各模型和应用支持的协议。点击“支持”查看对应的接入文档。
模型/应用类型
模型
WebSocket
WebRTC
AOQ
实时全模态
qwen3.8-omni-flash-realtime、qwen3.5-omni-plus-realtime、qwen3.5-omni-flash-realtime
支持
支持
支持
实时语音合成
qwen-audio-3.1-tts-plus、qwen-audio-3.1-tts-flash、qwen-audio-3.0-tts-flash、qwen-audio-3.0-tts-plus
支持
不支持
支持
CosyVoice系列模型
支持
不支持
支持
实时语音识别
qwen-audio-3.1-asr-flash-message、qwen-audio-3.1-asr-flash-streaming、qwen-audio-3.0-asr-flash-streaming、Fun-ASR-Realtime系列模型
Qwen-Audio-ASR-Message
Qwen-Audio-ASR-Streaming
Fun-ASR-Realtime
不支持
Qwen-Audio-ASR-Message
Qwen-Audio-ASR-Streaming
Fun-ASR-Realtime
实时语音对话
qwen-audio-3.1-realtime-plus、qwen-audio-3.1-realtime-flash、qwen-audio-3.0-realtime-plus、qwen-audio-3.0-realtime-flash
支持
支持
支持
实时语音翻译
Qwen-Livetranslate-Realtime 系列模型
支持
支持
支持
多模态开发套件
multimodal-dialog
支持
支持
支持
模型的名称、上下文、价格、快照版本等信息请参见
阿里云百炼控制台
；并发限流条件请参考
限流
。
​
接入方式选择
Realtime API 支持 WebSocket、WebRTC 和 AOQ（AI over QUIC）三种接入方式。可用方式及输入、输出能力以所选模型的接入文档为准。
维度
WebSocket
WebRTC
AOQ
适用场景
实时语音和多模态交互、服务端集成、快速原型验证
浏览器实时音视频交互、已有 WebRTC 基础设施的应用
需要弱网优化及音视频、模型事件协同传输的原生应用
浏览器兼容性
原生支持；需满足对应接口的鉴权要求
原生支持
当前 AOQ SDK 不提供浏览器接入
回声消除/降噪
由客户端使用的音频采集与处理组件提供
由浏览器或 WebRTC 客户端提供，依平台与配置而定
以所用平台的 AOQ SDK 音频配置为准
端侧平台支持
全平台（任何支持 WebSocket 的环境）
浏览器、移动端
移动端、桌面端和 Linux，详见
AOQ SDK 下载
Token Plan
支持
支持
支持
WebSocket
：适用于实时语音和多模态交互、服务端集成及原型验证。通过 DashScope SDK 可快速实现实时语音对话。
WebRTC
：适用于需要浏览器原生支持或已有 WebRTC 基础设施的实时音视频交互。
AOQ
：AOQ 基于 QUIC，面向弱网下的实时交互进行优化，支持音视频与模型事件分轨传输，适用于需要集成媒体采集、编解码和播放能力的原生应用。
​
接入准备
确认
调用地域和接入域名
，获取该地域和业务空间对应的
API Key
。
首次使用时，按控制台提示开通服务。创建后请立即复制并妥善保存 API Key，通过环境变量管理，勿嵌入客户端或提交到代码仓库。
使用 AOQ 时，按客户端平台下载
AOQ SDK
。
​
鉴权方式
Realtime API 使用 API Key 进行身份认证。无论选择 AOQ、WebRTC 还是 WebSocket 协议接入，均通过 HTTP 请求头中的
Authorization
字段携带 Bearer Token 完成身份验证。
WebRTC 和 WebSocket 在建连时鉴权；AOQ 在 AppServer 请求连接凭证时使用 API Key 鉴权，客户端随后使用临时 Token 建连。连接建立后的数据传输无需重复鉴权。
​
建连鉴权详解
WebSocket
WebRTC
AOQ
WebSocket 在建立连接时通过 HTTP 请求头携带 API Key 进行鉴权，具体要求参见对应模型的接入文档。
Qwen-Omni-Realtime
Qwen-Audio-TTS
CosyVoice
Qwen-Audio-ASR-Message
Qwen-Audio-ASR-Streaming
Fun-ASR-Realtime
Qwen-Audio-Realtime
Qwen-LiveTranslate-Realtime
多模态开发套件
WebRTC 通过 HTTP POST 请求完成 SDP 交换，鉴权在此阶段完成。客户端将 Offer SDP 发送至服务端，服务端返回 Answer SDP。
Qwen-Omni-Realtime
Qwen-Audio-Realtime
Qwen-LiveTranslate-Realtime
AOQ 采用
服务端代理鉴权
模式：API Key 仅在业务 AppServer 侧使用，客户端通过网关返回的临时 Token 建连，避免 API Key 暴露在客户端。
获取连接凭证
AOQ 支持即时鉴权和预鉴权两种方式：即时鉴权在业务需要建连时获取凭证，随即建立媒体连接；预鉴权提前获取并缓存凭证，业务需要时再建连，减少建连时等待信令 HTTP 请求的耗时。
即时鉴权
预鉴权
业务需要媒体连接时，由 AppServer 请求连接凭证并返回客户端，客户端随即调用
connect(config)
建连。
AppServer 提前请求连接凭证，客户端缓存完整连接参数，业务需要媒体连接时再调用
connect(config)
。
Token 的默认有效期为 5 分钟；如需延长，请联系售后支持。Token 过期后，需重新获取连接凭证。
请求路径
模型系列
建连请求路径
Qwen-Omni-Realtime、Qwen-Audio-Realtime、Qwen-Livetranslate-Realtime
/api/v1/webrtc/realtime
Qwen-Audio-TTS、CosyVoice、Qwen-Audio-ASR-Streaming、Qwen-Audio-ASR-Message、Fun-ASR-Realtime
/api/v1/webrtc/inference
请求说明
参数
位置与类型
说明
{endpoint}
URL ·
string
必填。使用所选地域和业务空间的
接入域名
。使用 Token Plan 时，域名中的
WorkspaceId
固定为
token-plan
。
model
查询参数 ·
string
必填。待调用的模型 ID，建连路径按上表中的模型系列选择。
Authorization
请求头 ·
string
必填。格式为
Bearer <API_KEY>
，使用与接入域名对应的 API Key。
Content-Type
请求头 ·
string
必填。固定为
application/json
。
x-dashscope-rtc-transport
请求头 ·
string
必填。固定为
moq
，指定使用 AOQ 协议。
clientIp
请求体 ·
string
选填。客户端真实公网 IP，用于选择 Relay 接入点；不传时使用请求来源 IP。
serverPassiveConnect
请求体 ·
boolean
选填。传
true
时使用预鉴权模式；不传时使用即时鉴权模式。此参数仅用于请求网关，无需在
AoqConnectConfig
中新增字段。
以下以 qwen3.8-omni-flash-realtime 为例，使用对应的
{endpoint}
和环境变量
DASHSCOPE_API_KEY
。调用 Inference 路径的模型时，将请求路径改为
/api/v1/webrtc/inference
，并设置对应的
model
。
即时鉴权请求
预鉴权请求
Copy
Copy
curl
-X
POST
\
"https://{endpoint}/api/v1/webrtc/realtime?model=qwen3.8-omni-flash-realtime"
\
-H
"Authorization: Bearer ${
DASHSCOPE_API_KEY
}"
\
-H
"Content-Type: application/json"
\
-H
"x-dashscope-rtc-transport: moq"
\
-d
'{}'
Copy
Copy
curl
-X
POST
\
"https://{endpoint}/api/v1/webrtc/realtime?model=qwen3.8-omni-flash-realtime"
\
-H
"Authorization: Bearer ${
DASHSCOPE_API_KEY
}"
\
-H
"Content-Type: application/json"
\
-H
"x-dashscope-rtc-transport: moq"
\
-d
'{"serverPassiveConnect":true}'
返回说明
字段
类型
说明与 SDK 映射
sid
string
会话唯一标识，填入
AoqConnectConfig.sid
。
aoqTokenForClient
string
客户端临时连接 Token，填入
AoqConnectConfig.token
。
clientRelayEndpoints
array
Relay 接入点数组，填入
relayEndpoints
。每项包含
endpoint
、
port
和
route_index
；将
route_index
映射为 SDK 的
routeIndex
，缺省时使用数组下标。
clientRelayCertFingerprint
string
Relay TLS 证书指纹，填入
AoqConnectConfig.certFingerprint
。
sidExpiresInSecs
integer
会话有效期（秒）。过期后需重新获取，否则建立连接将失败。
extraInfo.workspaceIdHash
string
业务空间 ID 的哈希值，填入
AoqConnectConfig.workspaceIdHash
。
两种模式的响应结构相同。下例为即时鉴权的响应示例，字段值以实际返回为准。
Copy
Copy
{
"sid"
:
"<session_id>"
,
"aoqTokenForClient"
:
"<token>"
,
"clientRelayEndpoints"
: [
{
"endpoint"
:
"192.0.2.1"
,
"port"
:
8443
,
"route_index"
:
0
}
],
"clientRelayCertFingerprint"
:
"sha256/<fingerprint>"
,
"sidExpiresInSecs"
:
7200
,
"extraInfo"
: {
"workspaceIdHash"
:
"<workspace_id_hash>"
}
}
​
开发资源
​
WebRTC 教程
通过WebRTC使用qwen3.8-omni-flash-realtime实现实时通话
通过WebRTC使用多模态交互套件实现实时通话
​
AOQ 教程与 Demo
通过AOQ使用qwen3.8-omni-flash-realtime实现实时通话
使用 AOQ 接入 qwen3.8-omni-flash-realtime 实现按键语音对话
使用 AOQ 接入 qwen-audio-3.1-asr-flash-streaming 实现语音输入法
使用 AOQ 接入 qwen3.8-livetranslate-flash-realtime 实现实时语音翻译
使用 AOQ 接入 qwen-audio-3.0-tts-flash 实现语音合成
使用 AOQ 接入 fun-asr-realtime 实现实时语音识别
使用 AOQ 接入 qwen-audio-3.1-realtime-plus 实现实时语音对话
使用 Android Demo 验证 AOQ 接入效果。扫描二维码下载 APK，安装后配置 API Key 和
workspaceId
，即可体验 Demo 支持的部分模型。
上一页
实时多模态
下一页
本页目录
模型与协议支持
接入方式选择
接入准备
鉴权方式
建连鉴权详解
开发资源
WebRTC 教程
AOQ 教程与 Demo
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