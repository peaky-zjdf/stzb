# -*- coding: utf-8 -*-
"""从 cmd262 抓包样本播种 land_claims 表（领土归属）。"""
import glob
import json
import os
import re
import sqlite3
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, ROOT)
from protocol import parse_land_claims  # noqa: E402


def loads_loose(text: str):
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        t = re.sub(r"([{,])(\d+):", r'\1"\2":', text.strip())
        if not t.startswith("["):
            t = "[" + t
        return json.loads(t)


def main() -> None:
    db_path = os.path.join(ROOT, "server", "data", "jungong.db")
    files = sorted(glob.glob(os.path.join(ROOT, "research", "dumps", "map_recon", "cmd262_*.bin")))
    total = 0
    claims: dict = {}
    for fn in files:
        raw = open(fn, "rb").read().decode("utf-8", errors="replace")
        try:
            data = loads_loose(raw)
        except json.JSONDecodeError:
            print("解析失败:", os.path.basename(fn))
            continue
        for row in parse_land_claims(data):
            claims[row["wid"]] = row
    conn = sqlite3.connect(db_path)
    now = int(time.time())
    for row in claims.values():
        conn.execute("INSERT OR REPLACE INTO land_claims (wid, union_id, union_name, updated_at) VALUES (?,?,?,?)",
                     (row["wid"], row["union_id"], row["union_name"], now))
        total += 1
    conn.commit()
    # 统计
    cur = conn.execute("SELECT union_name, COUNT(*) FROM land_claims GROUP BY union_name ORDER BY 2 DESC LIMIT 12")
    print(f"播种完成: {len(files)} 个样本 -> {total} 个地块")
    for name, cnt in cur.fetchall():
        print(f"  {name or '(无主)'}: {cnt}")


if __name__ == "__main__":
    main()
