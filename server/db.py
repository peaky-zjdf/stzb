# -*- coding: utf-8 -*-
"""SQLite 数据层（stdlib sqlite3，零第三方依赖）。"""
from __future__ import annotations

import json
import os
import sqlite3
import threading
import time

_SCHEMA = """
CREATE TABLE IF NOT EXISTS members (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    pos INTEGER DEFAULT 0,
    power INTEGER DEFAULT 0,
    wu INTEGER DEFAULT 0,
    contribute_total INTEGER DEFAULT 0,
    contribute_week INTEGER DEFAULT 0,
    group_name TEXT DEFAULT '',
    join_time INTEGER DEFAULT 0,
    raw_json TEXT DEFAULT '',
    updated_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS reports (
    battle_id INTEGER PRIMARY KEY,
    time INTEGER DEFAULT 0,
    wid INTEGER DEFAULT 0,
    wid_name TEXT DEFAULT '',
    city_type INTEGER DEFAULT 0,
    garrison INTEGER DEFAULT 0,
    npc INTEGER DEFAULT 0,
    fight_type INTEGER DEFAULT 0,
    result INTEGER DEFAULT 0,
    attack_name TEXT DEFAULT '',
    attack_role_id TEXT DEFAULT '',
    attack_union_name TEXT DEFAULT '',
    attack_hp INTEGER DEFAULT 0,
    attacker_gongxun INTEGER DEFAULT 0,
    attacker_xwc INTEGER DEFAULT 0,
    attack_base_heroid INTEGER DEFAULT 0,
    attack_idu TEXT DEFAULT '',
    defend_name TEXT DEFAULT '',
    defend_role_id TEXT DEFAULT '',
    defend_union_name TEXT DEFAULT '',
    defend_hp INTEGER DEFAULT 0,
    defender_gongxun INTEGER DEFAULT 0,
    defender_xwc INTEGER DEFAULT 0,
    defend_base_heroid INTEGER DEFAULT 0,
    defend_idu TEXT DEFAULT '',
    raw_json TEXT DEFAULT '',
    captured_at INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_reports_time ON reports(time);
CREATE INDEX IF NOT EXISTS idx_reports_attack ON reports(attack_name);
CREATE INDEX IF NOT EXISTS idx_reports_defend ON reports(defend_name);
CREATE TABLE IF NOT EXISTS books (
    role_name TEXT PRIMARY KEY,
    server TEXT DEFAULT '',
    power INTEGER DEFAULT 0,
    alliance_name TEXT DEFAULT '',
    group_name TEXT DEFAULT '',
    login_days INTEGER DEFAULT 0,
    max_season_kills INTEGER DEFAULT 0,
    max_merit INTEGER DEFAULT 0,
    max_power INTEGER DEFAULT 0,
    season_count INTEGER DEFAULT 0,
    max_season_siege INTEGER DEFAULT 0,
    raw_json TEXT DEFAULT '',
    updated_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS settings (
    key TEXT PRIMARY KEY,
    value TEXT
);
CREATE TABLE IF NOT EXISTS battle_details (
    battle_id INTEGER PRIMARY KEY,
    full INTEGER DEFAULT 0,
    report_str TEXT DEFAULT '',
    raw_json TEXT DEFAULT '',
    captured_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS city_live (
    wid INTEGER PRIMARY KEY,
    name TEXT DEFAULT '',
    union_id INTEGER DEFAULT 0,
    union_name TEXT DEFAULT '',
    leader_name TEXT DEFAULT '',
    relation TEXT DEFAULT '',
    first_time INTEGER DEFAULT 0,
    durability INTEGER DEFAULT 0,
    kill_rank TEXT DEFAULT '[]',
    siege_rank TEXT DEFAULT '[]',
    raw_json TEXT DEFAULT '',
    captured_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS union_diplomacy (
    union_id INTEGER,
    target_union_id INTEGER,
    relationship INTEGER,
    updated_at INTEGER DEFAULT 0,
    PRIMARY KEY (union_id, target_union_id)
);
CREATE TABLE IF NOT EXISTS forts (
    fort_id INTEGER PRIMARY KEY,
    owner TEXT DEFAULT '',
    uid INTEGER DEFAULT 0,
    union_id INTEGER DEFAULT 0,
    union_name TEXT DEFAULT '',
    captured_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS scouts (
    wid INTEGER PRIMARY KEY,
    name TEXT DEFAULT '',
    hp INTEGER DEFAULT 0,
    max_hp INTEGER DEFAULT 0,
    owner TEXT DEFAULT '',
    detail TEXT DEFAULT '',
    captured_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS durability_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    wid INTEGER,
    durability INTEGER,
    at INTEGER
);
CREATE TABLE IF NOT EXISTS land_claims (
    wid INTEGER PRIMARY KEY,
    union_id INTEGER DEFAULT 0,
    union_name TEXT DEFAULT '',
    updated_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS hero_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', country TEXT DEFAULT '',
    cost REAL DEFAULT 0, group_name TEXT DEFAULT '', attack REAL DEFAULT 0,
    def REAL DEFAULT 0, intelligence REAL DEFAULT 0, speed REAL DEFAULT 0,
    policy_name TEXT DEFAULT '', method_name TEXT DEFAULT '', desc TEXT DEFAULT '',
    data_json TEXT DEFAULT '', icon_id INTEGER DEFAULT 0);

CREATE TABLE IF NOT EXISTS skill_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', quality TEXT DEFAULT '',
    type TEXT DEFAULT '', target TEXT DEFAULT '', distance REAL DEFAULT 0,
    probability TEXT DEFAULT '', desc TEXT DEFAULT '', data_json TEXT DEFAULT '');

CREATE TABLE IF NOT EXISTS gear_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', quality TEXT DEFAULT '',
    type TEXT DEFAULT '', skill_name TEXT DEFAULT '', skill_desc TEXT DEFAULT '',
    obtain TEXT DEFAULT '', data_json TEXT DEFAULT '');

CREATE TABLE IF NOT EXISTS city_lib (
    wid INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    x INTEGER, y INTEGER,
    kind TEXT,
    variants INTEGER);

CREATE TABLE IF NOT EXISTS agents (
    agent_id TEXT PRIMARY KEY,
    last_seen INTEGER DEFAULT 0,
    role_name TEXT DEFAULT '',
    reports_seen INTEGER DEFAULT 0,
    members_seen INTEGER DEFAULT 0,
    note TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS ingest_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    agent_id TEXT DEFAULT '',
    kind TEXT DEFAULT '',
    count INTEGER DEFAULT 0,
    at INTEGER DEFAULT 0
);
"""

