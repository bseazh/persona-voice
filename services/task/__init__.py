"""services/task：询价任务（Phase 7，FR-017 搬目录）。

- ``schemas``：任务与数据契约（CallTaskSpec/GoalEvent/CallResult 等）；
- ``profiles``：场景档案（工作站租赁等）；
- ``main_agent``：需求接入与名单编译（intake/compiler/auto_report/feedback_advisor）；
- ``tools``：检索与关键词工具（discovery）；
- ``runtime``：SQLite 任务存储与队列（checkpointer）。

由 services/inquiry/ 下同名子包原样迁入，只改包路径，不改行为。
"""
