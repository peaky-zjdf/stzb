# -*- coding: utf-8 -*-
"""
战报详情解析：把 cmd 10 战报对象的 112 字段解析成可读的
「武将卡」（武将/红度/兵力/等级/政策/战法/宝物/兵种/阵容），
以及 cmd 6231 回放串的汇总统计段（战法统计/救援 等）。

用法（演示）: python capture/parse_detail.py research/dumps/cmd10_xxx.json
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# 兵种编码（率土常用：0无 1骑 2步 3弓 … 以游戏内为准，可校准）
TROOP_TYPES = {0: "无", 1: "骑兵", 2: "步兵", 3: "弓兵", 11: "特殊", 31: "特殊"}


def _split_semi(s: str) -> list[list[str]]:
    return [p.split(",") for p in (s or "").split(";") if p != ""]


def parse_side(obj: dict, side: str) -> dict:
    """side = 'attack' | 'defend'。提取单方 3 个武将槽位的完整信息。"""
    prefix = side
    heroes = []
    hero_rows = _split_semi(obj.get(f"{prefix}_all_hero_info", ""))
    advance_rows = _split_semi(obj.get(f"{prefix}_advance", ""))
    gear_rows = _split_semi(obj.get(f"{prefix}er_gear_info" if side == "attack"
                                   else "defender_gear_info", ""))
    troop_types = (obj.get(f"{prefix}_hero_type") or "").split(",")
    # 战法: all_skill_info 是双方共用 "槽位,技能,等级,技能,等级,技能,等级;..."
    skill_rows = _split_semi(obj.get("all_skill_info", ""))

    for i in range(3):
        h = hero_rows[i] if i < len(hero_rows) else []
        adv = advance_rows[i] if i < len(advance_rows) else []
        gear = gear_rows[i] if i < len(gear_rows) else []
        skills = []
        for row in skill_rows:
            if row and row[0] == str(i + 1):   # 槽位 1/2/3（攻方）；守方从 4 开始
                it = row[1:]
                for j in range(0, len(it) - 1, 2):
                    skills.append({"id": int(it[j] or 0), "level": int(it[j + 1] or 0)})
        if side == "defend":
            skills = []
            for row in skill_rows:
                if row and row[0] == str(i + 4):
                    it = row[1:]
                    for j in range(0, len(it) - 1, 2):
                        skills.append({"id": int(it[j] or 0), "level": int(it[j + 1] or 0)})
        heroes.append({
            "hero_id": int(h[0]) if len(h) > 0 and h[0] else 0,
            "level": int(h[1]) if len(h) > 1 and h[1] else 0,
            "troops": int(h[2]) if len(h) > 2 and h[2] else 0,        # 兵力
            "field4": int(h[3]) if len(h) > 3 and h[3] else 0,        # 待校准(损失/伤兵)
            "field5": int(h[4]) if len(h) > 4 and h[4] else 0,        # 待校准(伤兵)
            "red_stars": int(adv[0]) if adv and adv[0] else 0,        # 红度/进阶
            "gear": {"id": int(gear[0]) if gear and gear[0] else 0,
                     "level": int(gear[1]) if len(gear) > 1 and gear[1] else 0,
                     "effect": int(gear[2]) if len(gear) > 2 and gear[2] else 0},
            "troop_type": TROOP_TYPES.get(int(troop_types[i]) if i < len(troop_types) and troop_types[i] else 0,
                                          troop_types[i] if i < len(troop_types) else ""),
            "skills": skills,
        })
    return {
        "name": obj.get(f"{prefix}_name"),
        "union": obj.get(f"{prefix}_union_name"),
        "base_hero_id": obj.get(f"{prefix}_base_heroid"),   # 阵容主将
        "base_level": obj.get(f"{prefix}_base_level"),
        "total_troops": obj.get(f"{prefix}_hp"),            # 总兵力
        "policy": obj.get(f"{prefix}_hero_policy") or "",   # 政策
        "heroes": heroes,
    }


def parse_battle_detail(obj: dict) -> dict:
    """cmd 10 战报对象 -> 可读详情。"""
    return {
        "battle_id": obj.get("battle_id"),
        "time": obj.get("time"),
        "wid_name": obj.get("wid_name"),
        "result": obj.get("result"),
        "attack": parse_side(obj, "attack"),
        "defend": parse_side(obj, "defend"),
        "kills": {"attack_xwc": obj.get("attacker_xwc"),
                  "defend_xwc": obj.get("defender_xwc")},
    }


def parse_replay_summary(report_str: str) -> dict:
    """
    解析 cmd 6231 回放串的汇总统计段（尾部 68n/6pn/6tn/4bn 四件套）。
    字段语义已与游戏内「武将统计/战法统计」界面对照校准（2026-10）：
      6tn = [普通杀伤, 战法杀伤, 战法释放次数, 救援]
      4bn = [[普攻次数, 普攻杀伤], [战法ID, 释放次数, [_,杀伤], [_,救援]], ...]
      68n = [剩余兵力, 总伤兵]
      6pn = 本场伤兵
      损失 = 初始兵力(5pn 第2位) - 剩余兵力(68n[0])
    """
    tokens = report_str.split("#")
    # 初始兵力/等级/战法配置: 5pn,等级,兵力,技能,等级,...
    init: dict[int, dict] = {}
    hero_ids: dict[int, int] = {}   # unit -> heroId（0eN 段）
    unit = 0
    for t in tokens:
        if t.startswith("0e") and "," in t:
            n_s, hid = t.split(",", 1)
            n = n_s[2:]
            if n.isdigit():
                hero_ids[int(n)] = int(hid)
        if t.startswith("5p") and t[2].isdigit():
            parts = t.split(",")
            n = int(parts[0][2:])
            init[n] = {"level": int(parts[1] or 0), "troops_init": int(parts[2] or 0)}

    out: dict = {"units": [], "raw_head": tokens[:17]}
    for i, t in enumerate(tokens):
        if t.startswith("6t") and t[2].isdigit():
            n = int(t[2])
            vals = [int(x) for x in t.split(",")[1:]]
            unit_d: dict = {
                "unit": n,
                "hero_id": hero_ids.get(n, 0),
                "level": init.get(n, {}).get("level", 0),
                "troops_init": init.get(n, {}).get("troops_init", 0),
                "normal_damage": vals[0] if len(vals) > 0 else 0,
                "skill_damage": vals[1] if len(vals) > 1 else 0,
                "skill_casts": vals[2] if len(vals) > 2 else 0,
                "rescue": vals[3] if len(vals) > 3 else 0,
            }
            for t2 in tokens[max(0, i - 3): i + 4]:
                if t2.startswith(f"6p{n},"):
                    unit_d["wounded_this_battle"] = int(t2.split(",")[1])
                elif t2.startswith(f"68{n},"):
                    pair = [int(x) for x in t2.split(",")[1:]]
                    unit_d["troops_left"] = pair[0] if pair else 0
                    unit_d["wounded_total"] = pair[1] if len(pair) > 1 else 0
                elif t2.startswith(f"4b{n},"):
                    try:
                        sb = json.loads(t2[4:])
                        unit_d["normal_casts"] = sb[0][0]
                        unit_d["normal_damage_check"] = sb[0][1]
                        unit_d["skill_stats"] = [
                            {"skill_id": e[0], "casts": e[1],
                             "damage": e[2][1] if e[2] else 0,
                             "rescue": e[3][1] if e[3] else 0}
                            for e in sb[1:] if isinstance(e, list) and e
                        ]
                    except (json.JSONDecodeError, IndexError):
                        unit_d["skill_stats_raw"] = t2[4:]
            unit_d["loss"] = unit_d["troops_init"] - unit_d.get("troops_left", 0)
            out["units"].append(unit_d)
    return out


def main() -> None:
    path = sys.argv[1]
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    # cmd10 文件: [区id, [report...], 游标]；6231 文件: [x, {battle_id, report}, y]
    if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
        for obj in data[1][:2]:
            print(json.dumps(parse_battle_detail(obj), ensure_ascii=False, indent=2))
    elif isinstance(data, list) and isinstance(data[1], dict):
        rep = data[1].get("report") or data[1].get("brief_report", "")
        print(json.dumps(parse_replay_summary(rep), ensure_ascii=False, indent=2))
    else:
        print("未知文件形状")


if __name__ == "__main__":
    main()
