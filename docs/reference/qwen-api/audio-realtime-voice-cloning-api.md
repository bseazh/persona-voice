# audio-realtime-voice-cloning-api

> 来源: https://docs.bailian.console.aliyun.com/zh/model-studio/audio-realtime-voice-cloning-api
> 抓取: 2026-11-18

Qwen-Audio-Realtime 音色配置 - 阿里云百炼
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
音色配置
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
概述
WebSocket
WebRTC 接入
AOQ 接入
客户端事件
服务端事件
音色配置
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
实时语音对话
音色配置
Qwen-Audio-Realtime 音色配置
创建复刻音色后，在 Qwen-Audio-Realtime 会话中使用音色，并查阅对应 HTTP API。
通过声音复刻接口创建、查询、更新和删除 Qwen-Audio-Realtime 音色。创建时的
target_model
必须与使用音色的模型一致。参考
音频要求
准备样本，完整示例参见
声音复刻用户指南
。
创建音色免费，使用复刻音色进行实时对话时按目标模型计费，详见
计费说明
。音色数量限制参见
配额与限制
。
​
在实时对话中使用音色
连接与创建音色时相同的 Qwen-Audio-Realtime 模型，在首次
session.update
中将
voice
设置为返回的
voice_id
。音色状态为
OK
后可使用。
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
​
接口地址
参见
音色复刻 HTTP API：接口地址
。
​
请求头
参见
音色复刻 HTTP API：请求头
。
​
创建音色
参见
音色复刻 HTTP API：创建音色
。
参见
音色复刻 HTTP API：请求体
。
参见
音色复刻 HTTP API：返回体
。
​
查询音色列表
参见
音色复刻 HTTP API：查询音色列表
。
参见
音色复刻 HTTP API：请求体
。
参见
音色复刻 HTTP API：返回体
。
​
查询音色详情
参见
音色复刻 HTTP API：查询音色详情
。
参见
音色复刻 HTTP API：请求体
。
参见
音色复刻 HTTP API：返回体
。
​
更新音色
参见
音色复刻 HTTP API：更新音色
。
参见
音色复刻 HTTP API：请求体
。
参见
音色复刻 HTTP API：返回体
。
​
删除音色
参见
音色复刻 HTTP API：删除音色
。
参见
音色复刻 HTTP API：请求体
。
参见
音色复刻 HTTP API：返回体
。
​
音色状态说明
参见
音色复刻 HTTP API：音色状态说明
。
上一页
实时音视频翻译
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
概述
WebSocket
WebRTC 接入
AOQ 接入
客户端事件
服务端事件
音色配置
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