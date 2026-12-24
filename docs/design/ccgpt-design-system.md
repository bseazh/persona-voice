# Persona Voice 工作台设计系统规范（参考 CCGPT 3.0 首页 + 工作台提炼）

> **来源与范围**：只读提取自 `agent.ccgpt.net` 默认浅色主题（`1280×800` 视口）的**首页（Home Dashboard）**、**智能体 3.0 三栏工作台**与**文本测试抽屉（Test Overlay）**的 CSS 变量、布局几何与组件规范。  
> **使用约定**：仅复用视觉设计 Token、信息层级与交互结构，**严禁复用第三方品牌名、Logo 或图标资产**。所有新页面（`/consult-v2/eval`、`/consult-v2/skills`、`/consult-v2/crm`）与首页刷新均通过 **CSS Modules** 引入下列 Token，绝不污染全局 `globals.css`。

---

## 1. 核心色板与语义 Token（CSS Variables）

```css
/* Scope inside CSS Module root (e.g. .consoleShell) */
--pv-primary: #4f7afd;
--pv-primary-rgb: 79, 122, 253;
--pv-primary-hover: rgba(79, 122, 253, 0.8);
--pv-primary-soft: #f3f6ff;       /* Active tab / hover pill bg */
--pv-primary-tint: #ebf0fe;       /* Secondary highlighted surface */
--pv-primary-border: #e5ebff;     /* Subtle ghost border */
--pv-table-header: #f8faff;
--pv-ai-gradient: linear-gradient(62.96deg, #3ebcfd 4.68%, #587afb 34.09%, #6e6efb 65.68%, #a566fe 96.17%);

/* Surfaces */
--pv-bg-page: #f9fafe;
--pv-bg-card: #ffffff;
--pv-bg-subtle: #f5f7fa;          /* Default secondary btn / inactive pill */
--pv-bg-muted: #f6f7f9;
--pv-bg-sidebar: #ebebeb;         /* Collapsed 80px rail */

/* Borders */
--pv-border: #e8e8e8;
--pv-border-light: #eef1f6;
--pv-border-input: #d9d9d9;

/* Text Hierarchy */
--pv-ink-primary: #303133;
--pv-ink-secondary: #606266;
--pv-ink-muted: #7f838f;
--pv-ink-hint: #8e929e;
--pv-ink-disabled: #c0c4cc;

/* Semantic Status & Triggers */
--pv-danger: #ff5050;
--pv-danger-bg: #fff1f0;
--pv-danger-border: #ffa39e;
--pv-warning: #ffb025;
--pv-warning-bg: #fffbe6;
--pv-warning-border: #ffe58f;
--pv-success: #33b028;
--pv-success-bg: #f6ffed;
--pv-success-border: #b7eb8f;

/* Trigger / Action Chip Palette */
--pv-chip-silence-fg: #ffb025;    --pv-chip-silence-bg: rgba(255, 176, 37, 0.10);
--pv-chip-duration-fg: #33a5f2;   --pv-chip-duration-bg: rgba(51, 165, 242, 0.10);
--pv-chip-turns-fg: #659bff;      --pv-chip-turns-bg: rgba(101, 155, 255, 0.10);
--pv-chip-action-fg: #4f7afd;     --pv-chip-action-bg: rgba(79, 122, 253, 0.10);

/* A-F Intent Pill Colors (used in QA & Eval views) */
--pv-grade-a: #33b028;            --pv-grade-a-bg: #f6ffed;
--pv-grade-b: #4f7afd;            --pv-grade-b-bg: #f3f6ff;
--pv-grade-c: #7f838f;            --pv-grade-c-bg: #f5f7fa;
--pv-grade-d: #ffb025;            --pv-grade-d-bg: #fffbe6;
--pv-grade-e: #ff5050;            --pv-grade-e-bg: #fff1f0;
--pv-grade-f: #6e6efb;            --pv-grade-f-bg: #f4f3ff;

/* Radii & Shadows */
--pv-radius-sm: 4px;
--pv-radius-md: 6px;
--pv-radius-lg: 12px;
--pv-radius-pill: 100px;
--pv-shadow-card: 0 3px 6px rgba(0, 0, 0, 0.06);
--pv-shadow-primary: 1px 3px 6px rgba(79, 122, 253, 0.16);
--pv-shadow-drawer: -2px 0 8px rgba(0, 0, 0, 0.15);
--pv-shadow-chip: 0 2px 7px rgba(0, 0, 0, 0.12);
```

