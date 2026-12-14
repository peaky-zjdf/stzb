# -*- coding: utf-8 -*-
"""
率土之滨游戏流量模拟器
========================
在本机 8001 端口扮演"游戏服务器"，向连接进来的"游戏客户端"推送与真实游戏
同构的协议帧（主公簿 3686 / 同盟成员 103 / 同盟战报 92），用于：

  1. 端到端验证：模拟器 → Npcap 抓包 → 解析 → 上传服务器 → 面板统计
  2. 联调开发：没有游戏环境时构造任意规模/口径的战报数据

用法:
    python simulator/game_simulator.py [--host 0.0.0.0] [--port 8001]
                                       [--reports 40] [--members 30] [--seed 42]
                                       [--no-live]  # 只构造不监听

运行后用抓包端（或游戏客户端）连入即可收到推送。
"""
from __future__ import annotations

import argparse
import random
import socket
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from protocol import CMD_BOOK, CMD_REPORT, CMD_TEAM_USER, build_frame  # noqa: E402

NAMES = ["张辽", "吕布", "赵云", "马超", "关羽", "张飞", "黄忠", "孙策", "太史慈",
         "甘宁", "周泰", "典韦", "许褚", "夏侯惇", "张郃", "徐晃", "邓艾", "姜维"]
GROUPS = ["一组", "二组", "三组", ""]
ENEMY_UNIONS = ["盟B·虎骑", "盟C·青州", "盟D·西凉"]
CITIES = ["司隶·河内", "雍州·长安", "豫州·许昌", "冀州·邺城", "荆州·襄阳"]


def gen_members(rng: random.Random, n: int) -> list[list]:
    rows = []
    for i in range(n):
        row = [""] * 31
        row[0] = 1000 + i
        row[1] = f"玩家{NAMES[i % len(NAMES)]}{i}"
        row[2] = rng.randint(20000, 500000)      # 总贡献
        row[6] = rng.randint(10000000, 99999999)  # 坐标
        row[7] = rng.randint(1000, 50000)         # 周贡献
        row[8] = rng.randint(3000, 60000)         # 势力
        row[10] = rng.randint(10000, 3000000)     # 武勋
        row[13] = GROUPS[i % len(GROUPS)]
        row[30] = 1730000000 + i * 3600
        rows.append(row)
    return rows


def gen_reports(rng: random.Random, members: list[list], n: int,
                base_time: int | None = None) -> list[list]:
    """生成 n 条同盟战报（每条为 [战报对象, ...]）。"""
    out = []
    t = base_time or int(time.time()) - n * 120
    for i in range(n):
        me = members[rng.randrange(len(members))]
        my_name = me[1]
        enemy = f"敌对{NAMES[rng.randrange(len(NAMES))]}"
        garrison = 1 if rng.random() < 0.3 else 0
        city_type = rng.choice([0, 0, 1, 2]) if rng.random() < 0.5 else 0
        obj = {
            "battle_id": 900000 + i,
            "time": t + i * 120,
            "wid": rng.choice([12340567, 22340567, 32340567]),
            "wid_name": rng.choice(CITIES) if city_type else f"Lv.{rng.randint(3, 8)} 地块",
            "city_type": city_type,
            "garrison": garrison,
            "npc": 1 if rng.random() < 0.15 else 0,
            "fight_type": 1,
            "result": rng.choice([1, 1, 1, 2]),   # 1=胜 2=平/负（口径见文档）
            "attack_name": my_name,
            "attack_role_id": f"r{me[0]}",
            "attack_union_name": "盟A·主力",
            "attack_hp": rng.randint(3000, 30000),
            "attacker_gongxun": rng.randint(200, 4000) if rng.random() < 0.8 else 0,
            "attacker_xwc": rng.randint(500, 20000),
            "attack_base_heroid": 1000 + (me[0] % 20) * 10 + garrison,
            "attack_idu": f"u{me[0]}-{garrison}",
            "defend_name": enemy,
            "defend_role_id": f"e{rng.randint(100, 999)}",
            "defend_union_name": rng.choice(ENEMY_UNIONS),
            "defend_hp": rng.randint(3000, 30000),
            "defender_gongxun": rng.randint(0, 2000),
            "defender_xwc": rng.randint(500, 20000),
            "defend_base_heroid": 2000 + rng.randint(0, 19) * 10,
            "defend_idu": f"eu{rng.randint(100, 999)}",
        }
        out.append([obj])
    return out


def gen_book(rng: random.Random, name: str = "测试主公") -> list:
    return [None, {
        "log": {"role_name": name, "liked": rng.randint(0, 99)},
        "server": ["s263", "烽火连天"],
        "personal": [0] * 42,
        "union": [0, "", 555, "盟A·主力", "一组"],
        "history": [rng.randint(30, 800), rng.randint(100000, 900000),
                    rng.randint(100000, 800000), rng.randint(20000, 99999),
                    rng.randint(1, 15), rng.randint(1000, 50000),
                    [rng.randint(50000, 200000), rng.choice(NAMES), 1001],
                    rng.randint(100, 5000)],
        "zanAndvistor": [rng.randint(0, 500), rng.randint(0, 100), []],
        "city_card": ['["1.2.3.4","code","上海"]'],
    }]


def push_sequence(conn: socket.socket, rng: random.Random,
                  n_members: int, n_reports: int) -> dict:
    """按真实推送顺序发一整套数据，返回统计。"""
    members = gen_members(rng, n_members)
    reports = gen_reports(rng, members, n_reports)
    book = gen_book(rng)

    conn.sendall(build_frame(CMD_BOOK, book))
    time.sleep(0.05)
    # 成员列表分两包发（模拟列表分页）
    half = max(1, len(members) // 2)
    conn.sendall(build_frame(CMD_TEAM_USER, members[:half]))
    time.sleep(0.05)
    conn.sendall(build_frame(CMD_TEAM_USER, members[half:]))
    time.sleep(0.05)
    # 战报分 3 批推送（大包会分片，检验流重组）
    batch = max(1, len(reports) // 3)
    for i in range(0, len(reports), batch):
        conn.sendall(build_frame(CMD_REPORT, reports[i:i + batch]))
        time.sleep(0.05)
    return {"members": len(members), "reports": len(reports), "book": book[1]["log"]["role_name"]}


def main() -> None:
    ap = argparse.ArgumentParser(description="率土之滨游戏流量模拟器")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--members", type=int, default=30)
    ap.add_argument("--reports", type=int, default=40)
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--loop", action="store_true", help="持续接受连接并重复推送")
    args = ap.parse_args()

    rng = random.Random(args.seed)
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((args.host, args.port))
    srv.listen(5)
    print(f"[模拟器] 游戏服务器已就绪 {args.host}:{args.port}，等待客户端/抓包端连接...")

    while True:
        conn, addr = srv.accept()
        print(f"[模拟器] 客户端接入: {addr}")
        try:
            stat = push_sequence(conn, rng, args.members, args.reports)
            print(f"[模拟器] 推送完成: 成员 {stat['members']} 条, 战报 {stat['reports']} 条, 角色 {stat['book']}")
            if not args.loop:
                time.sleep(1.0)  # 留时间让抓包内核缓冲排空
                conn.close()
                print("[模拟器] 单次推送结束，退出（--loop 可持续服务）")
                return
        except (ConnectionError, OSError) as e:
            print(f"[模拟器] 连接异常: {e}")
        finally:
            try:
                conn.close()
            except OSError:
                pass


if __name__ == "__main__":
    main()
