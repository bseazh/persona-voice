#!/usr/bin/env python3
"""Build the architecture figures (HTML) and render them to 2x PNG with headless Chrome.

Usage: python3 figs.py [1 2 3 4 5]
"""
import html
import math
import os
import subprocess
import sys
import tempfile

OUT = os.path.dirname(os.path.abspath(__file__))
CHROME = "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
HTML_DIR = tempfile.mkdtemp(prefix="pv-figs-")  # intermediate HTML stays out of the repository
INK = "#52606d"
NEW = "#d6336c"

PAL = {
    "m12": ("#2f6fed", "#eaf1fe"),
    "task": ("#1f8a5b", "#e6f5ee"),
    "call": ("#c2620a", "#fdf0e3"),
    "m1": ("#4a6fa5", "#ebf0f8"),
    "chan": ("#7a4fd0", "#f1ebfd"),
    "sup": ("#52606d", "#eef1f4"),
    "new": (NEW, "#fff0f5"),
    "store": ("#343a40", "#f1f3f5"),
    "ext": ("#7b8794", "#ffffff"),
    "io": ("#0b7285", "#e3f5f8"),
    "dim": ("#9aa5b1", "#f4f6f8"),
}

CSS = """
* { box-sizing: border-box; margin: 0; padding: 0; }
html, body { background: #fff; }
body { position: relative; overflow: hidden; color: #1f2933; -webkit-font-smoothing: antialiased;
  font-family: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", "Helvetica Neue", sans-serif; }
.title { position: absolute; left: 40px; top: 20px; font-size: 30px; font-weight: 800; letter-spacing: .5px; }
.sub { position: absolute; left: 40px; top: 66px; font-size: 17px; color: #52606d; }
svg.arrows { position: absolute; left: 0; top: 0; }
.lb { font-size: 13.5px; font-weight: 600; text-anchor: middle; paint-order: stroke; stroke: #fff;
  stroke-width: 5px; stroke-linejoin: round; font-family: "PingFang SC", "Hiragino Sans GB", sans-serif; }
.group { position: absolute; border: 2px solid #cbd2d9; border-radius: 14px; background: #fafbfc; }
.group .gh { position: absolute; left: 18px; top: 10px; font-size: 17px; font-weight: 700; color: var(--gc); white-space: nowrap; }
.group .gs { position: absolute; left: 18px; top: 38px; font-size: 13.5px; color: #7b8794; white-space: nowrap; }
.group.gnew { border: 2.5px dashed #d6336c; background: #fff8fa; }
.box { position: absolute; border: 2px solid var(--c); border-radius: 10px; background: var(--bg); padding: 9px 12px; }
.box.new { border-style: dashed; border-width: 2.5px; }
.box .h { display: flex; align-items: center; gap: 8px; font-size: 17px; font-weight: 700; color: var(--c); line-height: 1.3; }
.box.small .h { font-size: 15px; }
.box .id { flex: none; background: var(--c); color: #fff; border-radius: 6px; padding: 0 7px; height: 22px; line-height: 22px; font-size: 13px; font-weight: 700; }
.box.small .id { height: 20px; line-height: 20px; font-size: 12px; padding: 0 6px; }
.box .t { margin-top: 5px; font-size: 15px; line-height: 1.5; color: #3e4c59; white-space: pre-line; }
.box.small .t { font-size: 13.5px; }
.box .f { margin-top: 6px; font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 13px; line-height: 1.45; color: #7b8794; word-break: break-all; }
.box.small .f { font-size: 12px; }
.chip { position: absolute; height: 26px; line-height: 23px; padding: 0 9px; border-radius: 7px; background: var(--bg);
  color: var(--c); border: 1.5px solid var(--c); font-weight: 700; font-size: 13px; white-space: nowrap; }
.trow { position: absolute; left: 0; width: 100%; background: #f7f9fb; border-top: 1px solid #e4e7eb; border-bottom: 1px solid #e4e7eb; }
.tm { position: absolute; font-family: "SF Mono", Menlo, Consolas, monospace; font-size: 14px; color: #1f2933; line-height: 1.5; }
.tb { font-weight: 700; font-size: 15.5px; }
.tn { position: absolute; font-size: 13.5px; color: #616e7c; line-height: 1.5; }
.th { position: absolute; font-size: 14px; font-weight: 700; color: #7b8794; }
.frame { position: absolute; border: 1.5px solid #9aa5b1; border-radius: 10px; background: rgba(255,255,255,.6); }
.frame .ft { position: absolute; left: 12px; top: -11px; background: #fff; padding: 0 8px; font-size: 14px; font-weight: 700; color: #52606d; }
.chev { position: absolute; height: 54px; line-height: 54px; padding-left: 30px; padding-right: 10px; background: var(--bg); color: var(--c);
  font-size: 15px; font-weight: 700; white-space: nowrap;
  clip-path: polygon(0 0, calc(100% - 20px) 0, 100% 50%, calc(100% - 20px) 100%, 0 100%, 20px 50%); }
.legend { position: absolute; left: 40px; display: flex; flex-wrap: wrap; gap: 8px 10px; align-items: center; }
.legend span { display: inline-block; height: 28px; line-height: 25px; padding: 0 10px; border-radius: 8px; background: var(--bg);
  color: var(--c); border: 1.5px solid var(--c); font-weight: 700; font-size: 13.5px; }
"""


def tw(s, size, mono=False):
    w = 0.0
    for ch in s:
        if ord(ch) > 0x2E7F:
            w += size
        elif ch == " ":
            w += size * 0.28
        elif mono:
            w += size * 0.6
        else:
            w += size * 0.56
    return w


def nlines(s, size, inner, mono=False):
    return sum(max(1, math.ceil(tw(seg, size, mono) / max(inner, 40))) for seg in s.split("\n"))


def esc(s):
    return html.escape(str(s), quote=False)