## 2. 字体与排版规范
- **Sans**：`-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", sans-serif`
- **Mono**：`"SFMono-Regular", Consolas, "Liberation Mono", Menlo, monospace`
- **数字对齐**：全局 KPI / 耗时 / 成本 / 表格数值强制开启 `font-variant-numeric: tabular-nums;`
- **基础字号**：正文 `14px / 1.5`；页面标题 `18px–24px`（首页 Hero 标题 `32–40px` + AI 渐变高亮词）；卡片标题 `13px–14px / 600`；芯片与标签 `12px / 500`。

## 3. 首页布局几何（Home Dashboard · `1280×800`）
- **左侧折叠导航轨**：宽 `80px`，高度 `calc(100vh - 12px)`，`margin: 6px`，`border-radius: 12px`，背景 `#EBEBEB`；导航项 `64×58px`（图标 `24×24px`），激活项为纯白 `#FFFFFF` 圆角卡片；底部放工具图标与用户头像 `36×36px`。
- **主内容区**：顶栏高 `32px`（`margin-top: 24px`, `padding: 0 20px`），右侧操作按钮为 `32px` 高胶囊按钮（`gap: 8px`）。
- **居中核心区**：最大宽 `1033px`：
  - Hero 欢迎区 + 渐变关键词；
  - 独立单选胶囊切换（高 `32px`，`border-radius: 100px`，激活 `#FFFFFF + 1px solid #4F7AFD`，未激活 `#F5F7FA`）；
  - **KPI 横向卡片行**：单卡 `170×148px`、`gap: 16px`、`padding: 21px`、白底 `1px` 细边、`tabular-nums` 主色 `#4F7AFD` 大数字；
  - **需求/提示词输入卡**：圆角白底卡片（`height: 150px`, `padding: 17px 21px`），底栏高 `28px` 放模板/模式/AI 优化（渐变描边胶囊）与发送按钮。

## 4. 工作台三栏几何（Workbench · `1280×800`）
- **顶部操作栏**：高 `64px`，白底；左侧返回 + 标题（`18px`）+ 状态标签（`22px` 高、`4px` 圆角）+ AI 渐变描边按钮（`24px` 高）；右侧 `文本测试` / `语音测试` / `发布` 主按钮（`32px` 高、`gap: 8px`）。
- **二级 Tab 栏**：高 `53px`，单项高 `36px`，激活态 `#F3F6FF` 底 + `#4F7AFD` 字。
- **三栏主区域**（`gap: 14px`）：按 `459fr : 439fr : 256fr` 比例分配（主编辑区 / 基础配置区 / 引擎与参数区）。

## 5. 测试对比抽屉与对话气泡（Eval / Test Overlay）
- **顶部工具栏**：高 `65px`，`1px solid #E8E8E8` 下边线；左侧主按钮 `提示词对比` / `模型对比 (n/6)` / `下载` / `分享`（`28px` 高 `#4F7AFD`），AI 渐变按钮 `灵感` / `质检`（`28px` 高）。
- **对话气泡**：
  - AI 气泡（左对齐）：浅中性底 `#F5F7FA` / `#FFFFFF`，非对称圆角 `12px 0 12px 12px`，下方带 `复制文本` / `asr_latency_ms` 小徽章。
  - 客户气泡（右对齐）：主色浅底 `#F3F6FF`，非对称圆角 `0 12px 12px 12px`。
- **底部输入与边界快捷条**：
  - 上方一排悬浮圆角胶囊（高 `28px`, `border-radius: 14px`, 白底 + `--pv-shadow-chip`），放 **`无回应[测试]`**、**`杂音[测试]`**、**`挂断[测试]`** 与反向客户剧本快捷芯片；
  - 下方圆角输入框 + 主色发送圆钮（`40×40px`, `#4F7AFD`）。

## 6. 核心组件规范
- **按钮**：`s=24px` / `m=28px` / `l=32px` / `xl=36px`；主按钮 `#4F7AFD` 白字，次按钮 `#F5F7FA` 灰字，AI 按钮为白底渐变描边 + 渐变文字（hover 实心渐变白字）。
- **开关（Switch）**：`40×20px` 全圆角，关态 `rgba(0,0,0,0.25)`，开态 `#4F7AFD`，白圆点 `18×18px`。
- **滑块（Slider）**：轨道 `4px`（`#F5F5F5` → `#4F7AFD`），手柄 `14×14px` 白圆 + `2px` 主色边。
