# -*- coding: utf-8 -*-
"""protocol.py 单元测试 —— 运行: python -m unittest discover tests -v"""
import json
import os
import sys
import unittest
import zlib

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from protocol import (
    CMD_BOOK, CMD_REPORT, CMD_TEAM_USER, Frame, ProtocolError, StreamReassembler,
    build_frame, decode_type5, handle_frame, parse_book, parse_frame,
    parse_member, parse_report, parse_zlib, XOR_KEY,
)


def make_member(i: int) -> list:
    """构造 31+ 元素的同盟成员数组。"""
    row = [""] * 31
    row[0] = 1000 + i
    row[1] = f"玩家{i}"
    row[2] = 50000 + i * 100
    row[6] = 233 + i          # 坐标(int)
    row[7] = 800 + i          # 周贡献
    row[8] = 12345 + i        # 势力
    row[10] = 99999 + i * 10  # 武勋
    row[13] = "一组" if i % 2 else ""
    row[30] = 1730000000 + i
    return row


def make_report(bid: int, **kw) -> dict:
    base = {
        "battle_id": bid, "time": 1735710000 + bid, "wid": 12340567, "wid_name": "Lv.5 城池",
        "city_type": 2, "garrison": 0, "npc": 0, "fight_type": 1, "result": 1,
        "attack_name": "玩家1", "attack_role_id": "r1", "attack_union_name": "盟A",
        "attack_hp": 10000, "attacker_gongxun": 1234, "attacker_xwc": 5678,
        "attack_base_heroid": 1001, "attack_idu": "u1",
        "defend_name": "敌对1", "defend_role_id": "r9", "defend_union_name": "盟B",
        "defend_hp": 8000, "defender_gongxun": 321, "defender_xwc": 1111,
        "defend_base_heroid": 2001, "defend_idu": "u2",
    }
    base.update(kw)
    return base


def make_book(name="测试主公"):
    return [None, {
        "log": {"role_name": name, "liked": 3},
        "server": ["s263", "xxx"],
        "personal": [0] * 42,
        "union": [0, "", 555, "盟A", "一组"],
        "history": [120, 300000, 250000, 99999, 5, 12000, [88888, "吕布", 1001], 300],
        "zanAndvistor": [42, 7, []],
        "city_card": ['["1.2.3.4","code","上海"]'],
    }]


class TestFrame(unittest.TestCase):
    def test_roundtrip_zlib(self):
        data = [{"a": 1, "中文": "值"}]
        buf = build_frame(CMD_REPORT, data)
        f = parse_frame(buf)
        self.assertEqual(f.cmd_id, CMD_REPORT)
        self.assertEqual(f.type, 3)
        self.assertEqual(f.payload[:2], b"\x78\x9c")
        j = json.loads(parse_zlib(f.payload))
        self.assertEqual(j, data)

    def test_roundtrip_xor(self):
        data = {"k": "v测试"}
        buf = build_frame(CMD_BOOK, data, dtype=5)
        f = parse_frame(buf)
        self.assertEqual(f.type, 5)
        s = decode_type5(f.raw[12:])
        self.assertEqual(json.loads(s), data)

    def test_xor_matches_reference(self):
        # 与 stzbHelper DecodeType5 等价性: 逐字节 XOR 152
        enc = bytes([5]) + bytes(b ^ XOR_KEY for b in "hello率土".encode("utf-8"))
        self.assertEqual(decode_type5(enc), "hello率土")

    def test_bad_length_raises(self):
        buf = bytearray(build_frame(CMD_REPORT, [1]))
        buf[0] = 0xFF
        with self.assertRaises(ProtocolError):
            parse_frame(bytes(buf))

    def test_short_frame_none(self):
        self.assertIsNone(parse_frame(b"\x00\x00"))


class TestReassembler(unittest.TestCase):
    def test_split_across_packets(self):
        payload = [[make_report(i)] for i in range(3)]
        frame = build_frame(CMD_REPORT, payload)
        r = StreamReassembler()
        out = []
        # 切成 7 字节的小片喂入（模拟大包分片）
        for i in range(0, len(frame), 7):
            out.extend(r.feed(("1.1.1.1", 8001, "2.2.2.2", 5555), frame[i:i + 7]))
        self.assertEqual(len(out), 1)
        self.assertEqual(out[0], frame)

    def test_multiple_frames_one_segment(self):
        f1 = build_frame(CMD_TEAM_USER, [make_member(1)])
        f2 = build_frame(CMD_TEAM_USER, [make_member(2)])
        r = StreamReassembler()
        out = list(r.feed(("a", 1, "b", 2), f1 + f2))
        self.assertEqual(out, [f1, f2])

    def test_streams_isolated(self):
        f1 = build_frame(CMD_TEAM_USER, [make_member(1)])
        r = StreamReassembler()
        out1 = list(r.feed(("a", 1, "b", 2), f1[:10]))
        out2 = list(r.feed(("c", 3, "d", 4), f1))  # 另一条流
        out1 += list(r.feed(("a", 1, "b", 2), f1[10:]))
        self.assertEqual(out2, [f1])
        self.assertEqual(out1, [f1])