_REPORT_COLS = [
    "battle_id", "time", "wid", "wid_name", "city_type", "garrison", "npc",
    "fight_type", "result", "attack_name", "attack_role_id", "attack_union_name",
    "attack_hp", "attacker_gongxun", "attacker_xwc", "attack_base_heroid",
    "attack_idu", "defend_name", "defend_role_id", "defend_union_name",
    "defend_hp", "defender_gongxun", "defender_xwc", "defend_base_heroid",
    "defend_idu",
]
_MEMBER_COLS = ["id", "name", "pos", "power", "wu", "contribute_total",
                "contribute_week", "group_name", "join_time"]


class Database:
    def __init__(self, path: str) -> None:
        self.path = path
        os.makedirs(os.path.dirname(os.path.abspath(path)) or ".", exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.executescript(_SCHEMA)
        self._conn.commit()

    def backup(self, dest_path: str) -> str:
        """在线热备份（sqlite3 backup API，不中断读写）。"""
        os.makedirs(os.path.dirname(os.path.abspath(dest_path)) or ".", exist_ok=True)
        with self._lock:
            dest = sqlite3.connect(dest_path)
            try:
                self._conn.backup(dest)
            finally:
                dest.close()
        return dest_path

    # ------------------------------------------------------------- 写入

    def upsert_reports(self, reports: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for r in reports:
                vals = [r.get(c, 0 if c not in ("wid_name", "attack_name", "attack_role_id",
                                                "attack_union_name", "attack_idu", "defend_name",
                                                "defend_role_id", "defend_union_name",
                                                "defend_idu", "raw_json") else "")
                        for c in _REPORT_COLS]
                self._conn.execute(
                    f"""INSERT OR REPLACE INTO reports
                        ({', '.join(_REPORT_COLS)}, raw_json, captured_at)
                        VALUES ({', '.join('?' * len(_REPORT_COLS))}, ?, ?)""",
                    vals + [r.get("raw_json", ""), now])
                n += 1
            self._conn.commit()
        return n

    def upsert_members(self, members: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for m in members:
                self._conn.execute(
                    """INSERT OR REPLACE INTO members
                       (id, name, pos, power, wu, contribute_total, contribute_week,
                        group_name, join_time, raw_json, updated_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
                    (m.get("id"), m.get("name", ""), m.get("pos", 0), m.get("power", 0),
                     m.get("wu", 0), m.get("contribute_total", 0), m.get("contribute_week", 0),
                     m.get("group") or m.get("group_name", ""), m.get("join_time", 0),
                     m.get("raw_json", ""), now))
                n += 1
            self._conn.commit()
        return n

    def upsert_battle_details(self, details: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for d in details:
                if not d.get("battle_id") or not d.get("report"):
                    continue
                self._conn.execute(
                    """INSERT OR REPLACE INTO battle_details
                       (battle_id, full, report_str, raw_json, captured_at)
                       VALUES (?,?,?,?,?)""",
                    (d.get("battle_id"), 1 if d.get("full") else 0,
                     d.get("report", ""), d.get("raw_json", ""), now))
                n += 1
            self._conn.commit()
        return n

    def upsert_cities(self, cities: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for c in cities:
                if not c.get("wid"):
                    continue
                self._conn.execute(
                    """INSERT OR REPLACE INTO city_live
                       (wid, name, union_id, union_name, leader_name, relation,
                        first_time, durability, kill_rank, siege_rank, raw_json, captured_at)
                       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
                    (c.get("wid"), c.get("name", ""), c.get("union_id") or 0,
                     c.get("union_name", ""), c.get("leader_name", ""),
                     c.get("relation", ""), c.get("first_time") or 0,
                     c.get("durability") or 0,
                     json.dumps(c.get("kill_rank", []), ensure_ascii=False),
                     json.dumps(c.get("siege_rank", []), ensure_ascii=False),
                     c.get("raw_json", ""), now))
                # 耐久历史采样（攻城进度预测用）
                self._conn.execute(
                    "INSERT INTO durability_log (wid, durability, at) VALUES (?,?,?)",
                    (c.get("wid"), c.get("durability") or 0, now))
                n += 1
            self._conn.commit()
        return n

    def upsert_diplomacy(self, rows: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for r in rows:
                if not r.get("union_id") or not r.get("target_union_id"):
                    continue
                self._conn.execute(
                    """INSERT OR REPLACE INTO union_diplomacy
                       (union_id, target_union_id, relationship, updated_at)
                       VALUES (?,?,?,?)""",
                    (r["union_id"], r["target_union_id"],
                     r.get("relationship", 0), now))
                n += 1
            self._conn.commit()
        return n

    def upsert_forts(self, rows: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for r in rows:
                if not r.get("fort_id"):
                    continue
                self._conn.execute(
                    "INSERT OR REPLACE INTO forts (fort_id, owner, uid, union_id, union_name, captured_at)"
                    " VALUES (?,?,?,?,?,?)",
                    (r["fort_id"], r.get("owner", ""), r.get("uid", 0),
                     r.get("union_id", 0), r.get("union_name", ""), now))
                n += 1
            self._conn.commit()
        return n

    def upsert_land_claims(self, rows: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for r in rows:
                self._conn.execute(
                    """INSERT OR REPLACE INTO land_claims
                       (wid, union_id, union_name, updated_at) VALUES (?,?,?,?)""",
                    (r.get("wid"), r.get("union_id", 0),
                     r.get("union_name", "") or "", now))
                n += 1
            self._conn.commit()
        return n

    def upsert_scouts(self, rows: list[dict]) -> int:
        now = int(time.time())
        n = 0
        with self._lock:
            for r in rows:
                if not r.get("wid"):
                    continue
                self._conn.execute(
                    "INSERT OR REPLACE INTO scouts (wid, name, hp, max_hp, owner, detail, captured_at)"
                    " VALUES (?,?,?,?,?,?,?)",
                    (r["wid"], r.get("name", ""), r.get("hp", 0),
                     r.get("max_hp", 0), r.get("owner", ""), r.get("detail", ""), now))
                n += 1
            self._conn.commit()
        return n

    def upsert_book(self, book: dict) -> None:
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                """INSERT OR REPLACE INTO books
                   (role_name, server, power, alliance_name, group_name, login_days,
                    max_season_kills, max_merit, max_power, season_count, max_season_siege,
                    raw_json, updated_at)
                   VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (book.get("role_name", ""), book.get("server", ""), book.get("power") or 0,
                 book.get("alliance_name", ""), book.get("group_name", ""),
                 book.get("login_days") or 0, book.get("max_season_kills") or 0,
                 book.get("max_merit") or 0, book.get("max_power") or 0,
                 book.get("season_count") or 0, book.get("max_season_siege") or 0,
                 json.dumps(book.get("raw", {}), ensure_ascii=False), now))
            self._conn.commit()

    def touch_agent(self, agent_id: str, role_name: str = "",
                    reports: int = 0, members: int = 0) -> None:
        now = int(time.time())
        with self._lock:
            self._conn.execute(
                """INSERT INTO agents (agent_id, last_seen, role_name, reports_seen, members_seen)
                   VALUES (?,?,?,?,?)
                   ON CONFLICT(agent_id) DO UPDATE SET
                     last_seen=excluded.last_seen,
                     role_name=CASE WHEN excluded.role_name!='' THEN excluded.role_name ELSE agents.role_name END,
                     reports_seen=agents.reports_seen + excluded.reports_seen,
                     members_seen=agents.members_seen + excluded.members_seen""",
                (agent_id, now, role_name, reports, members))
            if reports or members:
                self._conn.execute(
                    "INSERT INTO ingest_log (agent_id, kind, count, at) VALUES (?,?,?,?)",
                    (agent_id, "upload" + ("+reports" if reports else "") +
                     ("+members" if members else ""), reports + members, now))
            self._conn.commit()

    # ------------------------------------------------------------- 规则/设置

    def get_setting(self, key: str, default: str = "") -> str:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)",
                               (key, value))
            self._conn.commit()

    # ------------------------------------------------------------- 查询

    def query(self, sql: str, params: tuple = ()) -> list[dict]:
        with self._lock:
            return [dict(r) for r in self._conn.execute(sql, params).fetchall()]

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self._lock:
            cur = self._conn.execute(sql, params)
            self._conn.commit()
            return cur

    def counts(self) -> dict:
        out = {}
        for t in ("members", "reports", "books", "agents"):
            out[t] = self._conn.execute(f"SELECT COUNT(*) c FROM {t}").fetchone()["c"]
        return out
