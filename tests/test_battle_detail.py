# -*- coding: utf-8 -*-
"""战报详情解析回归测试 —— 使用真实校准数据（battle 5423080，与游戏界面逐位核对过）。"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from protocol import parse_battle_detail, parse_replay_summary  # noqa: E402

# 真实 brief_report 汇总段（截取自 battle 5423080 实测数据）
BRIEF = (
    "3r0,0#0e1,102003#3r1,484568#0e2,100707#3r2,316745#0e3,100035#3r3,326910#"
    "0e4,100769#3r4,117551#0e5,100029#3r5,221846#0e6,100683#3r6,25247#3r7,0#"
    "5p1,41,9200,200706,10,200233,10,200839,10,3106,3104,,400114,6,400115,6,400112,1,0#"
    "5p2,40,8700,200989,10,200220,10,200248,10,3207,3202,,400043,6,400044,6,400045,1,0#"
    "5p3,40,8700,200648,10,200204,10,200198,10,3106,3104,,400055,8,400056,4,400057,1,0#"
    "5p4,40,9000,200993,10,200215,7,200643,7,3202,3207,,400001,5,0,0,0,0,0#"
    "5p5,40,9000,200029,10,200687,7,200248,7,3104,3105,,400052,1,0,0,0,0,0#"
    "5p6,43,9200,200957,10,200280,7,200814,7,3307,3306,,400001,1,0,0,0,0,0#"
    "681,3866,3057#6p1,3057#6t1,4493,8644,11,0#"
    "4b1,[[11,4493],[200706,6,[1,5752],[]],[200233,1,[],[]],[200839,4,[1,2892],[]]]#"
    "682,124,4623#6p2,4623#6t2,1234,0,116,0#"
    "4b2,[[8,1234],[200989,52,[],[]],[200220,1,[],[]],[200248,63,[],[]]]#"
    "683,3234,3306#6p3,3306#6t3,3171,2299,3,0#"
    "4b3,[[8,3171],[200648,1,[3,2299],[]],[200204,1,[],[]],[200198,1,[],[]]]#"
    "684,0,4260#6p4,4260#6t4,0,15,36,0#"
    "4b4,[[0,0],[200993,22,[4,15],[]],[200215,13,[],[]],[200643,1,[],[]]]#"
    "685,4371,2473#6p5,2473#6t5,2265,0,50,0#"
    "4b5,[[8,2265],[200029,6,[],[]],[200687,14,[],[]],[200248,30,[],[]]]#"
    "686,2988,3847#6p6,3847#6t6,1449,15647,26,0#"
    "4b6,[[5,1449],[200957,3,[1,10964],[]],[200280,19,[],[]],[200814,4,[1,4683],[]]]"
)

# 游戏界面实测数字（6 名武将）
UI = {
    1: (4493, 8644, 11, 0, 5334, 3057, 3057),
    2: (1234, 0, 116, 0, 8576, 4623, 4623),
    3: (3171, 2299, 3, 0, 5466, 3306, 3306),
    4: (0, 15, 36, 0, 9000, 4260, 4260),
    5: (2265, 0, 50, 0, 4629, 2473, 2473),
    6: (1449, 15647, 26, 0, 6212, 3847, 3847),
}


class TestReplaySummary(unittest.TestCase):
    def setUp(self):
        self.units = {u["unit"]: u for u in parse_replay_summary(BRIEF)["units"]}

    def test_all_fields_match_game_ui(self):
        """7 项字段 × 6 名武将与游戏界面逐位一致。"""
        for n, exp in UI.items():
            u = self.units[n]
            got = (u["normal_damage"], u["skill_damage"], u["skill_casts"],
                   u["rescue"], u["loss"], u["wounded_this_battle"], u["wounded_total"])
            self.assertEqual(got, exp, f"unit{n} 与界面不一致")

    def test_hero_ids_and_levels(self):
        self.assertEqual(self.units[1]["hero_id"], 102003)
        self.assertEqual(self.units[6]["hero_id"], 100683)
        self.assertEqual(self.units[6]["level"], 43)
        self.assertEqual(self.units[1]["troops_init"], 9200)

    def test_skill_stats(self):
        """战法统计：太史慈 3 战法，杀伤 5752/0/2892。"""
        skills = self.units[1]["skill_stats"]
        self.assertEqual([s["skill_id"] for s in skills], [200706, 200233, 200839])
        self.assertEqual([s["casts"] for s in skills], [6, 1, 4])
        self.assertEqual([s["damage"] for s in skills], [5752, 0, 2892])
        self.assertEqual(sum(s["damage"] for s in skills), self.units[1]["skill_damage"])


class TestBattleDetail(unittest.TestCase):
    def test_static_parse(self):
        obj = {
            "battle_id": 1, "time": 2, "wid_name": "皋狼要塞", "result": 1,
            "attack_name": "甲", "attack_union_name": "盟A", "attack_hp": 26300,
            "attack_base_heroid": 100479, "attack_base_level": 41,
            "attack_all_hero_info": "100479,41,8500,8500,0;100015,41,9300,9300,0;100030,41,8500,8500,0",
            "attack_advance": "0,0,0,0,0,0;0,1,1,0,0,0;4,1,1,0,0,0",
            "attack_hero_type": "0,11,11,31,",
            "attacker_gear_info": "0,0,0;1003,10,20403;1096,10,80702",
            "all_skill_info": "1,200012,10,200647,10;2,200015,10,200228,10;3,200030,10,200687,10",
            "defend_name": "乙", "defend_union_name": "盟B", "defend_hp": 16244,
            "defend_base_heroid": 102001, "defend_base_level": 40,
            "defend_all_hero_info": "102001,40,5755,0,2698;100526,40,4316,0,1882;100631,40,6173,3854,1143",
            "defend_advance": "0,1,1,0,0,0;0,1,1,0,0,0;2,1,1,0,0,0",
            "defend_hero_type": "3,1,22,0,",
            "defender_gear_info": "1029,3,40104;1048,0,30301;1087,10,60104",
        }
        d = parse_battle_detail(obj)
        a, f = d["attack"], d["defend"]
        self.assertEqual(a["heroes"][2]["red_stars"], 4)          # 红度
        self.assertEqual(a["heroes"][1]["gear"]["id"], 1003)       # 宝物
        self.assertEqual(a["heroes"][1]["skills"][1]["id"], 200228)  # 战法
        self.assertEqual(f["heroes"][2]["troops_left"], 3854)      # 剩余兵力
        self.assertEqual(f["heroes"][0]["wounded"], 2698)          # 伤兵
        self.assertEqual(a["total_troops"], 26300)


if __name__ == "__main__":
    unittest.main()
