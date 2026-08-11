#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
daily_report_prescreen_24h.py

小賈日報 0-token 預篩：讀三辦公室 state.db，不呼叫 LLM。
- 有實質聊天 → 第一行 SHOULD_RUN，後續摘要
- 幾乎沒聊 → 第一行 SKIP_QUIET

門檻（刻意比洞察力寬：有聊就該報，不要求「成長素材」）：
- 任一非 cron session 且 message_count >= MIN_MSGS（預設 3）
- 或 msgs>=2 且 title 非純噪音
"""

from __future__ import annotations

import os
import re
import sqlite3
import time
from datetime import datetime
from pathlib import Path

HOURS = 24
MIN_MSGS = 3
MIN_MSGS_WITH_TITLE = 2
BASE = Path(os.environ.get("LOCALAPPDATA", r"C:\Users\c1937\AppData\Local")) / "hermes"

PROFILES = [
    ("小賈", "default", BASE / "state.db"),
    ("小野", "creator", BASE / "profiles" / "creator" / "state.db"),
    ("老黃", "tech", BASE / "profiles" / "tech" / "state.db"),
]

NOISE_TITLE = re.compile(
    r"^(hi|hello|test|測試|在嗎|你好|ok|嗯+|啊+|哈+|嘿嘿|lol)?$", re.I
)


def fetch_sessions(db: Path, cutoff: float) -> list[tuple]:
    if not db.exists():
        return []
    conn = sqlite3.connect(str(db))
    try:
        try:
            rows = conn.execute(
                """
                SELECT id, title, started_at, source,
                       COALESCE(message_count, 0) AS mc
                FROM sessions
                WHERE started_at IS NOT NULL
                  AND started_at >= ?
                  AND IFNULL(source, '') != 'cron'
                ORDER BY started_at DESC
                LIMIT 30
                """,
                (cutoff,),
            ).fetchall()
        except sqlite3.Error:
            rows = conn.execute(
                """
                SELECT id, title, started_at, source, 0
                FROM sessions
                WHERE started_at IS NOT NULL
                  AND started_at >= ?
                  AND IFNULL(source, '') != 'cron'
                ORDER BY started_at DESC
                LIMIT 30
                """,
                (cutoff,),
            ).fetchall()
    finally:
        conn.close()
    return rows


def is_substantive(title: str | None, mc: int) -> bool:
    t = (title or "").strip()
    if mc >= MIN_MSGS:
        return True
    if mc >= MIN_MSGS_WITH_TITLE and t and not NOISE_TITLE.match(t) and len(t) >= 2:
        return True
    return False


def main() -> int:
    cutoff = time.time() - HOURS * 3600
    hits: list[str] = []
    office_stats: list[str] = []

    for office, profile, db in PROFILES:
        rows = fetch_sessions(db, cutoff)
        sub = 0
        total_msgs = 0
        for sid, title, started, source, mc in rows:
            mc_i = int(mc or 0)
            total_msgs += mc_i
            if not is_substantive(title, mc_i):
                continue
            sub += 1
            ts = (
                datetime.fromtimestamp(started).strftime("%H:%M")
                if started
                else "??"
            )
            t = (title or sid[:12]).replace("|", "/").replace("\n", " ")[:40]
            hits.append(f"{office}|{profile}|{sid}|{mc_i}|{ts}|{t}")

        office_stats.append(
            f"{office}({profile}): sessions={len(rows)} substantive={sub} msgs_sum≈{total_msgs}"
        )

    if not hits:
        print("SKIP_QUIET")
        print(f"window_start={datetime.fromtimestamp(cutoff).isoformat(timespec='minutes')}")
        for line in office_stats:
            print(line)
        return 0

    print(f"SHOULD_RUN {len(hits)}")
    print(f"window_start={datetime.fromtimestamp(cutoff).isoformat(timespec='minutes')}")
    for line in office_stats:
        print(line)
    print("---sessions---")
    # 每辦公室最多 5 條給 LLM 當索引
    per: dict[str, int] = {}
    for h in hits:
        office = h.split("|", 1)[0]
        n = per.get(office, 0)
        if n >= 5:
            continue
        per[office] = n + 1
        print(h)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
