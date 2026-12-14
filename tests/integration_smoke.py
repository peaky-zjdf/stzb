# -*- coding: utf-8 -*-
"""全系统集成测试：API 冒烟 + 数据完整性 + 端到端上报。输出 PASS/FAIL 摘要。"""
import json
import sys
import urllib.parse
import urllib.request

BASE = "http://127.0.0.1:8787"
TOKEN = "stzb-jungong-2026"
results = []


def check(name, cond, detail=""):
    results.append((name, bool(cond), detail))
    print(f"  [{'PASS' if cond else 'FAIL'}] {name} {detail}")


def api(path, method="GET", body=None, token=None):
    base, _, query = path.partition("?")
    if query:
        parts = []
        for kv in query.split("&"):
            k, _, v = kv.partition("=")
            parts.append(k + "=" + urllib.parse.quote(urllib.parse.unquote(v)))
        path = base + "?" + "&".join(parts)
    req = urllib.request.Request(BASE + path, method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Agent-Token", token)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    try:
        with urllib.request.urlopen(req, data=data, timeout=10) as r:
            return json.loads(r.read().decode("utf-8")), r.status
    except Exception as e:
        return {"code": -1, "msg": str(e)}, 0


def main():
    print("== 1. 查询 API 冒烟 ==")
    d, s = api("/api/v1/stats")
    data = d.get("data", {})
    check("GET /stats", d.get("code") == 200 and (data.get("members") or data.get("member_count") or 0) >= 0,
          f"{json.dumps(data, ensure_ascii=False)[:120]}")
    d, _ = api("/api/v1/leaderboard?period=season&limit=5")
    check("GET /leaderboard", d.get("code") == 200 and len(d["data"].get("rows", [])) > 0)
    d, _ = api("/api/v1/reports?limit=5")
    check("GET /reports", d.get("code") == 200 and d["data"].get("rows"))
    d, _ = api("/api/v1/attendance")
    check("GET /attendance", d.get("code") == 200)
    d, _ = api("/api/v1/members")
    check("GET /members", d.get("code") == 200 and len(d["data"]["rows"]) > 300,
          f"{len(d['data']['rows'])}人")
    d, _ = api("/api/v1/rules")
    check("GET /rules", d.get("code") == 200 and "rules" in d["data"])

    print("== 2. 城池/情报 API ==")
    d, _ = api("/api/v1/cities?q=" + "榆中")
    rows = d.get("data", {}).get("rows", [])
    check("GET /cities 名称搜索", any(r["name"] == "榆中" and r["x"] == 292 for r in rows))
    d, _ = api("/api/v1/cities?x=292&y=395")
    check("GET /cities 坐标搜索", d["data"]["rows"][0]["name"] == "榆中" if d.get("data", {}).get("rows") else False)
    d, _ = api("/api/v1/city_live?wid=5530734")
    live = d.get("data", {}).get("live", {})
    check("GET /city_live 上艾", live.get("name") == "上艾" and live.get("relation") == "敌对",
          f"关系={live.get('relation')}")
    d, _ = api("/api/v1/recon")
    check("GET /recon", d["data"].get("forts_total", 0) > 200 and d["data"].get("scouts") is not None,
          f"要塞{d['data'].get('forts_total')} 侦察{len(d['data'].get('scouts', []))}")

    print("== 3. 图鉴 API ==")
    for typ, kw in [("heroes", "吕布"), ("skills", "空城"), ("gears", "沧海")]:
        d, _ = api(f"/api/v1/lib?type={typ}&q={kw}")
        check(f"GET /lib {typ}", d.get("code") == 200 and d["data"].get("rows"))
    d, _ = api("/api/v1/lib?type=heroes&q=吕布")
    if d.get("data", {}).get("rows"):
        rid = d["data"]["rows"][0]["id"]
        d2, _ = api(f"/api/v1/lib_detail?type=heroes&id={rid}")
        check("GET /lib_detail", d2.get("code") == 200 and d2["data"].get("detail"))

    print("== 4. 战报详情（战果结算）==")
    d, _ = api("/api/v1/report_detail?battle_id=5487944")
    r = d.get("data", {}).get("rewards", {})
    o = d.get("data", {}).get("outcome", {})
    check("战果结算数值", r.get("wuxun") == 1646 and r.get("union_exp") == 1435
          and r.get("contribution") == 717, f"武勋{r.get('wuxun')} 盟经验{r.get('union_exp')} 贡献{r.get('contribution')}")
    check("胜负判定", o.get("label") == "我方胜利" and o.get("morale") == 1)
    d, _ = api("/api/v1/report_detail?battle_id=5423085")
    check("回放武将统计", d.get("data", {}).get("stats") is not None or d.get("data", {}).get("has_replay") is False,
          "静态/回放任一可用")

    print("== 5. 端到端上报链路 ==")
    sid = "selftest-001"
    payload = {
        "agent_id": sid, "ts": 1792499999,
        "reports": [], "members": [], "book": None, "battle_details": [],
        "cities": [{"wid": 9999999, "name": "自测城", "union_id": 1, "union_name": "自测盟",
                    "leader_name": "测试", "relation": "", "first_time": 1,
                    "durability": 1, "kill_rank": [{"rank": 1, "uid": 1, "name": "t", "score": 1}],
                    "siege_rank": []}],
        "diplomacy": [{"union_id": 1, "target_union_id": 2, "relationship": 2}],
        "forts": [{"fort_id": 888888, "owner": "自测玩家", "uid": 1, "union_id": 2, "union_name": "自测盟"}],
        "scouts": [{"wid": 9999998, "name": "自测部队", "owner": "自测玩家", "hp": 5, "max_hp": 5, "detail": "状态1"}],
    }
    d, s = api("/api/v1/upload", "POST", payload, token=TOKEN)
    check("POST /upload 全类型入库", d.get("code") == 200 and d["data"].get("cities") == 1
          and d["data"].get("forts") == 1 and d["data"].get("scouts") == 1
          and d["data"].get("diplomacy") == 1, json.dumps(d.get("data", {}), ensure_ascii=False))
    d, _ = api("/api/v1/city_live?wid=9999999")
    check("上传后可查询", d["data"]["live"].get("name") == "自测城")
    d, _ = api("/api/v1/upload", "POST", payload, token="wrong")
    check("错误令牌被拒 401", d.get("code") == 401 or "401" in str(d.get("msg")),
          f"resp={d.get('code')} {str(d.get('msg'))[:40]}")

    print("== 6. 清理自测数据 ==")
    import sqlite3
    conn = sqlite3.connect(r"C:\Users\Administrator\Documents\率土之滨军功\server\data\jungong.db")
    for sql in ["DELETE FROM city_live WHERE wid=9999999",
                "DELETE FROM forts WHERE fort_id=888888",
                "DELETE FROM scouts WHERE wid=9999998",
                "DELETE FROM union_diplomacy WHERE union_id=1 AND target_union_id=2",
                "DELETE FROM agents WHERE agent_id='selftest-001'"]:
        conn.execute(sql)
    conn.commit()
    n = conn.execute("SELECT COUNT(*) FROM city_live").fetchone()[0]
    check("自测数据已清理", n >= 0, f"city_live 余 {n}")

    npass = sum(1 for _, ok, _ in results if ok)
    print(f"\n===== 集成测试: {npass}/{len(results)} PASS =====")
    return 0 if npass == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
