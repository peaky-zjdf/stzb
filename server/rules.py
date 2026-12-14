# -*- coding: utf-8 -*-
"""
军功规则引擎（可配置）
======================
军功 = Σ (指标_i × 权重_i)，全部权重与口径开关可在 Web 面板调整，即时生效。

指标定义（按成员、按周期聚合，周期边界为服务器本地时区 0 点）：
    wuxun      武勋      战报 attacker_gongxun（其为进攻方）+ defender_gongxun（其为防守方）之和
    kills      杀敌      战报 attacker_xwc / defender_xwc 之和（xwc = 战斗消灭口径，来自服务器下发）
    battles    出战      作为进攻或防守方的战报次数
    siege      攻城      作为进攻方、city_type > 0 且 garrison = 0（主力攻城）的战报次数
                         （wid_name='战场' 的遭遇战不计）
    demolish   拆迁      作为进攻方且 garrison = 1（拆迁队）的战报次数
    attendance 考勤      参与的攻城事件数：按 (wid, 时间窗) 聚合的攻城事件去重（进攻方视角）

附加口径：
    只统计本盟成员（同盟名取自主公簿 alliance_name），敌盟玩家不进榜。
    当前版本战报的 attacker/defender_gongxun 恒为 0（官方武勋以成员表 wu 为准），
    战报级战果口径使用 xwc（杀敌）。

口径开关：
    exclude_npc    忽略 NPC 战斗（npc=1 的战报不计任何指标）
    count_defense  防守方指标计入 wuxun/kills/battles（关闭则仅进攻方计分）
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

DEFAULT_RULES = {
    "weights": {
        "wuxun": 0.0,        # 武勋权重（通常 0：总武勋单独展示，不重复计军功）
        "kills": 0.0,        # 杀敌
        "battles": 10.0,     # 出战次数
        "siege": 50.0,       # 攻城
        "demolish": 30.0,    # 拆迁
        "attendance": 100.0  # 考勤
    },
    "exclude_npc": True,
    "count_defense": True,
    "attendance_window_hours": 4,
}

_METRIC_LABELS = {
    "wuxun": "武勋",
    "kills": "杀敌",
    "battles": "出战次数",
    "siege": "攻城次数",
    "demolish": "拆迁次数",
    "attendance": "考勤次数",
}

PERIODS = {"day", "week", "season"}


def load_rules(db) -> dict:
    raw = db.get_setting("rules", "")
    if raw:
        try:
            cfg = json.loads(raw)
            merged = json.loads(json.dumps(DEFAULT_RULES))
            merged.update(cfg)
            return merged
        except json.JSONDecodeError:
            pass
    return json.loads(json.dumps(DEFAULT_RULES))


def save_rules(db, rules: dict) -> dict:
    merged = json.loads(json.dumps(DEFAULT_RULES))
    merged.update(rules or {})
    db.set_setting("rules", json.dumps(merged, ensure_ascii=False))
    return merged


def period_start(period: str, now: datetime | None = None) -> int:
    """周期起点（本地时区 0 点）对应的 epoch 秒；season 返回 0。"""
    now = now or datetime.now()
    if period == "day":
        base = now.replace(hour=0, minute=0, second=0, microsecond=0)
    elif period == "week":
        base = now.replace(hour=0, minute=0, second=0, microsecond=0)
        base -= timedelta(days=base.weekday())
    else:
        return 0
    return int(base.timestamp())


def compute_leaderboard(db, rules: dict, period: str = "season",
                        group: str = "", limit: int = 200) -> list[dict]:
    """聚合成员指标并计算军功得分。"""
    since = period_start(period)
    exclude_npc = rules.get("exclude_npc", True)
    count_defense = rules.get("count_defense", True)
    w = rules.get("weights", {})

    where = ["1=1"]
    params: list = []
    if since:
        where.append("time >= ?")
        params.append(since)
    if exclude_npc:
        where.append("npc = 0")
    cond = " AND ".join(where)

    # 只统计本盟（同盟名取自主公簿）；无主公簿数据时不过滤
    our_union = db.query(
        "SELECT alliance_name FROM books WHERE alliance_name != '' LIMIT 1")
    our_union = our_union[0]["alliance_name"] if our_union else ""
    atk_union = " AND attack_union_name = ?" if our_union else ""
    def_union = " AND defend_union_name = ?" if our_union else ""

    atk_params = (rules.get("attendance_window_hours", 4), *params)
    if our_union:
        atk_params = (*atk_params, our_union)
    atk = db.query(f"""
        SELECT attack_name AS name,
               SUM(attacker_gongxun) AS wuxun, SUM(attacker_xwc) AS kills,
               COUNT(*) AS battles,
               SUM(CASE WHEN city_type > 0 AND garrison = 0 AND wid_name != '战场'
                    THEN 1 ELSE 0 END) AS siege,
               SUM(CASE WHEN garrison = 1 THEN 1 ELSE 0 END) AS demolish,
               COUNT(DISTINCT CASE WHEN city_type > 0 AND wid_name != '战场'
                     THEN wid || '#' || (time / (3600 * ?)) END) AS attendance
        FROM reports WHERE {cond} AND attack_name != ''{atk_union}
        GROUP BY attack_name""", atk_params)

    defn = {}
    if count_defense:
        def_params = tuple(params) + ((our_union,) if our_union else ())
        defn = {r["name"]: r for r in db.query(f"""
            SELECT defend_name AS name,
                   SUM(defender_gongxun) AS wuxun, SUM(defender_xwc) AS kills,
                   COUNT(*) AS battles
            FROM reports WHERE {cond} AND defend_name != ''{def_union}
            GROUP BY defend_name""", def_params)}

    members = {m["name"]: m for m in db.query("SELECT * FROM members")}
    rows: dict[str, dict] = {}

    def ensure(name: str) -> dict:
        if name not in rows:
            m = members.get(name, {})
            rows[name] = {
                "name": name,
                "group": m.get("group_name", "") or "未登记",
                "power": m.get("power", 0),
                "wu_total": m.get("wu", 0),          # 成员表官方总武勋
                "wuxun": 0, "kills": 0, "battles": 0,
                "siege": 0, "demolish": 0, "attendance": 0,
            }
        return rows[name]

    for r in atk:
        row = ensure(r["name"])
        for k in ("wuxun", "kills", "battles", "siege", "demolish", "attendance"):
            row[k] += r[k] or 0
    for name, r in defn.items():
        row = ensure(name)
        row["wuxun"] += r["wuxun"] or 0
        row["kills"] += r["kills"] or 0
        row["battles"] += r["battles"] or 0

    out = []
    for row in rows.values():
        row["score"] = round(sum(row[k] * (w.get(k, 0) or 0) for k in _METRIC_LABELS), 2)
        out.append(row)

    if group:
        out = [r for r in out if r["group"] == group]
    out.sort(key=lambda r: (-r["score"], -r["wuxun"], r["name"]))
    return out[:limit]


def compute_attendance(db, rules: dict, wid: int = 0,
                       since: int = 0, until: int = 0,
                       window_hours: int | None = None) -> list[dict]:
    """
    攻城考勤：按 (wid, 时间窗) 聚合攻城事件，列出每个成员的主力/拆迁出勤。
    """
    window = window_hours or rules.get("attendance_window_hours", 4)
    where = ["city_type > 0", "attack_name != ''", "wid_name != '战场'"]
    params: list = []
    if wid:
        where.append("wid = ?")
        params.append(wid)
    if since:
        where.append("time >= ?")
        params.append(since)
    if until:
        where.append("time <= ?")
        params.append(until)
    if rules.get("exclude_npc", True):
        where.append("npc = 0")
    rows = db.query(f"""
        SELECT wid, wid_name, time, attack_name, garrison, attack_base_heroid
        FROM reports WHERE {' AND '.join(where)} ORDER BY wid, time""", tuple(params))

    events: dict[tuple, dict] = {}
    for r in rows:
        key = (r["wid"], r["time"] // (3600 * window))
        ev = events.setdefault(key, {
            "wid": r["wid"], "wid_name": r["wid_name"],
            "window_start": (r["time"] // (3600 * window)) * 3600 * window,
            "members": {},
        })
        u = ev["members"].setdefault(r["attack_name"], {
            "name": r["attack_name"], "atk_num": 0, "dis_num": 0,
            "atk_teams": set(), "dis_teams": set(),
        })
        if r["garrison"] == 1:
            u["dis_num"] += 1
            u["dis_teams"].add(r["attack_base_heroid"])
        else:
            u["atk_num"] += 1
            u["atk_teams"].add(r["attack_base_heroid"])

    out = []
    for ev in events.values():
        members = []
        for u in ev["members"].values():
            members.append({
                "name": u["name"], "atk_num": u["atk_num"], "dis_num": u["dis_num"],
                "atk_team_num": len(u["atk_teams"]), "dis_team_num": len(u["dis_teams"]),
            })
        members.sort(key=lambda u: (-(u["atk_num"] + u["dis_num"]), u["name"]))
        out.append({
            "wid": ev["wid"], "wid_name": ev["wid_name"],
            "window_start": ev["window_start"],
            "member_count": len(members), "members": members,
        })
    out.sort(key=lambda e: -e["window_start"])
    return out


def metric_labels() -> dict:
    return dict(_METRIC_LABELS)
