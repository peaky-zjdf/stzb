# -*- coding: utf-8 -*-
"""
官方图鉴入库：把官网武将库/战法库/宝物库数据（g0.gph.netease.com 官方 JSON）
全量写入数据库（hero_lib/skill_lib/gear_lib），并刷新 ID->名称 映射。

用法: python research/official/load_official.py <数据库路径，默认 server/data/jungong.db>
"""
import json
import sqlite3
import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
SCHEMA = """
CREATE TABLE IF NOT EXISTS hero_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', country TEXT DEFAULT '',
    cost REAL DEFAULT 0, group_name TEXT DEFAULT '', attack REAL DEFAULT 0,
    def REAL DEFAULT 0, intelligence REAL DEFAULT 0, speed REAL DEFAULT 0,
    policy_name TEXT DEFAULT '', method_name TEXT DEFAULT '', desc TEXT DEFAULT '',
    data_json TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS skill_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', quality TEXT DEFAULT '',
    type TEXT DEFAULT '', target TEXT DEFAULT '', distance REAL DEFAULT 0,
    probability TEXT DEFAULT '', desc TEXT DEFAULT '', data_json TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS gear_lib (
    id INTEGER PRIMARY KEY, name TEXT DEFAULT '', quality TEXT DEFAULT '',
    type TEXT DEFAULT '', skill_name TEXT DEFAULT '', skill_desc TEXT DEFAULT '',
    obtain TEXT DEFAULT '', data_json TEXT DEFAULT ''
);
"""

def _num(v) -> float:
    try:
        return float(v)
    except (TypeError, ValueError):
        return 0.0


def load(fn):
    return json.loads((BASE / fn).read_text(encoding="utf-8"))


def decode_gear_features(features: list) -> dict:
    """词条ID = 组号×10000 + 组内序号×100 + 等级。"""
    out = {}
    for entry in features:
        g = entry.get("groupId")
        for i, eff in enumerate(entry.get("featureInfo", []), 1):
            eid = g * 10000 + i * 100
            for lv in range(1, 11):
                out[str(eid + lv)] = {"name": eff.get("effectName", ""), "level": lv}
    return out


def main():
    db_path = sys.argv[1] if len(sys.argv) > 1 else str(
        BASE.parent.parent / "server" / "data" / "jungong.db")
    heroes, skills, gears = load("hero_extra.json"), load("skill_extra.json"), load("gear_id.json")
    conn = sqlite3.connect(db_path)
    conn.executescript(SCHEMA)
    # 旧库迁移：icon_id 列（变体武将卡图使用 iconId 而非 id）
    try:
        conn.execute("ALTER TABLE hero_lib ADD COLUMN icon_id INTEGER DEFAULT 0")
    except sqlite3.OperationalError:
        pass
    cur = conn.cursor()

    hero_names, skill_names, gear_names, policies = {}, {}, {}, {}
    hero_icons = {}
    n = 0
    for it in heroes:
        hid = str(it.get("id"))
        name = it.get("name") or it.get("methodName") or ""
        hero_names[hid] = name
        hero_icons[hid] = it.get("iconId") or it.get("id")
        policies[hid] = {"name": it.get("policyName", ""), "desc": it.get("policyDesc", "")}
        cur.execute("""INSERT OR REPLACE INTO hero_lib
            (id, name, country, cost, group_name, attack, def, intelligence, speed,
             policy_name, method_name, desc, data_json, icon_id)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)""", (
            it.get("id"), name, it.get("country", ""), _num(it.get("cost")),
            it.get("groupName") or it.get("group", ""),
            _num(it.get("attack")), _num(it.get("def")),
            _num(it.get("ruse") or it.get("intelligence")),
            _num(it.get("speed")),
            it.get("policyName", ""), it.get("methodName", ""),
            it.get("desc") or it.get("methodDesc", ""),
            json.dumps(it, ensure_ascii=False), hero_icons[hid]))
        n += 1
    for it in skills:
        sid = str(it.get("id"))
        skill_names[sid] = it.get("name", "")
        cur.execute("INSERT OR REPLACE INTO skill_lib VALUES (?,?,?,?,?,?,?,?,?)", (
            it.get("id"), it.get("name", ""), str(it.get("zfQuality", "")),
            str(it.get("type", "")), str(it.get("targetType", "")),
            _num(it.get("distance")), str(it.get("probability", "")),
            it.get("desc", ""), json.dumps(it, ensure_ascii=False)))
        n += 1
    for it in gears:
        gid = str(it.get("id"))
        gear_names[gid] = it.get("name", "")
        cur.execute("INSERT OR REPLACE INTO gear_lib VALUES (?,?,?,?,?,?,?,?)", (
            it.get("id"), it.get("name", ""), it.get("quality", ""),
            str(it.get("type", "")), it.get("skillName", ""),
            it.get("skillDesc", ""), it.get("obtain", ""),
            json.dumps(it, ensure_ascii=False)))
        n += 1

    # 刷新 ID->名称 映射（官方数据优先，覆盖旧表）
    for key, mp in [("hero_names", hero_names), ("skill_names", skill_names),
                    ("gear_names", gear_names), ("hero_policies", policies),
                    ("hero_icons", hero_icons),
                    ("gear_feature_names", decode_gear_features(load("gear_feature_extra.json")))]:
        cur.execute("INSERT OR REPLACE INTO settings (key, value) VALUES (?,?)",
                    (key, json.dumps(mp, ensure_ascii=False)))
    conn.commit()

    print(f"入库完成: hero_lib {len(heroes)} | skill_lib {len(skills)} | gear_lib {len(gears)}（共 {n} 条）")
    print(f"映射刷新: 武将 {len(hero_names)} | 战法 {len(skill_names)} | 宝物 {len(gear_names)} | 政策 {len(policies)}")
    conn.close()


if __name__ == "__main__":
    main()
