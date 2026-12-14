# -*- coding: utf-8 -*-
"""
率土之滨军功系统 · 服务器端
============================
启动:  python server/app.py [--host 0.0.0.0] [--port 8787] [--token your-token]
       (token 也可写在 server/server_config.json 的 "token" 字段)

API:
  POST /api/v1/upload               抓包端上报（Header: X-Agent-Token）
  GET  /api/v1/stats                总览
  GET  /api/v1/leaderboard          军功排行 ?period=day|week|season&group=&limit=
  GET  /api/v1/reports              战报明细 ?name=&from=&to=&limit=&offset=
  GET  /api/v1/attendance           攻城考勤 ?wid=&from=&to=&window_hours=
  GET  /api/v1/members              同盟成员
  GET  /api/v1/rules                军功规则
  PUT  /api/v1/rules                修改军功规则
  GET  /api/v1/export/leaderboard.csv   排行导出
  GET  /api/v1/export/reports.csv       战报导出
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
import sys
import time
from datetime import datetime

from flask import Flask, jsonify, request, send_file, send_from_directory

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from db import Database          # noqa: E402
import rules as rules_engine     # noqa: E402

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CONFIG_PATH = os.path.join(BASE_DIR, "server_config.json")

app = Flask(__name__, static_folder=os.path.join(BASE_DIR, "static"),
            template_folder=os.path.join(BASE_DIR, "templates"))
app.config["JSON_AS_ASCII"] = False

db: Database | None = None
TOKEN = ""


def load_config() -> dict:
    cfg = {"host": "0.0.0.0", "port": 8787, "token": "stzb-jungong-2026",
           "db": os.path.join(BASE_DIR, "data", "jungong.db")}
    if os.path.exists(CONFIG_PATH):
        try:
            with open(CONFIG_PATH, encoding="utf-8") as f:
                cfg.update(json.load(f))
        except (json.JSONDecodeError, OSError):
            pass
    return cfg


def check_token() -> bool:
    return not TOKEN or request.headers.get("X-Agent-Token", "") == TOKEN


def api_error(msg: str, code: int = 400):
    return jsonify({"code": code, "msg": msg}), code


# ---------------------------------------------------------------- 采集上报

@app.post("/api/v1/upload")
def upload():
    if not check_token():
        return api_error("令牌错误", 401)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return api_error("请求体必须是 JSON 对象")
    agent_id = str(payload.get("agent_id", "unknown"))[:64]
    n_reports = n_members = 0

    reports = payload.get("reports") or []
    if isinstance(reports, list) and reports:
        for r in reports:
            if isinstance(r, dict) and r.get("raw_json") is None:
                r["raw_json"] = json.dumps(r, ensure_ascii=False)
        n_reports = db.upsert_reports(reports)

    members = payload.get("members") or []
    if isinstance(members, list) and members:
        n_members = db.upsert_members(members)

    book = payload.get("book")
    role_name = ""
    if isinstance(book, dict) and book.get("role_name"):
        db.upsert_book(book)
        role_name = book["role_name"]

    n_details = 0
    details = payload.get("battle_details") or []
    if isinstance(details, list) and details:
        n_details = db.upsert_battle_details(details)
        # 6231 随带的战报元数据（点击战报但不在同盟战报流时补录明细行）
        try:
            from protocol import parse_report
            for d in details:
                if isinstance(d.get("meta"), dict):
                    r = parse_report(d["meta"])
                    if r:
                        r["raw_json"] = json.dumps(d["meta"], ensure_ascii=False)
                        db.upsert_reports([r])
        except Exception:
            pass

    n_cities = 0
    cities = payload.get("cities") or []
    if isinstance(cities, list) and cities:
        n_cities = db.upsert_cities(cities)

    n_dip = 0
    dip = payload.get("diplomacy") or []
    if isinstance(dip, list) and dip:
        n_dip = db.upsert_diplomacy(dip)

    n_forts = db.upsert_forts(payload.get("forts") or [])
    n_scouts = db.upsert_scouts(payload.get("scouts") or [])
    n_lands = db.upsert_land_claims(payload.get("lands") or [])

    db.touch_agent(agent_id, role_name, n_reports, n_members)
    return jsonify({"code": 200, "msg": "ok",
                    "data": {"reports": n_reports, "members": n_members,
                             "book": bool(role_name), "battle_details": n_details,
                             "cities": n_cities, "diplomacy": n_dip,
                             "forts": n_forts, "scouts": n_scouts,
                             "lands": n_lands}})


# ---------------------------------------------------------------- 查询

@app.get("/api/v1/stats")
def stats():
    c = db.counts()
    agents = db.query("SELECT * FROM agents ORDER BY last_seen DESC LIMIT 20")
    for a in agents:
        a["last_seen_text"] = datetime.fromtimestamp(a["last_seen"]).strftime("%m-%d %H:%M:%S")
    today = rules_engine.period_start("day")
    today_reports = db.query("SELECT COUNT(*) c FROM reports WHERE time >= ?", (today,))[0]["c"]
    return jsonify({"code": 200, "data": {
        "counts": c, "agents": agents, "today_reports": today_reports,
        "server_time": int(time.time()),
    }})


@app.get("/api/v1/leaderboard")
def leaderboard():
    period = request.args.get("period", "season")
    if period not in rules_engine.PERIODS:
        return api_error("period 必须是 day/week/season")
    group = request.args.get("group", "")
    limit = min(int(request.args.get("limit", 200)), 1000)
    cfg = rules_engine.load_rules(db)
    rows = rules_engine.compute_leaderboard(db, cfg, period, group, limit)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return jsonify({"code": 200, "data": {"period": period, "rows": rows,
                                          "rules": cfg,
                                          "labels": rules_engine.metric_labels()}})


@app.get("/api/v1/reports")
def reports_list():
    name = request.args.get("name", "")
    ts_from = int(request.args.get("from", 0) or 0)
    ts_to = int(request.args.get("to", 0) or 0)
    limit = min(int(request.args.get("limit", 50)), 500)
    offset = max(int(request.args.get("offset", 0) or 0), 0)
    where, params = ["1=1"], []
    if name:
        where.append("(attack_name = ? OR defend_name = ?)")
        params += [name, name]
    if ts_from:
        where.append("time >= ?")
        params.append(ts_from)
    if ts_to:
        where.append("time <= ?")
        params.append(ts_to)
    cond = " AND ".join(where)
    rows = db.query(
        f"""SELECT battle_id, time, wid_name, city_type, garrison, npc, result,
                   attack_name, attack_union_name, attack_hp, attacker_gongxun,
                   attacker_xwc, defend_name, defend_union_name, defend_hp,
                   defender_gongxun, defender_xwc
            FROM reports WHERE {cond} ORDER BY time DESC LIMIT ? OFFSET ?""",
        (*params, limit, offset))
    total = db.query(f"SELECT COUNT(*) c FROM reports WHERE {cond}", tuple(params))[0]["c"]
    for r in rows:
        r["time_text"] = datetime.fromtimestamp(r["time"]).strftime("%m-%d %H:%M")
    return jsonify({"code": 200, "data": {"rows": rows, "total": total}})


@app.get("/api/v1/attendance")
def attendance():
    cfg = rules_engine.load_rules(db)
    wid = int(request.args.get("wid", 0) or 0)
    since = int(request.args.get("from", 0) or 0)
    until = int(request.args.get("to", 0) or 0)
    window = request.args.get("window_hours", type=int)
    events = rules_engine.compute_attendance(db, cfg, wid, since, until, window)
    for e in events:
        e["window_text"] = datetime.fromtimestamp(e["window_start"]).strftime("%m-%d %H:%M")
    return jsonify({"code": 200, "data": {"events": events}})


@app.get("/api/v1/lib")
def game_lib():
    """官方图鉴：type=heroes|skills|gears，q=关键词（名称/ID/描述模糊）。"""
    typ = request.args.get("type", "heroes")
    q = request.args.get("q", "").strip()
    table = {"heroes": "hero_lib", "skills": "skill_lib", "gears": "gear_lib"}.get(typ)
    if not table:
        return api_error("type 必须是 heroes/skills/gears")
    search_cols = {
        "hero_lib": ["name", "id", "desc", "policy_name", "method_name", "country"],
        "skill_lib": ["name", "id", "desc"],
        "gear_lib": ["name", "id", "skill_name", "skill_desc", "obtain"],
    }[table]
    where, params = ["1=1"], []
    if q:
        likes = " OR ".join(
            (f"CAST({c} AS TEXT) LIKE ?" if c == "id" else f"{c} LIKE ?") for c in search_cols)
        where.append(f"({likes})")
        params += [f"%{q}%"] * len(search_cols)
    rows = db.query(
        f"SELECT * FROM {table} WHERE {' AND '.join(where)} ORDER BY id DESC LIMIT 800",
        tuple(params))
    for r in rows:
        r.pop("data_json", None)
    return jsonify({"code": 200, "data": {"type": typ, "rows": rows, "total": len(rows)}})


@app.get("/api/v1/lib_detail")
def game_lib_detail():
    """图鉴详情：返回该条目的完整官方数据（data_json）。"""
    typ = request.args.get("type", "heroes")
    rid = request.args.get("id", "")
    table = {"heroes": "hero_lib", "skills": "skill_lib", "gears": "gear_lib"}.get(typ)
    if not table or not rid:
        return api_error("参数不足")
    rows = db.query(f"SELECT data_json FROM {table} WHERE id=?", (rid,))
    if not rows:
        return api_error("条目不存在", 404)
    return jsonify({"code": 200, "data": {"type": typ, "detail": json.loads(rows[0]["data_json"])}})


@app.get("/api/v1/cities")
def city_lib_api():
    """城池/关卡坐标查询：q=名称模糊，kind=城池|港口/关卡|州府，坐标/wid 直查。"""
    q = request.args.get("q", "").strip()
    kind = request.args.get("kind", "").strip()
    x = request.args.get("x", "").strip()
    y = request.args.get("y", "").strip()
    where, params = ["1=1"], []
    if x.isdigit() and y.isdigit():
        where.append("(x=? AND y=?)")
        params += [int(x), int(y)]
    elif q:
        if q.isdigit():
            where.append("(name LIKE ? OR wid=? OR (x=? AND y=?))")
            params += [f"%{q}%", int(q), int(q), int(q)]
        else:
            where.append("name LIKE ?")
            params.append(f"%{q}%")
    if kind:
        where.append("kind=?")
        params.append(kind)
    rows = db.query(
        f"SELECT wid, name, x, y, kind FROM city_lib WHERE {' AND '.join(where)} "
        "ORDER BY kind, name LIMIT 500", tuple(params))
    return jsonify({"code": 200, "data": {"rows": rows, "total": len(rows)}})


@app.get("/api/v1/enemy_intel")
def enemy_intel_api():
    """敌将阵容档案：从战报汇总非本盟玩家的常用阵容（武将/红度/等级/战法）。"""
    q = request.args.get("q", "").strip()
    my = db.query("SELECT alliance_name FROM books LIMIT 1")
    mine = my[0]["alliance_name"] if my else ""
    hero_names = json.loads(db.get_setting("hero_names", "") or "{}")
    skill_names = json.loads(db.get_setting("skill_names", "") or "{}")

    players: dict[str, dict] = {}
    rows = db.query("SELECT battle_id, time, raw_json FROM reports")
    from protocol import parse_side
    for r in rows:
        if not r["raw_json"]:
            continue
        try:
            obj = json.loads(r["raw_json"])
        except Exception:
            continue
        for side in ("attack", "defend"):
            try:
                s = parse_side(obj, side)
            except Exception:
                continue
            name, union = s.get("name") or "", s.get("union") or ""
            if not name or union == mine:
                continue
            if q and q not in name and q not in (union or ""):
                if not any(q in str(h.get("hero_id", "")) or
                           q in hero_names.get(str(h.get("hero_id", "")), "")
                           for h in s["heroes"]):
                    continue
            key = tuple(h["hero_id"] for h in s["heroes"])
            if not any(key):
                continue
            p = players.setdefault(name, {"name": name, "union": union, "lineups": {}})
            lp = p["lineups"].get(key)
            if not lp:
                lp = p["lineups"][key] = {
                    "heroes": [{"id": h["hero_id"],
                                "name": hero_names.get(str(h["hero_id"]), str(h["hero_id"])),
                                "red": h["red_stars"], "lv": h["level"],
                                "skills": [skill_names.get(str(k["id"]), str(k["id"]))
                                           for k in h["skills"] if k.get("id")],
                                "troop": h["troop_type"]}
                               for h in s["heroes"]],
                    "count": 0, "last_time": 0}
            lp["count"] += 1
            lp["last_time"] = max(lp["last_time"], r["time"] or 0)

    out = []
    for p in players.values():
        lps = sorted(p["lineups"].values(), key=lambda x: -x["count"])
        out.append({"name": p["name"], "union": p["union"], "lineups": lps})
    out.sort(key=lambda p: -sum(l["count"] for l in p["lineups"]))
    return jsonify({"code": 200, "data": {"players": out[:80], "total": len(out),
                                          "my_alliance": mine}})


@app.get("/api/v1/territory")
def territory_api():
    """领土统计：各盟地块数/边界框/与我盟接壤统计（cmd 262 数据）。"""
    rows = db.query("SELECT wid, union_id, union_name FROM land_claims")
    my = db.query("SELECT alliance_name FROM books LIMIT 1")
    my_name = (my[0]["alliance_name"] if my else "") or ""
    unions: dict = {}
    my_tiles = set()
    for r in rows:
        uid = r["union_id"]
        u = unions.setdefault(uid, {"union_id": uid, "union_name": r["union_name"],
                                    "tiles": 0, "min_x": 10 ** 9, "min_y": 10 ** 9,
                                    "max_x": -1, "max_y": -1})
        u["tiles"] += 1
        x, y = r["wid"] // 10000, r["wid"] % 10000
        u["min_x"], u["max_x"] = min(u["min_x"], x), max(u["max_x"], x)
        u["min_y"], u["max_y"] = min(u["min_y"], y), max(u["max_y"], y)
        if my_name and r["union_name"] == my_name:
            my_tiles.add(r["wid"])
    # 与我盟接壤的敌盟（4 邻接）
    contacts: dict = {}
    for r in rows:
        if r["wid"] in my_tiles or r["union_id"] == 0:
            continue
        x, y = r["wid"] // 10000, r["wid"] % 10000
        for nx, ny in ((x - 1, y), (x + 1, y), (x, y - 1), (x, y + 1)):
            if nx * 10000 + ny in my_tiles:
                key = r["union_name"] or str(r["union_id"])
                contacts[key] = contacts.get(key, 0) + 1
                break
    out = sorted(unions.values(), key=lambda u: -u["tiles"])
    return jsonify({"code": 200, "data": {
        "total_tiles": len(rows), "my_union": my_name,
        "unions": out,
        "contacts": sorted([{"union_name": k, "border_tiles": v}
                            for k, v in contacts.items()],
                           key=lambda c: -c["border_tiles"])}})


@app.get("/api/v1/analytics")
def analytics_api():
    """深度分析：敌方活跃规律/盯防名单/红度普查/敌将胜负/攻城预测/成员活跃度。"""
    now = int(time.time())
    week_ago = now - 7 * 86400
    my = db.query("SELECT alliance_name FROM books LIMIT 1")
    my_name = (my[0]["alliance_name"] if my else "") or ""

    rows = db.query(
        "SELECT battle_id, attack_name, defend_name, attack_union_name, "
        "defend_union_name, result, time, raw_json FROM reports WHERE time > ?",
        (week_ago,))

    def is_enemy(union_name: str) -> bool:
        return bool(union_name) and union_name != my_name

    # 敌方盯防名单 + 出没时段
    watch: dict = {}
    hours = [0] * 24
    for r in rows:
        try:
            hours[datetime.fromtimestamp(r["time"] or 0).hour] += 1
        except Exception:
            pass
        for side in ("attack", "defend"):
            name = r[f"{side}_name"]
            union = r[f"{side}_union_name"] or ""
            if name and is_enemy(union):
                w = watch.setdefault(name, {"name": name, "union": union,
                                            "battles": 0, "wins": 0, "losses": 0,
                                            "draws": 0, "last": 0})
                w["battles"] += 1
                w["last"] = max(w["last"], r["time"] or 0)
                # result: 1=进攻方胜 2=平 3=进攻方负（以进攻方视角）
                enemy_attacker = (side == "attack")
                if r["result"] == 2:
                    w["draws"] += 1
                elif (r["result"] == 1 and enemy_attacker) or (r["result"] == 3 and not enemy_attacker):
                    w["wins"] += 1
                elif r["result"] in (1, 3):
                    w["losses"] += 1
    watchlist = sorted(watch.values(), key=lambda w: -w["battles"])[:20]

    # 红度普查：从回放统计我盟 vs 敌盟武将红度分布
    from protocol import parse_side
    red = {"my": [0] * 6, "enemy": [0] * 6, "my_total": 0, "enemy_total": 0}
    for r in rows:
        raw = r["raw_json"]
        if not raw:
            continue
        try:
            obj = json.loads(raw)
        except Exception:
            continue
        for side_key, side in (("attack", "attack"), ("defend", "defend")):
            try:
                info = parse_side(obj, side)
            except Exception:
                continue
            union = r[f"{side_key}_union_name"] or ""
            bucket = "my" if union == my_name and my_name else "enemy"
            for h in info.get("heroes", []):
                if not h.get("hero_id"):
                    continue
                star = max(0, min(5, int(h.get("red_stars", 0) or 0)))
                red[bucket][star] += 1
                red[bucket + "_total"] += 1

    # 攻城预测：耐久采样 → 下降速率
    forecast = []
    logs = db.query("SELECT wid, durability, at FROM durability_log ORDER BY wid, at")
    by_wid: dict = {}
    for l in logs:
        by_wid.setdefault(l["wid"], []).append((l["at"], l["durability"]))
    city_name = {c["wid"]: c["name"] for c in db.query("SELECT wid, name FROM city_live")}
    for wid, samples in by_wid.items():
        if len(samples) < 2:
            continue
        (t0, d0), (t1, d1) = samples[0], samples[-1]
        if t1 <= t0:
            continue
        rate = (d0 - d1) / ((t1 - t0) / 3600.0)  # 耐久/小时
        if rate > 0 and d1 > 0:
            eta_h = d1 / rate
            forecast.append({"wid": wid, "name": city_name.get(wid, str(wid)),
                             "durability": d1, "rate_per_hour": round(rate, 1),
                             "eta_hours": round(eta_h, 1)})
    forecast.sort(key=lambda f: f["eta_hours"])

    # 成员活跃度异常：近 7 天出战为 0 但势力值高
    member_battles: dict = {}
    for r in rows:
        for side in ("attack", "defend"):
            name = r[f"{side}_name"]
            if name:
                member_battles[name] = member_battles.get(name, 0) + 1
    inactive = []
    for m in db.query("SELECT name, power, wu, contribute_week FROM members"):
        if m["power"] and m["power"] > 30000 and not member_battles.get(m["name"]):
            inactive.append({"name": m["name"], "power": m["power"],
                             "wu": m["wu"], "contribute_week": m["contribute_week"]})
    inactive.sort(key=lambda m: -m["power"])

    return jsonify({"code": 200, "data": {
        "weekly_battles": len(rows), "my_union": my_name,
        "hourly": hours, "watchlist": watchlist,
        "red_census": red, "siege_forecast": forecast[:10],
        "inactive_members": inactive[:15]}})


@app.get("/api/v1/map")
def map_api():
    """态势地图数据：地块归属 + 城池 + 敌方部队（wid=x*10000+y 坐标系）。"""
    tiles = [{"x": r["wid"] // 10000, "y": r["wid"] % 10000,
              "u": r["union_name"] or ""} for r in
             db.query("SELECT wid, union_name FROM land_claims")]
    cities = [{"x": c["wid"] // 10000, "y": c["wid"] % 10000,
               "n": c["name"], "k": c["kind"] or "",
               "u": (c["union_name"] or "") if "union_name" in c else "",
               "r": (c["relation"] or "") if "relation" in c else ""}
              for c in db.query(
                  "SELECT cl.wid, cl.name, cl.kind, ci.union_name, ci.relation "
                  "FROM city_lib cl LEFT JOIN city_live ci ON cl.wid = ci.wid")]
    troops = [{"x": s["wid"] // 10000, "y": s["wid"] % 10000,
               "n": s["name"], "o": s["owner"] or "", "hp": s["hp"], "mhp": s["max_hp"]}
              for s in db.query("SELECT wid, name, owner, hp, max_hp FROM scouts")]
    my = db.query("SELECT alliance_name FROM books LIMIT 1")
    return jsonify({"code": 200, "data": {
        "my_union": (my[0]["alliance_name"] if my else "") or "",
        "tiles": tiles, "cities": cities, "troops": troops}})


@app.get("/api/v1/recon")
def recon_api():
    """战场情报：要塞归属 + 兵力侦察记录。"""
    forts = db.query(
        "SELECT f.*, c.x, c.y FROM forts f LEFT JOIN city_lib c ON 0=1 "
        "ORDER BY f.union_name, f.owner LIMIT 500")
    forts = db.query("SELECT * FROM forts ORDER BY union_name, owner LIMIT 500")
    scouts = db.query(
        "SELECT s.*, s.wid/10000 AS x, s.wid%10000 AS y, c.kind FROM scouts s "
        "LEFT JOIN city_lib c ON s.wid=c.wid ORDER BY s.captured_at DESC LIMIT 200")
    return jsonify({"code": 200, "data": {
        "forts": forts, "forts_total": db.query("SELECT COUNT(*) AS n FROM forts")[0]["n"],
        "scouts": scouts}})


@app.get("/api/v1/city_live")
def city_live_api():
    """城池动态详情：静态坐标 + 实时（所属盟/盟主/首占/双排行，点开城池自动采集）。"""
    wid = int(request.args.get("wid", 0) or 0)
    name = request.args.get("name", "").strip()
    if not wid and not name:
        return api_error("缺少 wid 或 name")
    if wid:
        live = db.query("SELECT * FROM city_live WHERE wid=?", (wid,))
    else:
        live = db.query(
            "SELECT * FROM city_live WHERE name=? ORDER BY captured_at DESC LIMIT 1",
            (name,))
    static = None
    if live:
        static = db.query(
            "SELECT wid, name, x, y, kind FROM city_lib WHERE wid=?", (live[0]["wid"],))
    elif wid:
        static = db.query(
            "SELECT wid, name, x, y, kind FROM city_lib WHERE wid=?", (wid,))
    elif name:
        static = db.query(
            "SELECT wid, name, x, y, kind FROM city_lib WHERE name=? LIMIT 1", (name,))
    row = dict(live[0]) if live else {}
    for k in ("kill_rank", "siege_rank"):
        if row.get(k):
            try:
                row[k] = json.loads(row[k])
            except Exception:
                row[k] = []
    # 关系：以同盟外交表为准（0=中立 1=友好 2=敌对），相对本盟
    row["relation"] = ""
    if row.get("union_id"):
        my = db.query(
            "SELECT relationship FROM union_diplomacy WHERE target_union_id=? "
            "ORDER BY updated_at DESC LIMIT 1", (row["union_id"],))
        if my:
            row["relation"] = {0: "中立", 1: "友好", 2: "敌对"}.get(
                my[0]["relationship"], "")
    if row.get("raw_json"):
        try:
            row["raw"] = json.loads(row["raw_json"])
        except Exception:
            pass
        row.pop("raw_json", None)
    return jsonify({"code": 200, "data": {
        "live": row,
        "static": (dict(static[0]) if static else None),
        "has_live": bool(live),
    }})


@app.get("/api/v1/report_detail")
def report_detail():
    """战报详情：武将统计 + 战法统计（需采集端已抓取该战的 6231 回放串）。"""
    from protocol import parse_battle_detail, parse_replay_summary
    bid = int(request.args.get("battle_id", 0) or 0)
    if not bid:
        return api_error("缺少 battle_id")
    det = db.query("SELECT * FROM battle_details WHERE battle_id=?", (bid,))
    rep = db.query("SELECT raw_json FROM reports WHERE battle_id=?", (bid,))
    out: dict = {"battle_id": bid, "has_replay": bool(det), "has_static": bool(rep)}
    if det:
        out["stats"] = parse_replay_summary(det[0]["report_str"])
        out["full_replay"] = bool(det[0]["full"])
    if rep and rep[0]["raw_json"]:
        try:
            out["static"] = parse_battle_detail(json.loads(rep[0]["raw_json"]))
        except json.JSONDecodeError:
            pass
    # 战果结算：胜负（相对本盟）+ 士气/武勋/经验/贡献（6231 观众结算）
    if rep and rep[0]["raw_json"]:
        try:
            raw = json.loads(rep[0]["raw_json"])
            result = raw.get("result", 0)
            atk_u, def_u = raw.get("attack_union_name", ""), raw.get("defend_union_name", "")
            my = db.query("SELECT alliance_name FROM books LIMIT 1")
            mine = my[0]["alliance_name"] if my else ""
            atk_win = result == 1
            draw = result == 2
            i_am_attacker = bool(mine) and atk_u == mine
            i_win = (i_am_attacker and atk_win) or ((not i_am_attacker) and not atk_win and not draw)
            out["outcome"] = {
                "label": "平局" if draw else ("我方胜利" if i_win else "我方失败"),
                "morale": 0 if draw else (1 if i_win else -1),
                "win": i_win if not draw else None,
            }
        except Exception:
            pass
    if det:
        from protocol import parse_viewer_rewards
        out["rewards"] = parse_viewer_rewards(det[0]["report_str"])
        out["rewards"]["union_exp_label"] = "同盟经验"
        if out.get("outcome"):
            out["rewards"]["morale"] = out["outcome"]["morale"]
    names_raw = db.get_setting("hero_names", "")
    out["hero_names"] = json.loads(names_raw) if names_raw else {}
    for k in ("skill_names", "gear_names", "army_names", "gear_feature_names",
              "hero_policies", "hero_icons"):
        raw = db.get_setting(k, "")
        out[k] = json.loads(raw) if raw else {}
    return jsonify({"code": 200, "data": out})


@app.get("/api/v1/members")
def members_list():
    rows = db.query("SELECT * FROM members ORDER BY wu DESC")
    for r in rows:
        r.pop("raw_json", None)
    return jsonify({"code": 200, "data": {"rows": rows}})


@app.get("/api/v1/rules")
def rules_get():
    cfg = rules_engine.load_rules(db)
    return jsonify({"code": 200, "data": {"rules": cfg, "labels": rules_engine.metric_labels()}})


@app.put("/api/v1/rules")
def rules_put():
    if not check_token():
        return api_error("令牌错误", 401)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return api_error("请求体必须是 JSON 对象")
    cfg = rules_engine.save_rules(db, payload)
    return jsonify({"code": 200, "data": {"rules": cfg}})


# ---------------------------------------------------------------- 导出

def _csv_response(rows: list[dict], headers: list[tuple[str, str]], filename: str):
    """headers: [(csv表头, dict字段)]；UTF-8 BOM 便于 Excel 直接打开。"""
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow([h for h, _ in headers])
    for r in rows:
        w.writerow([r.get(f, "") for _, f in headers])
    data = ("\ufeff" + buf.getvalue()).encode("utf-8")
    return send_file(io.BytesIO(data), mimetype="text/csv",
                     as_attachment=True, download_name=filename)


@app.get("/api/v1/export/leaderboard.csv")
def export_leaderboard():
    period = request.args.get("period", "season")
    cfg = rules_engine.load_rules(db)
    rows = rules_engine.compute_leaderboard(db, cfg, period)
    for i, r in enumerate(rows, 1):
        r["rank"] = i
    return _csv_response(rows, [
        ("排名", "rank"), ("玩家", "name"), ("分组", "group"), ("势力", "power"),
        ("军功", "score"), ("武勋", "wuxun"), ("杀敌", "kills"), ("出战", "battles"),
        ("攻城", "siege"), ("拆迁", "demolish"), ("考勤", "attendance"),
    ], f"军功排行_{period}_{datetime.now():%Y%m%d}.csv")


@app.get("/api/v1/export/reports.csv")
def export_reports():
    name = request.args.get("name", "")
    where, params = ["1=1"], []
    if name:
        where.append("(attack_name = ? OR defend_name = ?)")
        params += [name, name]
    rows = db.query(
        f"""SELECT battle_id, time, wid_name, garrison, result,
                   attack_name, attack_union_name, attacker_gongxun, attacker_xwc,
                   defend_name, defend_union_name, defender_gongxun, defender_xwc
            FROM reports WHERE {' AND '.join(where)} ORDER BY time DESC""",
        tuple(params))
    for r in rows:
        r["time_text"] = datetime.fromtimestamp(r["time"]).strftime("%Y-%m-%d %H:%M")
    return _csv_response(rows, [
        ("战报ID", "battle_id"), ("时间", "time_text"), ("地点", "wid_name"),
        ("类型", "garrison"), ("结果", "result"),
        ("进攻方", "attack_name"), ("进攻同盟", "attack_union_name"),
        ("进攻武勋", "attacker_gongxun"), ("进攻杀敌", "attacker_xwc"),
        ("防守方", "defend_name"), ("防守同盟", "defend_union_name"),
        ("防守武勋", "defender_gongxun"), ("防守杀敌", "defender_xwc"),
    ], f"战报明细_{datetime.now():%Y%m%d}.csv")


# ---------------------------------------------------------------- 面板

@app.get("/")
def index():
    return send_from_directory(app.template_folder, "index.html")


def main() -> None:
    global db, TOKEN
    ap = argparse.ArgumentParser()
    cfg = load_config()
    ap.add_argument("--host", default=cfg["host"])
    ap.add_argument("--port", type=int, default=cfg["port"])
    ap.add_argument("--token", default=cfg["token"])
    ap.add_argument("--db", default=cfg["db"])
    args = ap.parse_args()

    db = Database(args.db)
    TOKEN = args.token
    # 已校准的武将 ID -> 名称（可继续在 settings.hero_names 里补充）
    if not db.get_setting("hero_names"):
        db.set_setting("hero_names", json.dumps({
            "102003": "太史慈", "100707": "卫瓘", "100035": "吕蒙",
            "100769": "典韦", "100029": "张春华", "100683": "曹彰",
        }, ensure_ascii=False))
    # ---- 自动备份：启动时 + 每日一次，保留最近 7 份 ----
    import glob as _glob
    import threading as _threading
    backup_dir = os.path.join(os.path.dirname(os.path.abspath(args.db)), "backups")

    def _do_backup() -> None:
        try:
            stamp = time.strftime("%Y%m%d-%H%M%S")
            db.backup(os.path.join(backup_dir, f"jungong-{stamp}.db"))
            olds = sorted(_glob.glob(os.path.join(backup_dir, "jungong-*.db")))
            for f in olds[:-7]:
                try:
                    os.remove(f)
                except OSError:
                    pass
            print(f"[军功服务器] 数据库备份完成 -> data/backups/jungong-{stamp}.db")
        except Exception as e:  # 备份失败不影响服务
            print(f"[军功服务器] 备份失败: {e}")

    def _backup_loop() -> None:
        while True:
            _do_backup()
            time.sleep(24 * 3600)

    _threading.Thread(target=_backup_loop, daemon=True).start()

    # ---- 日志：控制台 + 文件轮转（data/server.log） ----
    import logging as _logging
    from logging.handlers import RotatingFileHandler as _RFH
    _fh = _RFH(os.path.join(os.path.dirname(os.path.abspath(args.db)), "server.log"),
               maxBytes=2 * 1024 * 1024, backupCount=3, encoding="utf-8")
    _fh.setFormatter(_logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    _logging.getLogger().addHandler(_fh)
    _logging.getLogger().setLevel(_logging.INFO)
    _logging.getLogger("werkzeug").setLevel(_logging.INFO)

    print(f"[军功服务器] http://{args.host}:{args.port}  数据库: {args.db}")
    print(f"[军功服务器] 上报令牌: {TOKEN}")
    try:
        from waitress import serve as _wserve
        print("[军功服务器] 运行模式: waitress（生产级）")
        _wserve(app, host=args.host, port=args.port, threads=8)
    except ImportError:
        print("[军功服务器] 运行模式: Flask dev（建议 pip install waitress）")
        app.run(host=args.host, port=args.port, threaded=True)


if __name__ == "__main__":
    main()
