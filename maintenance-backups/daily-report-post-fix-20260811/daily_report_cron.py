#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily_report_cron.py

小賈每日日報（省 token · 2026-08-08）

1) 0-token 預篩 daily_report_prescreen_24h.py（三辦公室：小賈／小野／老黃）
2) 幾乎沒聊天 → stdout 空 → no_agent 靜默（0 LLM）
3) 有實質聊天 → 單次 hermes -z 產出日報並 print（TG 投遞）
4) 模型失敗／逾時／空回覆 → 回傳非 0，讓 cron 明確標示 failed，不冒充安靜日

模型固定：`grok-4.5`，provider 固定：`custom:local-(localhost:8317)`。

掛 cron：no_agent=true + script=daily_report_cron.py
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import date, datetime
from pathlib import Path

BASE = Path(os.environ.get("LOCALAPPDATA", r"C:\Users\c1937\AppData\Local")) / "hermes"
SCRIPTS = BASE / "scripts"
VENV_HERMES = BASE / "hermes-agent" / "venv" / "Scripts" / "hermes.exe"
PRESCREEN = SCRIPTS / "daily_report_prescreen_24h.py"
DEPT_SCAN = SCRIPTS / "dept_daily_scan_24h.py"

MODEL = "grok-4.5"
PROVIDER = "custom:local-(localhost:8317)"
BASE_URL = "http://localhost:8317/v1"
ANCHOR = date(2026, 6, 19)


def hermes_bin() -> str:
    if VENV_HERMES.exists():
        return str(VENV_HERMES)
    return "hermes"


def run_cmd(args: list[str], timeout: int = 90) -> tuple[int, str, str]:
    r = subprocess.run(
        args,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
    )
    return r.returncode, (r.stdout or "").strip(), (r.stderr or "").strip()


def run_prescreen() -> tuple[bool, str]:
    rc, out, err = run_cmd([sys.executable, str(PRESCREEN)], timeout=60)
    if rc != 0:
        print(f"prescreen rc={rc}: {err[:300]}", file=sys.stderr)
        # 預篩失敗：保守安靜，避免誤燒
        return False, out
    if not out or out.startswith("SKIP_QUIET"):
        return False, out
    if out.startswith("SHOULD_RUN"):
        return True, out
    return False, out


def period_n(today: date) -> int:
    return (today - ANCHOR).days + 1


def build_prompt(prescreen: str, dept: str, today: str, n: int) -> str:
    return f"""你是小賈（Jarvis），Gogoro 四億的居家 AI agent。現在是每日日報時間（Grok 4.5 · v8 有聊才報 · 2026-08-08）。

【必須】先載入並遵守 skill：`xiaojia-daily-report`（格式鐵律以 skill 為準）。

【已完成 0-token 預篩｜有實質聊天才會進到這裡】
{prescreen}

【部門掃描 stdout｜已跑完，勿再重跑腳本】
{dept if dept else "（部門掃描空）"}

【資料｜省 token】
1. `session_search` 近 24h **default** 對話，排除 source=cron；browse 後只深讀 **2～3** 個關鍵 session（優先預篩列出的）。
2. 若預篩／部門掃描顯示小野／老黃有重活：`session_search(..., profile=\"creator\"|\"tech\")` 最多各 1 線。
3. `mnemosyne_recall` 只查 **default 私庫** 近期高價值（不要 dump）。
4. 終端快查 skills／config mtime 可選；`99-System` 近 24h 改動一句掛做事辦公室。
5. OB：`00-Inbox` 待分流 + `04-Tasks/待評估區.md` 未結案（可略若已極省）。

【期數 N｜鐵律】
今日已算好：N = **{n}**（日期 {today}）。標題用這個數字。

【輸出｜v5 手機版 + 🏢】
開頭：
🧠 小賈日報
`{today}` · 第 {n} 期 · 昨日 13:00 → 今日 13:00

段落順序固定（無事可刪；**必留** 🧠 與 🏢）：
🧠 我的成長 → 🛠 改動總覽 → 💡 新結論 → ⚠️ 待辦/警告 → 📥 OB 待整理 → 🏢 三辦公室 → 🔮 明日建議

🏢 三辦公室：每辦公室 1～2 行 + 記憶有無；無活寫「無」。
結構：分類小標題頂格 → 細節 2 空格縮排 → 結論「→ …」
🧠 結尾必加：你最重視的是 `「我更懂你」>「我做了什麼」`
footer 全篇只 1 次：———————
結尾：週一至六「☀️ 開工順利！」／週日「🌿 週日輕鬆收」

【硬規則】
- 總長 < 1600 字；繁中；直接輸出正文（無開場白、無 [SILENT]）
- 禁用 ##／###、━━━、nested **、表格、code block（日期那行 backtick 除外）
- 禁用 chat_id／cron id／「測試」標籤／晚安字眼
- 不裝工具、不改設定
- 日報＝誰做了什麼；不是洞察力
"""


def run_llm(prompt: str) -> tuple[int, str]:
    env = os.environ.copy()
    env["HERMES_HOME"] = str(BASE)
    tmp = BASE / "cache" / "daily_report_prompt.txt"
    tmp.parent.mkdir(parents=True, exist_ok=True)
    tmp.write_text(prompt, encoding="utf-8")

    cmd = [
        hermes_bin(),
        "-z",
        prompt,
        "-m",
        MODEL,
        "--provider",
        PROVIDER,
    ]
    r = subprocess.run(
        cmd,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        timeout=900,
        cwd=str(BASE),
    )
    out = (r.stdout or "").strip()
    err = (r.stderr or "").strip()
    if r.returncode != 0:
        print(f"hermes rc={r.returncode}", file=sys.stderr)
        if err:
            print(err[:1200], file=sys.stderr)
        return r.returncode, out
    if err and "error" in err.lower():
        print(err[:400], file=sys.stderr)
    return 0, out


def main() -> int:
    if not PRESCREEN.exists():
        print(f"missing {PRESCREEN}", file=sys.stderr)
        return 1

    has, prescreen = run_prescreen()
    if not has:
        # 空 stdout = 靜默，0 LLM
        print(
            f"daily_report skip quiet @ {datetime.now().isoformat(timespec='seconds')}",
            file=sys.stderr,
        )
        if prescreen:
            print(prescreen.splitlines()[0], file=sys.stderr)
        return 0

    dept = ""
    if DEPT_SCAN.exists():
        try:
            _, dept, derr = run_cmd([sys.executable, str(DEPT_SCAN)], timeout=60)
            if derr:
                print(derr[:200], file=sys.stderr)
        except Exception as e:
            print(f"dept scan: {e}", file=sys.stderr)

    today_d = date.today()
    today = today_d.isoformat()
    n = period_n(today_d)
    prompt = build_prompt(prescreen, dept, today, n)
    print(f"# daily_report pass → LLM ({MODEL}) N={n}", file=sys.stderr)
    print(prescreen.splitlines()[0], file=sys.stderr)

    rc, out = run_llm(prompt)
    if rc != 0 or not out:
        print(f"LLM rc={rc} empty={not out}", file=sys.stderr)
        # 有內容卻產不出日報時，回傳失敗，讓 cron 顯示 failed，避免
        # 把「模型失敗」誤報成「今天沒內容」。
        return rc if rc != 0 else 1

    if len(out) > 4500:
        out = out[:4500] + "\n…"
    print(out)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except subprocess.TimeoutExpired:
        print("daily_report timeout", file=sys.stderr)
        raise SystemExit(1)
    except Exception as e:
        print(f"daily_report error: {e}", file=sys.stderr)
        raise SystemExit(1)