class TestMapping(unittest.TestCase):
    def test_member_mapping(self):
        m = parse_member(make_member(1))
        self.assertEqual(m["id"], 1001)
        self.assertEqual(m["name"], "玩家1")
        self.assertEqual(m["contribute_total"], 50100)
        self.assertEqual(m["contribute_week"], 801)
        self.assertEqual(m["power"], 12346)
        self.assertEqual(m["wu"], 100009)
        self.assertEqual(m["group"], "一组")
        self.assertEqual(m["join_time"], 1730000001)

    def test_member_empty_group(self):
        m = parse_member(make_member(2))
        self.assertEqual(m["group"], "未分组")

    def test_member_too_short(self):
        self.assertIsNone(parse_member([1, 2, 3]))

    def test_report_mapping(self):
        r = parse_report(make_report(7, garrison=1))
        self.assertEqual(r["battle_id"], 7)
        self.assertEqual(r["garrison"], 1)
        self.assertEqual(r["attacker_gongxun"], 1234)
        self.assertEqual(r["defender_xwc"], 1111)
        self.assertEqual(r["wid_name"], "Lv.5 城池")

    def test_report_missing_id(self):
        self.assertIsNone(parse_report({"time": 1}))

    def test_book_mapping(self):
        b = parse_book(make_book())
        self.assertEqual(b["role_name"], "测试主公")
        self.assertEqual(b["server"], "s263")
        self.assertEqual(b["alliance_name"], "盟A")
        self.assertEqual(b["group_name"], "一组")
        self.assertEqual(b["max_merit"], 250000)
        self.assertEqual(b["login_days"], 120)


class TestHandleFrame(unittest.TestCase):
    def test_full_pipeline_report(self):
        payload = [[make_report(i)] for i in range(2)]
        ev = handle_frame(build_frame(CMD_REPORT, payload))
        self.assertEqual(ev.kind, "reports")
        self.assertEqual(len(ev.data), 2)
        self.assertEqual(ev.data[0]["battle_id"], 0)

    def test_full_pipeline_report_v2(self):
        # 当前版本(cmd 10)封装: [区id, [report...], 游标]
        from protocol import CMD_REPORT_V2
        payload = [45045, [make_report(1), make_report(2)], 394]
        ev = handle_frame(build_frame(CMD_REPORT_V2, payload))
        self.assertEqual(ev.kind, "reports")
        self.assertEqual(len(ev.data), 2)
        self.assertEqual(ev.data[1]["battle_id"], 2)
        self.assertEqual(ev.data[0]["attack_name"], "玩家1")

    def test_full_pipeline_members(self):
        ev = handle_frame(build_frame(CMD_TEAM_USER, [make_member(i) for i in range(4)]))
        self.assertEqual(ev.kind, "members")
        self.assertEqual(len(ev.data), 4)

    def test_full_pipeline_book(self):
        ev = handle_frame(build_frame(CMD_BOOK, make_book()))
        self.assertEqual(ev.kind, "book")
        self.assertEqual(ev.data["role_name"], "测试主公")

    def test_full_pipeline_city(self):
        """cmd 21 城池面板推送：必须通过 handle_frame 白名单并解析（回归: 曾被白名单挡住）。"""
        from protocol import CMD_CITY
        payload = ["上艾", "", "帝丨问鼎中原", "", 0, 0, 0, 100,
                   {"duribility_rank": "[[1,13829,\"帝丨桉与鹧\",842]]", "force": 0,
                    "kill_rank": "[[1,13827,\"帝丨九帝丶\",73230]]", "leader_name": "帝丨九帝丶",
                    "time": 1791195004, "union_id": 1004, "union_name": "帝丨问鼎中原",
                    "wid": 5530734},
                   0, 8, 8, 1791195004] + [0] * 52 + [5530734]
        ev = handle_frame(build_frame(CMD_CITY, payload))
        self.assertIsNotNone(ev)
        self.assertEqual(ev.kind, "city")
        self.assertEqual(ev.data["name"], "上艾")
        self.assertEqual(ev.data["wid"], 5530734)
        self.assertEqual(ev.data["force"], 0)
        self.assertEqual(ev.data["kill_rank"][0]["score"], 73230)
        self.assertEqual(ev.data["siege_rank"][0]["name"], "帝丨桉与鹧")

    def test_type2_raw_json_frame(self):
        """type 2 裸 JSON 帧必须能解析（回归: 曾因不支持 type2 丢掉点击战报推送）。"""
        import json as _json
        payload = [0, {"battle_id": 777001, "report": "r3x#6t1,0,0,0,0",
                       "meta": {"battle_id": 777001, "attack_name": "甲", "defend_name": "乙",
                                "result": 2, "time": 1792500000, "wid": 1, "wid_name": "战场",
                                "city_type": 0, "garrison": 0, "npc": 0, "fight_type": 0,
                                "attack_union_name": "A", "defend_union_name": "B",
                                "attack_hp": 1, "defend_hp": 1}}, 0]
        js = _json.dumps(payload, ensure_ascii=False).encode("utf-8")
        rest = bytearray(9)          # 帧头 13B: 4(len)+4(cmd)+5(段)，负载自绝对偏移 17 起
        rest[4] = 2  # type @ 绝对偏移 12
        buf = (len(rest) + len(js) + 4).to_bytes(4, "big") + (6231).to_bytes(4, "big") + bytes(rest) + js
        ev = handle_frame(buf)
        self.assertIsNotNone(ev)
        self.assertEqual(ev.kind, "battle_detail")
        self.assertEqual(ev.data["battle_id"], 777001)
        self.assertEqual(ev.data["meta"]["attack_name"], "甲")

    def test_unknown_cmd_ignored(self):
        self.assertIsNone(handle_frame(build_frame(724, {"x": 1})))


if __name__ == "__main__":
    unittest.main()