class Fig:
    def __init__(self, title, sub):
        self.title, self.sub = title, sub
        self.groups, self.svg, self.els = [], [], []
        self.maxx = self.maxy = 0.0

    def _mark(self, x, y, w, h):
        self.maxx = max(self.maxx, x + w)
        self.maxy = max(self.maxy, y + h)

    def box(self, x, y, w, mid, title, desc="", files="", color="ext", dashed=False, small=False, nochip=False):
        inner = w - 26
        ts, ds, fs = (15, 13.5, 12) if small else (17, 15, 13)
        chip = 0 if (nochip or not mid) else tw(mid, 12 if small else 13) + (20 if small else 22)
        h = 24 + nlines(title, ts, max(inner - chip, 40)) * (ts + 9)
        if desc:
            h += 5 + nlines(desc, ds, inner) * ds * 1.5 + (5 if files else 0)
        if files:
            h += 6 + nlines(files, fs, inner, mono=True) * fs * 1.45
        h = math.ceil(h) + 2
        c, bg = PAL[color]
        chip_html = "" if chip == 0 else f'<span class="id">{esc(mid)}</span>'
        desc_html = f'<div class="t">{esc(desc)}</div>' if desc else ""
        files_html = f'<div class="f">{esc(files)}</div>' if files else ""
        cls = "box small" if small else "box"
        if dashed:
            cls += " new"
        self.els.append(
            f'<div class="{cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;--c:{c};--bg:{bg}">'
            f'<div class="h">{chip_html}<span>{esc(title)}</span></div>{desc_html}{files_html}</div>')
        self._mark(x, y, w, h)
        return h

    def group(self, x, y, w, h, title, color="sup", dashed=False, sub=None):
        c = PAL[color][0]
        cls = "group gnew" if dashed else "group"
        sub_html = f'<div class="gs">{esc(sub)}</div>' if sub else ""
        self.groups.append(
            f'<div class="{cls}" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px;--gc:{c}">'
            f'<div class="gh">{esc(title)}</div>{sub_html}</div>')
        self._mark(x, y, w, h)

    def arrow(self, pts, label=None, at=None, dashed=False, color=INK, width=2.2, head=True, anchor="middle", size=13.5):
        d = "M " + " L ".join(f"{x:.0f},{y:.0f}" for x, y in pts)
        return self._path(d, label, at, dashed, color, width, head, anchor, size)

    def qarrow(self, p0, c, p1, label=None, at=None, dashed=False, color=INK, width=2.2, anchor="middle", size=13.5):
        d = f"M {p0[0]:.0f},{p0[1]:.0f} Q {c[0]:.0f},{c[1]:.0f} {p1[0]:.0f},{p1[1]:.0f}"
        return self._path(d, label, at, dashed, color, width, True, anchor, size)

    def _path(self, d, label, at, dashed, color, width, head, anchor, size):
        cid = "new" if color == NEW else "ink"
        dash = ' stroke-dasharray="8 6"' if dashed else ""
        mk = f' marker-end="url(#ah-{cid})"' if head else ""
        self.svg.append(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="{width}"{dash}{mk}/>')
        if label:
            if at is None:
                raise ValueError("labelled arrows need an explicit label position")
            self.svg.append(
                f'<text x="{at[0]:.0f}" y="{at[1]:.0f}" class="lb" fill="{color}" text-anchor="{anchor}" '
                f'style="font-size:{size}px">{esc(label)}</text>')

    def line(self, x1, y1, x2, y2, color="#9aa5b1", dashed=True, width=1.6):
        dash = ' stroke-dasharray="6 6"' if dashed else ""
        self.svg.append(f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="{color}" stroke-width="{width}"{dash}/>')

    def frame(self, x, y, w, h, title):
        """A labelled outline drawn under the arrows (unlike boxes, which sit above them)."""
        self.groups.append(
            f'<div class="frame" style="left:{x}px;top:{y}px;width:{w}px;height:{h}px">'
            f'<div class="ft">{esc(title)}</div></div>')
        self._mark(x, y, w, h)

    def raw(self, s):
        self.els.append(s)

    def render(self, name, W):
        H = int(self.maxy + 30)
        markers = "".join(
            f'<marker id="ah-{k}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="8" markerHeight="8" '
            f'orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" fill="{c}"/></marker>'
            for k, c in (("ink", INK), ("new", NEW)))
        doc = (
            '<!doctype html><html><head><meta charset="utf-8"><style>' + CSS + '</style></head>'
            f'<body style="width:{W}px;height:{H}px">'
            f'<div class="title">{esc(self.title)}</div><div class="sub">{esc(self.sub)}</div>'
            + "".join(self.groups)
            + f'<svg class="arrows" viewBox="0 0 {W} {H}" width="{W}" height="{H}"><defs>{markers}</defs>'
            + "".join(self.svg) + "</svg>" + "".join(self.els) + "</body></html>")
        hp = os.path.join(HTML_DIR, f"{name}.html")
        pp = os.path.join(OUT, f"{name}.png")
        with open(hp, "w", encoding="utf-8") as fh:
            fh.write(doc)
        subprocess.run(
            [CHROME, "--headless", "--disable-gpu", "--force-device-scale-factor=2", "--hide-scrollbars",
             f"--window-size={W},{H}", f"--screenshot={pp}", "--virtual-time-budget=4000", f"file://{hp}"],
            check=True, capture_output=True, timeout=180)
        print(f"{name}: {W}x{H} -> {pp}")


# ---------------------------------------------------------------- figure 1
def fig1():
    f = Fig("图 1 · 整体框架",
            "5 个进程、14 个现有模块、3 个待设计模块。实线框是现在就有的，红色虚线框是这次要新设计的。")
    W = 1500
    y0 = 108
    h_you = f.box(65, y0, 360, "", "你（操作员）", "贴需求、管名单、每家拨出前确认一次、看结果", color="ext")
    f.box(1080, y0, 380, "", "供应商（接电话的人）", "只感知到一通普通的电话", color="ext")

    g1y = y0 + h_you + 30
    py = g1y + 80
    hs = [
        f.box(65, py, 325, "M12", "任务工作台 /consult-v2",
              "贴需求、载入场景、管名单、逐家演练或拨号、看比价表、写飞书。一单询价的编排逻辑就在这个页面文件里（即 M9）。",
              "web/app/consult-v2/page.tsx（3,110 行）", color="m12"),
        f.box(415, py, 325, "M12", "真机测试页 /consult-v2/phone",
              "拨号、挂断、看逐字稿和账本进度、调话术。一次只拨一家。",
              "web/app/consult-v2/phone/page.tsx（1,302 行）· real-phone-panel.tsx（663 行）", color="m12"),
        f.box(765, py, 325, "M12", "语音对练页 /consult-v2/voice",
              "浏览器录音，识别成文字，走演练循环，再用语音回答。和真机是两套实现，不共用代码。",
              "web/app/consult-v2/voice/page.tsx（1,439 行）", color="m12"),
    ]
    hb = f.box(1115, py, 325, "M12", "Python 桥：TS 与 Python 之间的唯一通道",
               "17 个命令。每次请求拉起一个 Python 进程，JSON 进、JSON 出；会话状态由浏览器每轮回传。只有语音合成是常驻进程。",
               "driver-client.ts · python_bridge/driver.py（825 行）", color="m12")
    ay = py + max(hs + [hb]) + 14
    ha = f.box(65, ay, 1375, "", "Web 接口（进程 ②，Next.js 服务）",
               "/api/inquiry-v2/*（22 个路由）· Agent 回调 /api/consult-agent、/api/consult-phone · 页面每 2 秒轮询一次通话状态",
               color="m12", small=True)
    g1b = ay + ha + 16
    f.group(40, g1y, 1420, g1b - g1y, "M12 入口与工作台", "m12", sub="进程 ① 浏览器里的页面 · ② Web 服务 · ③ 按请求拉起的 Python 桥")
    f.arrow([(245, y0 + h_you), (245, g1y)], "点击、输入", at=(322, y0 + h_you + 24))

    g2y = g1b + 44
    ty = g2y + 80
    tb = [
        (65, "M7", "需求接入",
         "一段话变成询价任务（字段、标的、约束）和澄清卡。命中已知场景走离线规则，否则让模型动态编译字段。",
         "main_agent/intake.py（1,416 行）"),
        (310, "M8", "供应商名单",
         "搜候选、提取电话、核验、去重、分类；手工名单；把每家编译成一份通话任务。结果不落盘。",
         "tools/discovery.py（1,010 行）· compiler.py"),
        (555, "M9", "任务循环",
         "逐家推进、收结果、给反馈建议、任务升版本。没有 Python 调度器，编排逻辑在任务工作台页面里。",
         "consult-v2/page.tsx · runtime/checkpointer.py"),
        (800, "M10", "核验与交付",
         "账本变成带原话证据的通话结果，再做比价排名，写进飞书多维表格与云文档，导出报告。",
         "verifier/ · compare/ · main_agent/auto_report.py"),
    ]
    ths = [f.box(x, ty, 230, m, t, d, fi, color="task", small=True) for x, m, t, d, fi in tb]
    h_m1 = f.box(1085, ty, 350, "M1", "通话任务：纯数据契约",
                 "一单询价（InquiryTaskSpec）、一通电话（CallTaskSpec，每家一份）、记账事件、通话结果。\n"
                 "由 M7、M8 产出；拨号时存进会话表；Agent 接通后取回；账本、主脑、生命周期都读它。",
                 "services/inquiry/schemas/ · profiles/", color="m1", small=True)
    g2b = ty + max(ths + [h_m1]) + 18
    f.group(40, g2y, 1000, g2b - g2y, "任务级：一单询价", "task", sub="按 M7 → M8 → M9 → M10 的顺序；进程 ③，由桥按请求拉起")
    f.group(1060, g2y, 400, g2b - g2y, "M1 数据契约", "m1", sub="不依赖任何模块")
    f.arrow([(1040, ty + 60), (1060, ty + 60)])
    f.arrow([(155, ay + ha), (155, g2y)], "桥命令，JSON 进出", at=(166, g1b + 24), anchor="start")

    g3y = g2b + 70
    cy = g3y + 80
    cb = [
        (65, "Web 拨号路由", "查号码白名单；建会话；转给拨号控制台", "api/inquiry-v2/phone/dial"),
        (302, "拨号控制台", "白名单与限流；向 Asterisk 发起拨号；每 2 秒读线路状态", "services/phone-console/（约 455 行）"),
        (539, "Asterisk", "拨号计划逐号码放行；录音；620 秒硬超时", "ops/asterisk-*.conf"),
        (776, "安卓网关手机", "插 SIM 卡；App 里再拦一层前缀名单；在仓库之外", "adb 广播下发"),
        (1013, "运营商电话网", "普通蜂窝通话", ""),
        (1250, "接通后进 LiveKit", "经回环线路进房间 sim-ai-*，Agent 开始工作", "ops/livekit-sip.yaml"),
    ]
    chs = [f.box(x, cy, 215, "", t, d, fi, color="chan", small=True) for x, t, d, fi in cb]
    g3b = cy + max(chs) + 18
    f.group(40, g3y, 1420, g3b - g3y, "M11 拨号线路", "chan", sub="这个号码能不能打、接通后转进 LiveKit；进程 ⑤ 拨号控制台")
    for i in range(5):
        f.arrow([(cb[i][0] + 215, cy + 36), (cb[i + 1][0], cy + 36)])
    f.arrow([(670, ty + ths[2]), (670, g2b + 34), (172, g2b + 34), (172, g3y)],
            "拨号：号码 + 通话任务（每家拨出前你确认一次）", at=(430, g2b + 22))

    g4y = g3b + 54
    ky = g4y + 110
    kb = [
        (65, "M5", "语音输入输出",
         "听：流式识别与判停。说：流式合成与播放。开场和垫音提前缓存，做到 0 毫秒出声。",
         "qwen_streaming_stt.py · minimax_tts.py · opening_audio.py · filler_audio.py"),
        (349, "M4", "回合控制",
         "这一轮谁开口、说多少：开场、连喊「喂」、只说语气词、被打断之后怎么办。共 20 条规则。",
         "turn_policy.py · wait_for_hello.py · turn_profile.py"),
        (633, "M2", "记账脑",
         "听懂并记账，不说话：即时护栏、提取事实、归约成账本、判定进度。每句话同步记账，后台再做模型提取。",
         "session_core.py · event_extractor.py · guardrails.py · goal_manager/"),
        (917, "M3", "聊天主脑",
         "像真人采购一样说话。只拿事实，不决定先问什么。想结束时调用挂断工具。",
         "prompt_builder.py · de_robotize.py · tts_normalize.py"),
        (1201, "M6", "通话生命周期",
         "接通到挂断的全过程：开场、心跳、收尾、挂断、通话结果落盘、事件回传。",
         "consultation_voice.py（VoiceController）· livekit_adapter.py"),
    ]
    khs = [f.box(x, ky, 262, m, t, d, fi, color="call") for x, m, t, d, fi in kb]
    kh = max(khs)
    g4b = ky + kh + 70
    f.group(40, g4y, 1420, g4b - g4y, "通话内：一通电话里发生的事", "call", sub="进程 ④ LiveKit Agent，每个房间一个；这条回合循环现在有三份实现（见图 4）")
    midy = ky + kh / 2
    f.arrow([(327, midy), (349, midy)])
    f.arrow([(895, midy), (917, midy)])
    f.arrow([(1179, midy), (1201, midy)])
    f.qarrow((764, ky), (906, ky - 34), (1048, ky), "放行，或回固定短句", at=(906, ky - 18))
    f.qarrow((480, ky), (338, ky - 34), (196, ky), "每句话的转写：同步记账，后台提取", at=(338, ky - 18))
    f.qarrow((1048, ky + kh), (622, ky + kh + 66), (196, ky + kh), "回复文本，送去合成播放", at=(622, ky + kh + 46))
    f.arrow([(1357, cy + chs[5]), (1357, g4y)], "音频进房间，Agent 取回通话任务", at=(1357, g3b + 30))

    g5y = g4b + 46
    sy = g5y + 48
    sb = [
        (65, "SQLite", "任务、演练会话、任务版本。真机结果要靠页面取回后再转存进来。", "data/inquiry-v2.db"),
        (313, "PostgreSQL", "电话会话、事件（40 多种）、逐字稿、拨号状态。", "consult_sessions · consult_events · consult_messages"),
        (561, "服务器上的文件", "录音（现在只对测试号录）、30 分钟的临时逐字稿、手工整理的回放包。", "/var/spool/asterisk/monitor · /run/persona-phone-transcripts"),
        (809, "飞书", "回传结果、多维表格、云文档。", "lark-cli"),
    ]
    shs = [f.box(x, sy, 228, "", t, d, fi, color="store", small=True) for x, t, d, fi in sb]
    sup = [
        (1095, "M13", "评测与回归", "单测、30 题、对抗评测场。测的都是演练循环。", "tests/ · scripts/eval_*.py"),
        (1285, "M14", "运行与配置", "发布、重启、线路配置；88 个环境变量。", "ops/ · .github/"),
    ]
    suph = [f.box(x, sy, 170, m, t, d, fi, color="sup", small=True) for x, m, t, d, fi in sup]
    g5b = sy + max(shs + suph) + 18
    f.group(40, g5y, 1000, g5b - g5y, "存储：各存各的，钥匙不统一", "store")
    f.group(1070, g5y, 390, g5b - g5y, "支撑", "sup")
    f.arrow([(1332, ky + kh), (1332, g4b + 27), (427, g4b + 27), (427, g5y)],
            "事件、逐字稿、通话结果：先写本地待发件，再回传落库", at=(880, g4b + 15))

    g6y = g5b + 62
    ny = g6y + 80
    nb = [
        (65, "M15", "会话管控（记忆系统）",
         "通话内记忆、任务级记忆、跨通话记忆，再加上对进行中电话的管控。现在有零件，散在各处。"),
        (540, "M16", "日志系统（通话档案）",
         "一通电话一份完整档案：逐字稿、逐轮决策、录音、生效配置、结果，用同一把钥匙串起来。"),
        (1015, "M17", "自评系统（端到端测试与评分）",
         "真机电话挂断后自动打分与按轮诊断；上线前门禁；Agent 读着诊断去迭代。"),
    ]
    nhs = [f.box(x, ny, 450, m, t, d, color="new", dashed=True) for x, m, t, d in nb]
    g6b = ny + max(nhs) + 18
    f.group(40, g6y, 1420, g6b - g6y, "这次要新设计的三个模块", "new", dashed=True,
            sub="现在有零件，没成体系；各自管什么、和谁怎么接，见图 5")
    f.arrow([(545, g5b), (545, g6y - 22), (765, g6y - 22), (765, g6y)], "M16：归成一份档案", at=(655, g6y - 31),
            dashed=True, color=NEW)
    f.arrow([(1180, g5b), (1180, g6y - 22), (1240, g6y - 22), (1240, g6y)], "M17：门禁接进发布", at=(1210, g6y - 31),
            dashed=True, color=NEW)
    f.render("fig1", W)


# ---------------------------------------------------------------- figure 2
def fig2():
    f = Fig("图 2 · 每个模块落在文件树的哪一块",
            "按仓库里真实的目录排。彩色标签是模块编号，灰色标签是不再主用的部分。规模是代码与配置的行数，不含文档。")
    W = 1500
    rows = [
        (0, "services/agent/", "5,162 行 · 22 个文件", "④ LiveKit Agent", [("M5", "call"), ("M4", "call"), ("M6", "call"), ("旧", "dim")],
         "真机这一通电话的全部逻辑都在这个进程里"),
        (1, "agent.py", "508", "", [("M5", "call"), ("M4", "call")],
         "入口：按语音路线装配听、说、模型；开场装配；有三处把真机房间 sim-ai-* 当成「非真机」"),
        (1, "consultation_voice.py", "832", "", [("M6", "call"), ("M3", "call"), ("M4", "call")],
         "真机回合循环 llm_node、通话生命周期 VoiceController、事件回传 VoiceJournal"),
        (1, "minimax_tts.py · qwen_streaming_stt.py · qwen_tts.py · qwen_stt.py · phone_transcript.py",
         "701 · 160 · 205 · 85 · 49", "", [("M5", "call")], "说与听；临时逐字稿"),
        (1, "opening_audio.py · filler_audio.py · turn_profile.py · wait_for_hello.py · preflight.py",
         "241 · 235 · 38 · 33 · 79", "", [("M4", "call"), ("M5", "call")], "开场预缓存、垫音、话轮参数、开场等待门"),
        (1, "doubao_realtime.py · baidu_realtime.py · minimax_realtime.py · mimo_tts.py · mimo_stt.py",
         "461 · 130 · 215 · 111 · 80", "", [("旧", "dim")], "已下线的 5 条语音路线，共 997 行，仍被 agent.py 导入"),
        (1, "qwen_realtime.py · realtime_voice.py · procurement_orchestrator.py 等 5 个",
         "308 · 211 · 192 …", "", [("备", "dim"), ("旧", "dim")], "备选路线 qwen-realtime；旧工作台的编排器；知识库工具"),
        (0, "services/inquiry/", "约 11,800 行", "③ 桥按请求拉起；④ 也会导入", [],
         "询价的大脑：契约、记账、说话、回合、需求、名单、核验"),
        (1, "schemas/ · profiles/", "497 · 542", "", [("M1", "m1")], "这通电话问什么、不能说什么：数据契约与 3 份场景"),
        (1, "phone_agent/", "2,415", "", [("M2", "call"), ("M3", "call"), ("M4", "call")],
         "event_extractor 1,244 · prompt_builder 306 · turn_policy 224 · session_core 148 · de_robotize 127 · asr_hotwords 104 · guardrails 102"),
        (1, "goal_manager/", "1,222", "", [("M2", "call")], "ledger 453 · reducer 274 · snapshot 226 · selector 220 · completion 37"),
        (1, "channels/", "1,230", "", [("M2", "call"), ("M3", "call"), ("演练", "dim")],
         "live_session 433 · text_sim 326 · web_voice_bridge 229 · livekit_adapter 216：演练与评测的回合循环，真机与账本之间的适配"),
        (1, "main_agent/", "2,682", "", [("M7", "task"), ("M8", "task"), ("M9", "task"), ("M10", "task")],
         "intake 1,416 · feedback_advisor 709 · auto_report 447 · compiler 49"),
        (1, "tools/discovery.py", "1,047", "", [("M8", "task")], "供应商发现"),
        (1, "verifier/ · compare/", "423 · 1,227", "", [("M10", "task")], "grounded_verifier 420 · feishu_writer 938 · rental_compare 233"),
        (1, "runtime/checkpointer.py", "535", "", [("M9", "task")], "任务、演练会话、任务版本，存进 SQLite"),
        (0, "services/phone-console/", "约 455 行 · 4 个文件", "⑤ 拨号控制台", [("M11", "chan")], "白名单、限流、拨号、线路状态"),
        (0, "web/", "约 1.7 万行", "① 浏览器 · ② Web 服务 · ③ 桥", [],
         "界面、接口、桥，以及留在 TypeScript 里的那部分业务"),
        (1, "app/consult-v2/", "6,514", "① 浏览器", [("M12", "m12"), ("M9", "task")],
         "page.tsx 3,110 · phone/page.tsx 1,302 · voice/page.tsx 1,439 · real-phone-panel.tsx 663：三个在用的页面"),
        (1, "app/api/inquiry-v2/", "1,221 · 22 个路由", "② Web 服务", [("M12", "m12"), ("M11", "chan")], "任务、名单、演练、拨号、状态等接口"),
        (1, "app/api/consult、consult-agent、consult-phone/", "517 · 192 · 86", "② Web 服务", [("M12", "m12"), ("M6", "call")],
         "Agent 的回调入口；旧工作台的总入口"),
        (1, "lib/inquiry-v2/ · python_bridge/", "1,583 · 1,614", "② Web 服务 · ③ 桥", [("M12", "m12")],
         "driver.py 825 · driver-client 223 · tts_daemon 290 · types 491 · rehearsal 277 · prompt-preview 240"),
        (1, "lib/（根目录）", "2,319", "② Web 服务", [("M12", "m12"), ("旧", "dim")],
         "consultation.ts 750 · templates.ts 772 · rental-compare 375 · phone.ts 156：鉴权、建表、旧工作台的文字回合与报告"),
        (1, "app/consult/", "2,883 · 14 个文件", "① 浏览器", [("旧", "dim")], "旧六步工作台，已不在用"),
        (0, "tests/ · web/tests · web/scripts", "约 1.44 万行", "开发与发布时运行", [("M13", "sup")],
         "tests/inquiry 10,574 · 其余单测 2,142 · 网页测试与端到端 1,697"),
        (0, "scripts/", "89 个文件", "人工或发布时运行", [("M13", "sup"), ("M11", "chan"), ("M14", "sup")], "评测、自测拨号、体检、部署脚本"),
        (0, "ops/ · .github/workflows/", "316 行", "服务器", [("M11", "chan"), ("M14", "sup")], "服务单元、Asterisk 与 LiveKit 配置、发布流水线"),
    ]
    x_name, x_size, x_proc, x_chip = 60, 880, 1080, 1295
    hy = 104
    for x, t in ((x_name, "位置（相对仓库根）"), (x_size, "规模（行）"), (x_proc, "运行在"), (x_chip, "属于")):
        f.raw(f'<div class="th" style="left:{x}px;top:{hy}px">{t}</div>')
    y = hy + 30
    for level, name, size, proc, chips, note in rows:
        wn = x_size - 20 - x_name - level * 36
        nl = nlines(name, 14, wn, mono=True)
        nn = nlines(note, 13.5, wn) if note else 0
        npr = nlines(proc, 14, x_chip - x_proc - 16)
        h = math.ceil(14 + max(nl * 21 + nn * 21, npr * 21))
        if level == 0:
            f.raw(f'<div class="trow" style="top:{y}px;height:{h}px"></div>')
        cls = "tm tb" if level == 0 else "tm"
        f.raw(f'<div class="{cls}" style="left:{x_name + level * 36}px;top:{y + 8}px;width:{wn}px">{esc(name)}</div>')
        if note:
            f.raw(f'<div class="tn" style="left:{x_name + level * 36}px;top:{y + 8 + nl * 21}px;width:{wn}px">{esc(note)}</div>')
        f.raw(f'<div class="tm" style="left:{x_size}px;top:{y + 8}px;width:{x_proc - x_size - 16}px">{esc(size)}</div>')
        f.raw(f'<div class="tn" style="left:{x_proc}px;top:{y + 10}px;width:{x_chip - x_proc - 16}px;font-size:14px;color:#3e4c59">{esc(proc)}</div>')
        cx = x_chip
        for mid, col in chips:
            c, bg = PAL[col]
            wch = tw(mid, 13) + 20
            f.raw(f'<span class="chip" style="left:{cx}px;top:{y + 10}px;width:{wch}px;--c:{c};--bg:{bg}">{esc(mid)}</span>')
            cx += wch + 8
        y += h
    y += 26
    legend = [("M1", "m1", "通话任务"), ("M2", "call", "记账脑"), ("M3", "call", "聊天主脑"), ("M4", "call", "回合控制"),
              ("M5", "call", "语音输入输出"), ("M6", "call", "通话生命周期"), ("M7", "task", "需求接入"), ("M8", "task", "供应商名单"),
              ("M9", "task", "任务循环"), ("M10", "task", "核验与交付"), ("M11", "chan", "拨号线路"), ("M12", "m12", "工作台与桥"),
              ("M13", "sup", "评测与回归"), ("M14", "sup", "运行与配置")]
    f.raw('<div class="legend" style="top:%dpx;width:1420px">' % y)
    for mid, col, nm in legend:
        c, bg = PAL[col]
        f.raw(f'<span style="--c:{c};--bg:{bg}">{mid} {nm}</span>')
    f.raw("</div>")
    f._mark(1460, y + 3 * 36, 0, 0)
    f.render("fig2", W)


# ---------------------------------------------------------------- figure 3
def fig3():
    f = Fig("图 3 · 一单询价怎么在模块之间流转",
            "从贴一段需求到写进飞书。箭头上写的是传过去的东西，编号是先后顺序。")
    W = 1620
    xs = [30, 255, 480, 705, 930, 1155, 1380]
    pw = 200
    names = [("你", "", "ext"), ("任务工作台页面", "M12", "m12"), ("Web 接口", "M12", "m12"),
             ("桥 + 任务级模块", "M7–M10", "task"), ("拨号线路", "M11", "chan"),
             ("通话内（Agent）", "M1–M6", "call"), ("存储与飞书", "", "store")]
    top = 108
    for x, (n, mid, col) in zip(xs, names):
        f.box(x, top, pw, mid, n, color=col)
    cx = [x + pw / 2 for x in xs]

    def msg(y, a, b, label, dashed=False):
        f.arrow([(cx[a], y), (cx[b], y)], label, at=((cx[a] + cx[b]) / 2, y - 9), dashed=dashed)

    def note(y, i, text, color="sup", w=330):
        return f.box(cx[i] - w / 2, y, w, "", text, color=color, small=True)

    y = top + 100
    msg(y, 0, 1, "① 贴一段需求"); y += 52
    msg(y, 1, 3, "② 需求文本，交给 M7 解析"); y += 52
    msg(y, 3, 1, "③ 询价任务 + 澄清卡（可不答）"); y += 52
    msg(y, 1, 3, "④ 载入场景；发现或手填名单（M8）"); y += 52
    msg(y, 0, 1, "⑤ 确认拨打这一家"); y_back = y; y += 52
    msg(y, 1, 4, "⑥ 号码 + 通话任务：放行检查、建会话"); y += 50
    y += note(y, 4, "⑦ 拨号控制台 → Asterisk → 网关手机 → 运营商；逐号码放行、录音、620 秒上限", color="chan", w=300) + 40
    msg(y, 4, 5, "⑧ 供应商接听，音频进房间；Agent 取回通话任务"); y_loop = y + 26
    y = y_loop + 40
    msg(y, 5, 6, "事件、逐字稿"); y += 46
    msg(y, 1, 2, "每 2 秒轮询一次状态", dashed=True)
    fh = y + 30 - y_loop
    f.frame(xs[1] - 12, y_loop, xs[6] + pw + 24 - xs[1], fh, "⑨ 一通电话（见图 4），每一轮都这样来回")
    y += 78
    msg(y, 5, 6, "⑩ 挂断：核验账本，生成通话结果（M10），落库"); y += 52
    msg(y, 6, 1, "⑪ 页面取回结果，存进任务记录（SQLite）", dashed=True); y += 52
    y += note(y, 1, "⑫ 比价表（M10）+ 反馈建议；你勾选后，任务升版本", color="m12", w=300) + 26
    msg(y, 1, 6, "⑬ 写入飞书 / 导出报告与逐字稿"); y_end = y
    f.arrow([(cx[1], y_end), (cx[1] - 70, y_end), (cx[1] - 70, y_back), (cx[1] - 2, y_back)],
            "下一家：回到 ⑤", at=(cx[1] - 80, (y_end + y_back) / 2), anchor="end", dashed=True)
    for c in cx:
        f.line(c, top + 52, c, y_end + 26)
    f._mark(0, 0, W - 20, y_end + 30)
    f.render("fig3", W)


# ---------------------------------------------------------------- figure 4
def fig4():
    f = Fig("图 4 · 一通电话内，每一轮怎么流转",
            "上面是整通电话的阶段；中间是放大的一轮；下面是这条循环的三份实现，以及新设计从哪里接进来。")
    W = 1560
    ly = 108
    stages = [("① 接通", "Agent 进房间，取回通话任务"), ("② 开场", "预缓存的音频，不可打断"),
              ("③ 回合循环 × N", "见中间的放大图"), ("④ 收尾", "模型自己决定，或账本提醒"),
              ("⑤ 告别", "只说一次"), ("⑥ 挂断并落盘", "通话结果、事件回传")]
    sh = [f.box(30 + i * 250, ly, 222, "", t, d, color="sup", small=True) for i, (t, d) in enumerate(stages)]
    for i in range(5):
        f.arrow([(252 + i * 250, ly + 30), (280 + i * 250, ly + 30)])

    ay = ly + max(sh) + 40
    a0 = f.box(30, ay, 130, "", "对方说话", "语音进房间", color="ext", small=True)
    a1 = f.box(190, ay, 250, "M5", "听",
               "流式识别；判断这句话说完了没有（语义判停，等 0.3 到 1.5 秒）。", color="call", small=True)
    a2 = f.box(470, ay, 250, "M4", "回合策略",
               "开场了吗？在连喊「喂」吗？只是语气词吗？刚被打断吗？→ 放行、回固定短句，或跳过。", color="call", small=True)
    a3 = f.box(750, ay, 250, "M3", "聊天主脑",
               "按人设、最近历史、事实快照，流式生成这一轮的话。首字超过 1 秒先垫一个字。", color="call", small=True)
    a4 = f.box(1030, ay, 250, "M5", "说",
               "流式合成并播放。去掉句首多余的叹词。", color="call", small=True)
    a5 = f.box(1310, ay, 220, "", "播放中",
               "对方插话满 0.65 秒算打断：立刻停播。", color="ext", small=True)
    ah = max(a1, a2, a3, a4, a5)
    my = ay + ah / 2
    f.arrow([(160, my), (190, my)], "语音帧", at=(175, ay - 8))
    f.arrow([(440, my), (470, my)], "这句话说完了", at=(455, ay - 8))
    f.arrow([(720, my), (750, my)], "放行 + 指令", at=(735, ay - 8))
    f.arrow([(1000, my), (1030, my)], "回复文本", at=(1015, ay - 8))
    f.arrow([(1280, my), (1310, my)])

    by = ay + ah + 62
    b1 = f.box(190, by, 250, "M2", "即时护栏 + 记账",
               "0 毫秒：识别纠偏、红线判断、写逐字稿。", color="call", small=True)
    b2 = f.box(470, by, 250, "", "后台模型提取",
               "先等 1.8 秒，对方继续说就重新计时；再跑一遍规则提取补齐。", color="sup", small=True)
    b3 = f.box(750, by, 250, "", "归约成账本，出事实快照",
               "哪个字段有了、证据是哪句原话、还缺什么。快照每轮原位替换，喂给主脑。", color="sup", small=True)
    bh = max(b1, b2, b3)
    f.arrow([(315, ay + ah), (315, by)], "同一句话", at=(380, ay + ah + 28))
    f.arrow([(440, by + bh / 2), (470, by + bh / 2)])
    f.arrow([(720, by + bh / 2), (750, by + bh / 2)])
    f.arrow([(875, by), (875, ay + ah)], "事实快照", at=(888, (by + ay + ah) / 2), anchor="start")

    ry = by + bh + 44
    f.arrow([(1420, ay + ah), (1420, ry), (95, ry), (95, ay + ah)],
            "对方说完或被打断：停播，回到「听」", at=(760, ry - 10))

    g6y = ry + 40
    exits = ["模型调用结束工具", "账本判定该收尾", "时长上限：剩 40 秒开始收尾", "操作员点挂断",
             "听到告别语，2 秒内挂断", "连喊三次「喂」，转微信并挂断", "线路错误"]
    ey = g6y + 80
    ehs = [f.box(50 + i * 209, ey, 190, "", t, color="call", small=True) for i, t in enumerate(exits)]
    g6b = ey + max(ehs) + 18
    f.group(30, g6y, 1490, g6b - g6y, "M6 通话生命周期：每一轮之后都问一遍「该结束了吗」", "call",
            sub="每 2 秒一次心跳；走到 ④ 收尾、⑤ 告别、⑥ 挂断。现在有 8 条结束路径，靠 5 个标志位协调")
    f.arrow([(760, ry), (760, g6y)])

    ty = g6b + 46
    left = [(50, "真机", "consultation_voice.py 的 llm_node", "没有任何测试执行它"),
            (310, "评测场", "live_session.py 的 step_live_session", "4 个评测脚本驱动它"),
            (570, "文字演练", "text_sim.py 的 TextSimRunner", "A/B 评测驱动它")]
    lh = [f.box(x, ty, 240, "", t, d + "\n" + n, color="sup", small=True) for x, t, d, n in left]
    right = [(870, "M15", "一份上下文拼装，三处共用"), (1090, "M16", "每一轮记一条，带同一个 turn_id"),
             (1310, "M17", "每一轮打一次分")]
    rh = [f.box(x, ty, 200, m, d, color="new", dashed=True, small=True) for x, m, d in right]
    tb = ty + max(lh + rh) + 18
    f.group(30, ty - 48, 790, tb - ty + 48, "这条循环现在写了三份，共享的只是底层零件", "sup")
    f.group(850, ty - 48, 670, tb - ty + 48, "新设计从哪里接进来", "new", dashed=True)
    f._mark(0, 0, W - 20, tb + 10)
    f.render("fig4", W)


# ---------------------------------------------------------------- figure 5
def fig5():
    f = Fig("图 5 · 三个要新设计的系统：各管什么、和谁怎么接",
            "每一列从上到下：现在有什么（事实）→ 要做成什么（方案）→ 给别的模块什么（接口）。标〔待确认〕的还没经你确认。")
    W = 1560
    cols = [30, 540, 1050]
    cw = 480
    data = [
        ("M15", "会话管控（记忆系统）", "管住 AI 在一通电话里、一单询价里、跨电话「记得什么」",
         "· 同一份会话状态存了 4 处，互不同步：进程内存、浏览器回传的 JSON、SQLite、PostgreSQL\n"
         "· 真机主脑看最近 20 条，演练看最近 10 轮\n"
         "· 防复读在演练里失效：词频每轮清零\n"
         "· 跨通话只有「任务升版本」一条线，没有按供应商的记忆\n"
         "· 进行中的电话只能挂断",
         "· 通话内记忆：一份「上下文拼装」，真机和演练共用同一个函数、同一组参数；账本与回合状态可导出、可恢复\n"
         "· 任务级记忆：任务状态和「下一家队列」放到服务端，页面只显示和确认\n"
         "· 跨通话记忆：供应商档案（历次结论、报价、回访约定），拨号前带进通话任务〔待确认〕\n"
         "· 管控面：暂停、注入提示、人工代答、断线续聊〔待确认〕",
         "· 给 M3：context(call_id) → 这一轮的完整上下文\n"
         "· 给 M2、M6：checkpoint / restore → 断了能续\n"
         "· 给 M12：task_queue.next(task_id) → 下一家是谁\n"
         "· 给 M8：supplier_memory.get(号码)"),
        ("M16", "日志系统（通话档案）", "管住每一通电话留下的全部痕迹",
         "· 同一通电话的记录散在 6 处，没有共同的钥匙；录音文件名对不上会话\n"
         "· 事件有 47 种，界面取用的只有 3 种\n"
         "· 通话结果入库时逐字稿被清空；超过 20KB 的事件整条被拒\n"
         "· 生效配置只记了一部分；拨号下发的通话任务没留痕\n"
         "· 录音只对白名单测试号生效；数据库和录音都不清理",
         "· 一把钥匙：call_id 贯穿事件、逐轮记录、逐字稿、录音、配置、结果\n"
         "· 一份档案：头信息 + 配置快照 + 逐轮记录（turn_id）+ 结果 + 录音位置\n"
         "· 写入沿用现有可靠管道：本地待发件 → 回传落库，按 event_id 去重\n"
         "· 挂断时自动收尾：补录音位置、补配置、封存逐字稿\n"
         "· 查询与回放：按任务、供应商、时间找通话；按轮次看决策〔检索、保留期限待确认〕",
         "· 给 M17：archive.get(call_id) → 打分的输入\n"
         "· 给 M15：历史通话 → 沉淀成记忆\n"
         "· 给 M12：通话详情页、历史列表\n"
         "· 给 M6：archive.finalize(call_id)"),
        ("M17", "自评系统（端到端测试与评分）", "管住「打得好不好」这件事自己会判",
         "· 评测测的都是演练循环，不测真机循环；真机循环没有任何测试执行\n"
         "· 真实电话挂断后没有自动打分，复盘靠手工整理\n"
         "· 5 个评测脚本各抄了一套会话循环\n"
         "· 部署流水线不跑全量回归\n"
         "· Judge 打分可以复用，但没有给真实逐字稿打分的入口",
         "· 一个驱动：真机回合循环能脱离 LiveKit 运行，评测和门禁都驱动它\n"
         "· 挂断后自动打分：规则分 + Judge 分 + 否决项，写回通话档案\n"
         "· 按轮诊断：哪一轮、为什么扣分、对应哪条规则或哪句提示词\n"
         "· 上线门禁：全量回归接进发布流程，不达标不发布\n"
         "· 迭代闭环：Agent 读诊断 → 提改动 → 跑门禁 → 对比前后〔能自动改到哪一层待确认〕",
         "· 读 M16：archive.get(call_id)\n"
         "· 给 M12：分数与诊断的展示\n"
         "· 给 M14：gate.run() → 允许或阻止发布\n"
         "· 给 M3、M4、M15：诊断与改动建议"),
    ]
    y0 = 108
    bottoms = []
    for x, (mid, name, role, now, plan, iface) in zip(cols, data):
        y = y0
        y += f.box(x + 20, y, cw - 40, mid, name, role, color="new", dashed=True) + 18
        y += f.box(x + 20, y, cw - 40, "", "现在有什么", now, color="sup", small=True) + 18
        y += f.box(x + 20, y, cw - 40, "", "要做成什么", plan, color="new", dashed=True, small=True) + 18
        y += f.box(x + 20, y, cw - 40, "", "给谁、给什么", iface, color="io", small=True) + 20
        bottoms.append(y)
    gb = max(bottoms)
    for x in cols:
        f.group(x, y0 - 16, cw, gb - y0 + 16, "", "new", dashed=True)

    ry = gb + 46
    rel = [(150, "M15", "m15"), (680, "M16", "m16"), (1210, "M17", "m17")]
    for x, mid, _k in rel:
        f.box(x, ry, 200, mid, {"M15": "会话管控", "M16": "日志", "M17": "自评"}[mid], color="new", dashed=True)
    f.arrow([(350, ry + 26), (680, ry + 26)], "历史通话沉淀成记忆", at=(515, ry + 16))
    f.arrow([(880, ry + 26), (1210, ry + 26)], "每通电话的档案，就是打分的输入", at=(1045, ry + 16))
    f.arrow([(1210, ry + 62), (350, ry + 62)], "诊断指出该改哪里：话术、回合规则、还是记忆", at=(780, ry + 80))
    f.raw(f'<div class="th" style="left:30px;top:{ry - 26}px">三者之间的关系</div>')

    oy = ry + 112
    steps = [("①", "真机循环能脱离 LiveKit 运行"), ("②", "call_id 贯穿，归成一份通话档案"),
             ("③", "统一上下文拼装，真机与演练共用"), ("④", "挂断后自动打分，按轮诊断"), ("⑤", "门禁接进发布，Agent 读诊断迭代")]
    x = 30
    for i, (n, t) in enumerate(steps):
        w = 312 if i < 4 else 322
        assert tw(n + " " + t, 15) < w - 44, t
        c, bg = PAL["new"] if i >= 1 else PAL["sup"]
        f.raw(f'<div class="chev" style="left:{x}px;top:{oy}px;width:{w}px;--c:{c};--bg:{bg}">{n} {esc(t)}</div>')
        x += w - 22
    f.raw(f'<div class="th" style="left:30px;top:{oy - 26}px">建议的先后顺序</div>')
    f._mark(0, 0, W - 20, oy + 54)
    f.render("fig5", W)


if __name__ == "__main__":
    want = [int(a) for a in sys.argv[1:]] or [1, 2, 3, 4, 5]
    for n in want:
        {1: fig1, 2: fig2, 3: fig3, 4: fig4, 5: fig5}[n]()
