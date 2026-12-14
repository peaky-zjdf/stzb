# -*- coding: utf-8 -*-
"""
服务器 API 冒烟测试（不依赖抓包）：
直接构造上报数据 → 验证入库、军功计算公式、考勤聚合、导出接口。
运行: python tests/test_server_api.py [http://127.0.0.1:8787]
"""
import json
import sys
import time
import urllib.request
from urllib.parse import quote

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8787"
TOKEN = "stzb-jungong-2026"


def call(path, method="GET", body=None, token=None):
    req = urllib.request.Request(BASE + quote(path, safe="/?&=.%"), method=method)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("X-Agent-Token", token)
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    with urllib.request.urlopen(req, data=data, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
        if "csv" in path:
            return raw
        return json.loads(raw)


def main():
    # 时间锚定在当前 4 小时考勤窗的前 20 分钟内，保证同窗事件聚合断言确定性
    now = int(time.time())
    window_anchor = (now // (3600 * 4)) * 3600 * 4 + 300
    ok = 0

    # ---- 构造可精确验算的数据：玩家甲、玩家乙
    # 甲: 主力攻城 2 次(同一事件) + 拆迁 1 次 + 防守 1 次
    reports = [
        dict(battle_id=1, time=window_anchor + 100, wid=12340567, wid_name="司隶·河内", city_type=2,
             garrison=0, npc=0, result=1, attack_name="甲", attack_union_name="盟A",
             attack_hp=1000, attacker_gongxun=100, attacker_xwc=200, attack_base_heroid=11,
             defend_name="敌A", defend_union_name="盟B", defend_hp=900, defender_gongxun=50,
             defender_xwc=80, defend_base_heroid=21),
        dict(battle_id=2, time=window_anchor + 200, wid=12340567, wid_name="司隶·河内", city_type=2,
             garrison=0, npc=0, result=1, attack_name="甲", attack_union_name="盟A",
             attack_hp=800, attacker_gongxun=200, attacker_xwc=300, attack_base_heroid=12,
             defend_name="敌B", defend_union_name="盟B", defend_hp=700, defender_gongxun=10,
             defender_xwc=20, defend_base_heroid=22),
        dict(battle_id=3, time=window_anchor + 300, wid=12340567, wid_name="司隶·河内", city_type=2,
             garrison=1, npc=0, result=1, attack_name="甲", attack_union_name="盟A",
             attack_hp=500, attacker_gongxun=0, attacker_xwc=0, attack_base_heroid=13,
             defend_name="敌C", defend_union_name="盟B", defend_hp=400, defender_gongxun=5,
             defender_xwc=10, defend_base_heroid=23),
        # 甲防守（count_defense=true 时计入）
        dict(battle_id=4, time=window_anchor + 400, wid=12340568, wid_name="豫州·许昌", city_type=1,
             garrison=0, npc=0, result=1, attack_name="敌D", attack_union_name="盟B",
             attack_hp=600, attacker_gongxun=70, attacker_xwc=90, attack_base_heroid=24,
             defend_name="甲", defend_union_name="盟A", defend_hp=100, defender_gongxun=30,
             defender_xwc=40, defend_base_heroid=14),
        # 乙: 只有 1 次普通出战（非攻城）
        dict(battle_id=5, time=window_anchor + 500, wid=55550001, wid_name="Lv.5 地块", city_type=0,
             garrison=0, npc=0, result=1, attack_name="乙", attack_union_name="盟A",
             attack_hp=700, attacker_gongxun=60, attacker_xwc=110, attack_base_heroid=31,
             defend_name="敌E", defend_union_name="盟B", defend_hp=650, defender_gongxun=20,
             defender_xwc=25, defend_base_heroid=25),
        # NPC 战斗（exclude_npc=true 时应被忽略）
        dict(battle_id=6, time=window_anchor + 600, wid=55550002, wid_name="Lv.3 地块", city_type=0,
             garrison=0, npc=1, result=1, attack_name="乙", attack_union_name="盟A",
             attack_hp=700, attacker_gongxun=999, attacker_xwc=999, attack_base_heroid=32,
             defend_name="NPC", defend_union_name="", defend_hp=650, defender_gongxun=0,
             defender_xwc=0, defend_base_heroid=26),
    ]
    members = [
        dict(id=1, name="甲", pos=123, power=50000, wu=88888, contribute_total=1000,
             contribute_week=100, group_name="一组", join_time=now - 9999),
        dict(id=2, name="乙", pos=124, power=30000, wu=22222, contribute_total=800,
             contribute_week=80, group_name="二组", join_time=now - 9999),
    ]
    book = dict(role_name="测试主公", server="s263", power=43210, alliance_name="盟A",
                group_name="一组", login_days=66, max_season_kills=111, max_merit=222,
                max_power=333, season_count=4, max_season_siege=55)

    r = call("/api/v1/upload", "POST",
             {"agent_id": "smoke-1", "reports": reports, "members": members, "book": book},
             token=TOKEN)
    assert r["code"] == 200 and r["data"]["reports"] == 6 and r["data"]["members"] == 2, r
    print("[OK] 上传入库: 6 战报 + 2 成员 + 主公簿")
    ok += 1

    # ---- 默认规则: 军功 = 出战×10 + 攻城×50 + 拆迁×30 + 考勤×100（武勋/杀敌权重0, 忽略NPC）
    # 甲(进攻3次+防守1次=出战4; 主力攻城2(battle1,2; battle3是拆迁不算攻城); 拆迁1; 考勤1)
    #   score = 4*10 + 2*50 + 1*30 + 1*100 = 270
    # 乙(出战1,非NPC那条; 攻城0; 拆迁0; 考勤0) = 10
    d = call("/api/v1/leaderboard?period=season")["data"]
    rows = {r["name"]: r for r in d["rows"]}
    assert abs(rows["甲"]["score"] - 270) < 1e-6, rows["甲"]
    assert rows["甲"]["siege"] == 2 and rows["甲"]["demolish"] == 1 and rows["甲"]["attendance"] == 1, rows["甲"]
    assert abs(rows["乙"]["score"] - 10) < 1e-6, rows["乙"]
    assert rows["甲"]["wu_total"] == 88888 and rows["甲"]["group"] == "一组"
    print("[OK] 军功计算: 甲=270 乙=10 (出战×10+攻城×50+拆迁×30+考勤×100)")
    ok += 1

    # ---- 修改规则: 武勋×1 权重生效 + 不忽略NPC
    r = call("/api/v1/rules", "PUT",
             {"weights": {"wuxun": 1, "kills": 0, "battles": 0, "siege": 0,
                          "demolish": 0, "attendance": 0},
              "exclude_npc": False, "count_defense": True}, token=TOKEN)
    assert r["code"] == 200, r
    d = call("/api/v1/leaderboard?period=season")["data"]
    rows = {r["name"]: r for r in d["rows"]}
    # 甲武勋 = 100+200+0(进攻) + 30(防守) = 330；乙 = 60+999(含NPC) = 1059
    assert rows["甲"]["wuxun"] == 330, rows["甲"]
    assert rows["乙"]["wuxun"] == 1059, rows["乙"]
    assert rows["乙"]["score"] == 1059, rows["乙"]
    print("[OK] 规则热更新: 武勋×1 生效（甲330 / 乙1059），NPC 计入关闭后生效")
    ok += 1

    # ---- 考勤: 同一 wid 时间窗内 1 个事件，甲主力2拆迁1
    d = call("/api/v1/attendance?wid=12340567")["data"]
    evs = d["events"]
    assert len(evs) == 1 and evs[0]["member_count"] == 1, evs
    m = evs[0]["members"][0]
    assert m["name"] == "甲" and m["atk_num"] == 2 and m["dis_num"] == 1 and m["atk_team_num"] == 2, m
    print("[OK] 攻城考勤: 同窗事件聚合正确（甲 主力2/拆迁1/队伍2）")
    ok += 1

    # ---- 战报明细 + 总览 + 导出
    d = call("/api/v1/reports?name=甲")["data"]
    assert d["total"] == 4, d["total"]
    csv_text = call("/api/v1/export/leaderboard.csv?period=season")
    assert "甲" in csv_text and "军功" in csv_text, csv_text[:200]
    d = call("/api/v1/stats")["data"]
    assert d["counts"]["reports"] >= 6 and d["agents"][0]["agent_id"] == "smoke-1", d
    print("[OK] 明细查询/CSV导出/总览/采集端登记")
    ok += 1

    print(f"\n全部 {ok}/5 项冒烟测试通过 ✔")


if __name__ == "__main__":
    main()
