# voice-conversation-api-references

> 来源: https://docs.bailian.console.aliyun.com/zh/model-studio/voice-conversation-api-references
> 抓取: 2026-11-18

实时语音对话 - 阿里云百炼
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
概述
实时语音对话
Qwen-Audio-Realtime 用于实时语音对话。模型支持文本和流式音频输入，可返回文本和音频。
qwen-audio-3.1-realtime-plus
、
qwen-audio-3.1-realtime-flash
、
qwen-audio-3.0-realtime-plus
、
qwen-audio-3.0-realtime-flash
均支持 WebSocket、WebRTC 和 AOQ。
​
协议选型
选择协议时，可先查看
Realtime API 接入方式选择
。各型号支持的输入、输出和事件字段见对应的接入与事件参考。
WebSocket
通过事件收发音频和文本。
浏览器原生支持 WebSocket。接入模型时仍需满足鉴权要求，长期 API Key 应保存在服务端。
WebRTC
通过音频轨道收发语音，通过 DataChannel 收发文本和模型事件。
AOQ（AI over QUIC）
使用 Client SDK 传输音频，通过独立的 Data 轨收发文本和模型事件。
Client SDK 支持 Android、iOS、HarmonyOS、Windows、macOS、Electron 和 Linux。接入文档提供各平台的下载入口和 API 参考。
三种协议均可用于 Token Plan。可用模型和地域以
Token Plan 个人版
及
团队版
的说明为准。
​
事件及其他参考
客户端事件
服务端事件
​
音色
音色复刻 API
音色配置
上一页
Qwen-Audio-Realtime WebSocket 接入
Qwen-Audio-Realtime WebSocket 接入
下一页
本页目录
协议选型
事件及其他参考
音色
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