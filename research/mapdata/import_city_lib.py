# -*- coding: utf-8 -*-
"""导入城池坐标总库 -> server/data/jungong.db 表 city_lib。"""
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DB = ROOT / 'server' / 'data' / 'jungong.db'
SRC = Path(__file__).resolve().parent / 'city_lib.json'


def main():
    data = json.loads(SRC.read_text(encoding='utf-8'))
    cities = data['cities']
    landmarks = data.get('landmarks', {})
    conn = sqlite3.connect(DB)
    conn.executescript("""
        CREATE TABLE IF NOT EXISTS city_lib (
            wid INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            x INTEGER, y INTEGER,
            kind TEXT,
            variants INTEGER
        );
        CREATE INDEX IF NOT EXISTS idx_city_lib_name ON city_lib(name);
    """)
    conn.execute('DELETE FROM city_lib')
    conn.executemany(
        'INSERT OR REPLACE INTO city_lib (wid, name, x, y, kind, variants) '
        'VALUES (:wid, :name, :x, :y, :kind, :variants)', cities)
    # 州府地标也入表（kind=州府）
    rows = [{'wid': v['wid'], 'name': k, 'x': v['x'], 'y': v['y'],
             'kind': '州府', 'variants': 0} for k, v in landmarks.items()]
    conn.executemany(
        'INSERT OR REPLACE INTO city_lib (wid, name, x, y, kind, variants) '
        'VALUES (:wid, :name, :x, :y, :kind, :variants)', rows)
    conn.commit()
    total = conn.execute('SELECT COUNT(*) FROM city_lib').fetchone()[0]
    by_kind = conn.execute(
        'SELECT kind, COUNT(*) FROM city_lib GROUP BY kind').fetchall()
    conn.close()
    print(f'city_lib 导入完成: {total} 条 {dict(by_kind)}')


if __name__ == '__main__':
    sys.exit(main())
