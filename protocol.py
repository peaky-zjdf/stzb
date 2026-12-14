# -*- coding: utf-8 -*-
"""
率土之滨游戏协议解析库（军功系统共享模块）

协议格式（经 stzbHelper 开源项目逆向确认 + 实测校准）：
=====================================================
游戏服 -> 客户端数据走 TCP 明文，游戏推送端口 8001。

帧结构:
    [0:4]   int32 大端  帧长 N（不含自身这 4 字节，即总帧长 = N + 4）
    [4:8]   int32 大端  协议号 cmdId
    [8:12]  int32 大端  保留（序号/未知）
    [12]    byte        数据类型 type
    [13:17] 保留
    [17:]   负载 payload

数据类型:
    type=3  payload 为 zlib 压缩的 JSON（头部 78 9c）
    type=5  buf[12:] 整体为 XOR 0x98 混淆的字符串（首字节 5 除外）
    type=2  其它（本系统忽略）

关键协议号:
    3686  主公簿（角色信息：role_name / server / personal / union / history）
    103   同盟成员列表（数组元素为成员数组，下标映射见 parse_member）
    92    同盟战报（数组元素为 [战报对象, ...]）
    724   战役叫阵（本系统忽略）
"""
from __future__ import annotations

import json
import time
import zlib
from dataclasses import dataclass, field
from typing import Any, Callable, Iterator, Optional

# 协议号
CMD_BOOK = 3686       # 主公簿
CMD_TEAM_USER = 103   # 同盟成员列表
CMD_REPORT = 92       # 同盟战报（旧版协议号）
CMD_REPORT_V2 = 10    # 同盟战报（当前版本实测协议号，2026-10）
CMD_REPORT_DETAIL = (6231, 11)   # 战报详情回放（11 为另一格式，同结构）
CMD_BATTLE_CALL = 724 # 战役叫阵（忽略）
CMD_CITY = 21        # 城池面板推送（点击城池时：名称/所属盟/盟主/首占/双排行）
CMD_SYNC = 99991     # 登录数据同步（含同盟外交表 relationship: 0中立 1友好 2敌对）
CMD_FORT = 5026      # 玩家要塞表（分块推送：归属玩家/同盟）
CMD_SCOUT = 698      # 地块建筑/部队侦察（点击时推送兵力）
CMD_ARMY_SCOUT = 5028  # 点击部队/驻军详情（武将搭配+红度+兵种等级+坐标）
CMD_LAND = 262         # 地块归属分块（wid -> [同盟id, 同盟名, ...]）

_REPORT_CMDS = {CMD_REPORT, CMD_REPORT_V2}

# 数据类型
TYPE_ZLIB_JSON = 3
TYPE_XOR_STR = 5

XOR_KEY = 152  # 0x98

MAX_FRAME = 10 * 1024 * 1024  # 帧长上限 10MB，防错包导致无限缓冲


class ProtocolError(Exception):
    pass


# ---------------------------------------------------------------- 帧解析

@dataclass
class Frame:
    cmd_id: int
    type: int
    raw: bytes
    payload: bytes  # type==3 时为 zlib 流；type==5 时为 xor 流（含首字节5）


def decode_type5(data: bytes) -> str:
    """XOR 0x98 混淆解码。data 以类型字节 5 开头，其后每个字节 XOR 152。"""
    if not data or data[0] != TYPE_XOR_STR:
        return ""
    return bytes(b ^ XOR_KEY for b in data[1:]).decode("utf-8", errors="replace")


def parse_zlib(data: bytes) -> bytes:
    """zlib 解压（头部 78 9c / 78 01 / 78 da），非压缩数据原样返回。"""
    if len(data) >= 2 and data[0] == 0x78:
        try:
            return zlib.decompress(data)
        except zlib.error:
            return data
    return data


def parse_frame(buf: bytes) -> Optional[Frame]:
    """把一个完整帧解析为 Frame；无效帧返回 None。"""
    if len(buf) < 13:
        return None
    size = int.from_bytes(buf[0:4], "big")
    cmd_id = int.from_bytes(buf[4:8], "big")
    dtype = buf[12]
    if size != len(buf) - 4:
        # 长度不符，交给调用方当作错误帧处理
        raise ProtocolError(f"帧长不符: header={size} actual={len(buf) - 4}")
    return Frame(cmd_id=cmd_id, type=dtype, raw=buf, payload=buf[17:] if len(buf) > 17 else b"")


def loads_loose(text: str) -> Any:
    """严格 JSON 优先，失败则按 loose-JSON（数字键无引号/缺外层括号）解析。"""
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        import re
        t = re.sub(r"([{,])(\d+):", r'\1"\2":', text.strip())
        if not t.startswith("["):
            t = "[" + t
        return json.loads(t)


def frame_payload_json(frame: Frame) -> Any:
    """按数据类型取出负载并解析为 JSON。失败抛 ProtocolError。"""
    if frame.type == TYPE_ZLIB_JSON:
        raw = parse_zlib(frame.payload)
    elif frame.type == TYPE_XOR_STR:
        s = decode_type5(frame.raw[12:])
        raw = s.encode("utf-8")
    elif frame.type == 2:
        # 裸 JSON：负载可能自 13 或 17 偏移起
        raw = frame.payload if frame.payload[:1] in (b"{", b"[") else frame.raw[13:]
    else:
        raise ProtocolError(f"不支持的数据类型 {frame.type}")
    try:
        return loads_loose(raw.decode("utf-8", errors="replace"))
    except json.JSONDecodeError as e:
        raise ProtocolError(f"JSON 解析失败: {e}") from e


# ---------------------------------------------------------------- TCP 流重组

class StreamReassembler:
    """
    按 TCP 流四元组重组字节流并按帧长切帧。
    修复了 stzbHelper 仅靠 PSH 标志攒包导致的大包丢包问题。
    """

    def __init__(self) -> None:
        self._bufs: dict[tuple, bytearray] = {}

    def feed(self, key: tuple, data: bytes) -> Iterator[bytes]:
        """喂入一段 TCP 载荷，yield 完整帧字节。"""
        buf = self._bufs.setdefault(key, bytearray())
        buf.extend(data)
        while True:
            if len(buf) < 4:
                return
            size = int.from_bytes(buf[0:4], "big")
            total = size + 4
            if size < 8 or total > MAX_FRAME:
                # 非法帧长：丢弃 1 字节重新同步（极端兜底）
                del buf[0]
                continue
            if len(buf) < total:
                return
            yield bytes(buf[:total])
            del buf[:total]

    def drop(self, key: tuple) -> None:
        self._bufs.pop(key, None)


# ---------------------------------------------------------------- 字段映射
# 同盟成员（cmd 103）数组下标映射（来自 stzbHelper model/teamuser.go，实测校准）:
#   0 id | 1 名称 | 2 总贡献 | 6 坐标 | 7 周贡献 | 8 势力 | 10 武勋 | 13 分组 | 30 加入时间

def parse_member(item: list) -> Optional[dict]:
    if not isinstance(item, list) or len(item) < 31:
        return None
    group = item[13] or "未分组"
    return {
        "id": _as_int(item[0]),
        "name": _as_str(item[1]),
        "contribute_total": _as_int(item[2]),
        "pos": _as_int(item[6]),
        "contribute_week": _as_int(item[7]),
        "power": _as_int(item[8]),
        "wu": _as_int(item[10]),
        "group": _as_str(group),
        "join_time": _as_int(item[30]),
    }


def parse_report(obj: dict) -> Optional[dict]:
    """战报对象（cmd 92）关键字段提取；raw 保留完整 JSON 以便口径调整。"""
    if not isinstance(obj, dict) or "battle_id" not in obj:
        return None
    return {
        "battle_id": _as_int(obj.get("battle_id")),
        "time": _as_int(obj.get("time")),
        "wid": _as_int(obj.get("wid")),
        "wid_name": _as_str(obj.get("wid_name")),
        "city_type": _as_int(obj.get("city_type")),
        "garrison": _as_int(obj.get("garrison")),   # 0=主力 1=拆迁
        "npc": _as_int(obj.get("npc")),
        "fight_type": _as_int(obj.get("fight_type")),
        "result": _as_int(obj.get("result")),
        "attack_name": _as_str(obj.get("attack_name")),
        "attack_role_id": _as_str(obj.get("attack_role_id")),
        "attack_union_name": _as_str(obj.get("attack_union_name")),
        "attack_hp": _as_int(obj.get("attack_hp")),
        "attacker_gongxun": _as_int(obj.get("attacker_gongxun")),
        "attacker_xwc": _as_int(obj.get("attacker_xwc")),
        "attack_base_heroid": _as_int(obj.get("attack_base_heroid")),
        "attack_idu": _as_str(obj.get("attack_idu")),
        "defend_name": _as_str(obj.get("defend_name")),
        "defend_role_id": _as_str(obj.get("defend_role_id")),
        "defend_union_name": _as_str(obj.get("defend_union_name")),
        "defend_hp": _as_int(obj.get("defend_hp")),
        "defender_gongxun": _as_int(obj.get("defender_gongxun")),
        "defender_xwc": _as_int(obj.get("defender_xwc")),
        "defend_base_heroid": _as_int(obj.get("defend_base_heroid")),
        "defend_idu": _as_str(obj.get("defend_idu")),
    }


def parse_book(data: dict) -> Optional[dict]:
    """
    主公簿（cmd 3686）：负载为 [?, dataMap]。
    字段口径来自 stzbHelper parse.go（history: [登录天数,最高灭敌,最高武勋,最高势力,赛季参与数,最高攻城,...]）
    """
    if not isinstance(data, list) or len(data) < 2 or not isinstance(data[1], dict):
        return None
    m = data[1]
    out: dict[str, Any] = {"raw": m}
    log = m.get("log") or {}
    out["role_name"] = _as_str(log.get("role_name"))
    out["likes"] = log.get("liked")
    server = m.get("server") or []
    out["server"] = _as_str(server[0]) if server else ""
    personal = m.get("personal") or []
    out["power"] = personal[14] if len(personal) > 14 else None
    out["main_city_pos"] = personal[41] if len(personal) > 41 else None
    union = m.get("union") or []
    out["alliance_name"] = _as_str(union[3]) if len(union) > 3 else ""
    out["group_name"] = _as_str(union[4]) if len(union) > 4 else ""
    hist = m.get("history") or []
    keys = ["login_days", "max_season_kills", "max_merit", "max_power",
            "season_count", "max_season_siege"]
    for i, k in enumerate(keys):
        if len(hist) > i:
            out[k] = hist[i]
    return out


# ---------------------------------------------------------------- 战报详情解析
# 语义已与游戏内「武将统计/战法统计」界面对照校准（2026-10，battle 5423080 实测）

TROOP_TYPES = {0: "无", 1: "骑兵", 2: "步兵", 3: "弓兵"}


def troop_type_name(code) -> str:
    """兵种代码 -> 名称。基础: 0无 1骑 2步 3弓；进阶代码按十位归大类（1x骑系/2x步系/3x弓系）。"""
    try:
        c = int(code)
    except (TypeError, ValueError):
        return str(code or "")
    if c in TROOP_TYPES:
        return TROOP_TYPES[c]
    base = c // 10
    return {1: "骑兵", 2: "步兵", 3: "弓兵"}.get(base, str(c))


def _split_semi(s: str) -> list[list[str]]:
    return [p.split(",") for p in (s or "").split(";") if p != ""]


def parse_side(obj: dict, side: str) -> dict:
    """side='attack'|'defend'。提取单方 3 个武将槽位的完整信息（cmd 10 战报对象）。"""
    gear_key = "attacker_gear_info" if side == "attack" else "defender_gear_info"
    hero_rows = _split_semi(obj.get(f"{side}_all_hero_info", ""))
    advance_rows = _split_semi(obj.get(f"{side}_advance", ""))
    gear_rows = _split_semi(obj.get(gear_key, ""))
    troop_types = (obj.get(f"{side}_hero_type") or "").split(",")
    skill_rows = _split_semi(obj.get("all_skill_info", ""))
    base_slot = 1 if side == "attack" else 4   # 战法槽位编号：攻方1-3，守方4-6

    heroes = []
    for i in range(3):
        h = hero_rows[i] if i < len(hero_rows) else []
        adv = advance_rows[i] if i < len(advance_rows) else []
        gear = gear_rows[i] if i < len(gear_rows) else []
        skills = []
        for row in skill_rows:
            if row and row[0] == str(base_slot + i):
                it = row[1:]
                for j in range(0, len(it) - 1, 2):
                    skills.append({"id": int(it[j] or 0), "level": int(it[j + 1] or 0)})
        heroes.append({
            "hero_id": int(h[0]) if len(h) > 0 and h[0] else 0,
            "level": int(h[1]) if len(h) > 1 and h[1] else 0,
            "troops_init": int(h[2]) if len(h) > 2 and h[2] else 0,
            "troops_left": int(h[3]) if len(h) > 3 and h[3] else 0,
            "wounded": int(h[4]) if len(h) > 4 and h[4] else 0,
            "red_stars": int(adv[0]) if adv and adv[0] else 0,
            "gear": {"id": int(gear[0]) if gear and gear[0] else 0,
                     "level": int(gear[1]) if len(gear) > 1 and gear[1] else 0,
                     "effect": int(gear[2]) if len(gear) > 2 and gear[2] else 0},
            "troop_type": troop_type_name(
                troop_types[i] if i < len(troop_types) and troop_types[i] else 0),
            "skills": skills,
        })
    return {
        "name": obj.get(f"{side}_name"),
        "union": obj.get(f"{side}_union_name"),
        "base_hero_id": obj.get(f"{side}_base_heroid"),
        "base_level": obj.get(f"{side}_base_level"),
        "total_troops": obj.get(f"{side}_hp"),
        "policy": obj.get(f"{side}_hero_policy") or "",
        "heroes": heroes,
    }


def parse_battle_detail(obj: dict) -> dict:
    """cmd 10 战报对象 -> 可读详情（含双方武将卡）。"""
    return {
        "battle_id": obj.get("battle_id"),
        "time": obj.get("time"),
        "wid_name": obj.get("wid_name"),
        "result": obj.get("result"),
        "attack": parse_side(obj, "attack"),
        "defend": parse_side(obj, "defend"),
    }


def parse_replay_summary(report_str: str) -> dict:
    """
    解析 cmd 6231 回放串的汇总统计段（尾部 68n/6pn/6tn/4bn 四件套）。
      6tn = [普通杀伤, 战法杀伤, 战法释放次数, 救援]
      4bn = [[普攻次数, 普攻杀伤], [战法ID, 释放次数, [_,杀伤], [_,救援]], ...]
      68n = [剩余兵力, 总伤兵]；6pn = 本场伤兵；损失 = 初始兵力 - 剩余兵力
    """
    tokens = (report_str or "").split("#")
    init: dict[int, dict] = {}
    hero_ids: dict[int, int] = {}
    for t in tokens:
        if t.startswith("0e") and "," in t:
            n_s, hid = t.split(",", 1)
            if n_s[2:].isdigit():
                hero_ids[int(n_s[2:])] = int(hid)
        if t.startswith("5p") and len(t) > 2 and t[2].isdigit():
            parts = t.split(",")
            if len(parts) >= 3:
                init[int(parts[0][2:])] = {"level": int(parts[1] or 0),
                                           "troops_init": int(parts[2] or 0)}

    out: dict = {"units": []}
    for i, t in enumerate(tokens):
        if t.startswith("6t") and len(t) > 2 and t[2].isdigit():
            n = int(t[2])
            vals = [int(x) for x in t.split(",")[1:]]
            unit_d = {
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


# ---------------------------------------------------------------- 帧 -> 业务事件

def parse_city_info(data: Any) -> Optional[dict]:
    """cmd 21 城池面板推送 -> 城池动态信息。

    实测结构（23 帧州府样本）：
      [0] 城池名  [2] 所属同盟(显示)  [7] 耐久度
      [8] dict{duribility_rank(攻城战功top3 JSON), kill_rank(灭敌战功top3 JSON),
               leader_name(盟主), time(首次占领时间), union_id, union_name, wid, force}
      [52] 模板/等级相关 id  [65] wid
    """
    if not isinstance(data, list) or not data:
        return None
    name = _as_str(data[0]) if len(data) > 0 else ""
    det = data[8] if len(data) > 8 and isinstance(data[8], dict) else {}
    wid = _as_int(det.get("wid")) or (_as_int(data[65]) if len(data) > 65 else 0)
    if not wid or not name:
        return None

    def _rank(s: Any) -> list:
        try:
            rows = json.loads(s) if isinstance(s, str) else (s or [])
            return [{"rank": r[0], "uid": r[1], "name": r[2], "score": r[3]}
                    for r in rows if isinstance(r, list) and len(r) >= 4]
        except Exception:
            return []

    return {
        "wid": wid,
        "name": name,
        "union_id": _as_int(det.get("union_id")),
        "union_name": _as_str(det.get("union_name")) or (_as_str(data[2]) if len(data) > 2 else ""),
        "leader_name": _as_str(det.get("leader_name")),
        "first_time": _as_int(det.get("time")) or (_as_int(data[12]) if len(data) > 12 else 0),
        "durability": _as_int(data[7]) if len(data) > 7 else 0,
        "kill_rank": _rank(det.get("kill_rank")),
        "siege_rank": _rank(det.get("duribility_rank")),
        "force": _as_int(det.get("force")),
    }


def parse_viewer_rewards(report_str: str) -> dict:
    """从 6231 详情串解析观众（我方）战果结算。

    实测 token（battle 5487944 校准，截图对照）：
      7s7,N      -> 武勋 N (1646 ✓)
      bc/9q标签   -> 经验条目: "bc同盟,1435,1" -> 同盟经验 1435 ✓ / "9q国家,157,1" -> 国家经验
      jp8,N      -> 获得贡献 N (717 ✓)
      jp0,N      -> 战果积分（备用）
    """
    out: dict = {"wuxun": 0, "contribution": 0, "union_exp": 0,
                 "nation_exp": 0, "score": 0}
    for tok in report_str.split("#"):
        if tok.startswith("7s7,"):
            out["wuxun"] = _as_int(tok[4:].split(",")[0])
        elif tok.startswith("jp8,"):
            out["contribution"] = _as_int(tok[4:].split(",")[0])
        elif tok.startswith("jp0,"):
            out["score"] = _as_int(tok[4:].split(",")[0])
        elif tok[:2] in ("9q", "bc") and len(tok) > 2:
            body = tok[2:]
            if body.startswith("同盟"):
                out["union_exp"] = _as_int(body.split(",")[1]) if "," in body else 0
            elif body.startswith("国家"):
                out["nation_exp"] = _as_int(body.split(",")[1]) if "," in body else 0
    return out


def parse_army_scouts(data: Any) -> list[dict]:
    """cmd 5028 部队侦察：玩家块 {uid:[名,...,[盟id,0,盟名],...]} + 部队块
    {army_id:[状态,uid,wid,...,v15=武将红度串,v16=兵种等级串,...,兵力,...]}。"""
    players: dict[int, dict] = {}
    armies: list[tuple[int, list]] = []
    for blk in (data if isinstance(data, list) else [data]):
        if not isinstance(blk, dict):
            continue
        for k, v in blk.items():
            if not isinstance(v, list):
                continue
            if isinstance(v[0], str) if v else False:
                uni = v[12] if len(v) > 12 and isinstance(v[12], list) else []
                players[_as_int(k)] = {"name": v[0],
                                       "union_name": _as_str(uni[2]) if len(uni) > 2 else ""}
            elif len(k) >= 8:
                armies.append((_as_int(k), v))
    out = []
    for aid, v in armies:
        if len(v) < 17:
            continue
        p = players.get(_as_int(v[1]), {})
        heroes = _as_str(v[15]).replace(";", " ")
        dest = _as_int(v[3]) if len(v) > 3 else 0
        move = ""
        if dest and dest != _as_int(v[2]):
            move = f" 行军→({dest // 10000},{dest % 10000})"
        out.append({"wid": _as_int(v[2]), "hp": _as_int(v[26]) if len(v) > 26 else 0,
                    "max_hp": 0,
                    "name": f"[{p.get('name', v[1])}] {heroes}",
                    "owner": p.get("name", str(v[1])),
                    "detail": f"状态{v[0]} 兵种{_as_str(v[16])}{move} 盟:{p.get('union_name', '')}"})
    return out


def parse_land_claims(data: Any) -> list[dict]:
    """cmd 262 地块归属：[{wid: [同盟id, 同盟名, 0, 0, 0, ""]}] → 行列表。"""
    rows = []
    chunks = data if isinstance(data, list) else [data]
    for chunk in chunks:
        if not isinstance(chunk, dict):
            continue
        for wid, v in chunk.items():
            try:
                w = int(wid)
            except (TypeError, ValueError):
                continue
            if isinstance(v, (list, tuple)) and len(v) >= 2:
                rows.append({"wid": w,
                             "union_id": _as_int(v[0]),
                             "union_name": v[1] or ""})
    return rows


def parse_forts(data: Any) -> list[dict]:
    """cmd 5026 玩家要塞表：{要塞id: [玩家名, 玩家id, 盟id, ...12字段, [盟id,0,盟名], ...]}。"""
    out: list[dict] = []
    for blk in (data if isinstance(data, list) else [data]):
        if not isinstance(blk, dict):
            continue
        for fid, v in blk.items():
            if isinstance(v, list) and len(v) > 12 and isinstance(v[0], str):
                uni = v[12] if isinstance(v[12], list) else []
                out.append({"fort_id": _as_int(fid), "owner": v[0],
                            "uid": _as_int(v[1]), "union_id": _as_int(v[2]),
                            "union_name": _as_str(uni[2]) if len(uni) > 2 else ""})
    return out


def parse_scout(data: Any) -> Optional[dict]:
    """cmd 698 建筑/部队侦察：[wid, 兵力, 最大兵力, ?, ?, ?, ?, ?, ?, 玩家名, ...]。"""
    if isinstance(data, list) and len(data) >= 10 and isinstance(data[0], (int, float)):
        wid = _as_int(data[0])
        if wid:
            return {"wid": wid, "hp": _as_int(data[1]), "max_hp": _as_int(data[2]),
                    "owner": _as_str(data[9])}
    return None


def parse_diplomacy(data: Any) -> list[dict]:
    """从 99991 登录同步中提取同盟外交表（含 relationship 字段的记录）。"""
    out: list[dict] = []

    def walk(x: Any, depth: int = 0) -> None:
        if isinstance(x, dict):
            if "relationship" in x and "target_union_id" in x:
                out.append({
                    "union_id": _as_int(x.get("union_id")),
                    "target_union_id": _as_int(x.get("target_union_id")),
                    "relationship": _as_int(x.get("relationship")),
                })
                return
            for v in x.values():
                walk(v, depth + 1)
        elif isinstance(x, list) and depth < 6:
            for v in x:
                walk(v, depth + 1)

    walk(data)
    return out


@dataclass
class ParsedEvent:
    cmd_id: int
    kind: str  # "book" | "members" | "reports"
    data: Any  # book: dict | members: list[dict] | reports: list[dict]
    raw_json: str = ""


def handle_frame(buf: bytes) -> Optional[ParsedEvent]:
    """解析一帧并转成业务事件；无关协议号返回 None。"""
    frame = parse_frame(buf)
    if frame is None:
        return None
    if frame.cmd_id not in (CMD_BOOK, CMD_TEAM_USER, CMD_CITY,
                            CMD_SYNC, CMD_FORT, CMD_SCOUT, CMD_ARMY_SCOUT,
                            CMD_LAND,
                            *CMD_REPORT_DETAIL, *_REPORT_CMDS):
        return None
    if frame.cmd_id == CMD_ARMY_SCOUT:
        # loose JSON（数字键无引号）：补引号 + 补外层括号后解析
        text = parse_zlib(frame.payload).decode("utf-8", "replace")
        try:
            import re as _re
            t = _re.sub(r"([{,])(\d+):", r'\1"\2":', text.strip())
            if not t.startswith("["):
                t = "[" + t
            data = json.loads(t)
        except Exception:
            return None
        scouts = parse_army_scouts(data)
        return ParsedEvent(CMD_ARMY_SCOUT, "scout", scouts, text[:2000]) if scouts else None
    data = frame_payload_json(frame)
    raw_json = json.dumps(data, ensure_ascii=False)

    if frame.cmd_id == CMD_BOOK:
        book = parse_book(data)
        return ParsedEvent(CMD_BOOK, "book", book, raw_json) if book else None

    if frame.cmd_id == CMD_TEAM_USER:
        members = [m for m in (parse_member(x) for x in _iter_rows(data)) if m]
        return ParsedEvent(CMD_TEAM_USER, "members", members, raw_json)

    if frame.cmd_id in CMD_REPORT_DETAIL:
        # [0, {battle_id, report|brief_report, ...meta}, 游标]
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], dict):
            d = data[1]
            rep = d.get("report") or d.get("brief_report") or ""
            meta = next((v for v in d.values()
                         if isinstance(v, dict) and "attack_name" in v), None)
            meta = meta or (d if "attack_name" in d else None)
            if not meta:
                # 无元数据（点击战报只推回放）→ 占位行，同 battle 进战报流后自动补全姓名
                meta = {"battle_id": d.get("battle_id"),
                        "attack_name": f"战报{d.get('battle_id')}",
                        "defend_name": "点击查看回放",
                        "result": 0, "time": int(time.time()), "wid": 0,
                        "wid_name": "点击捕获", "city_type": 0, "garrison": 0,
                        "npc": 0, "fight_type": 0}
            if d.get("battle_id") and rep:
                out = {"battle_id": _as_int(d.get("battle_id")),
                       "report": rep,
                       "full": bool(d.get("report"))}
                if meta:
                    out["meta"] = meta
                return ParsedEvent(CMD_REPORT_DETAIL, "battle_detail", out, raw_json)
        return None

    if frame.cmd_id == CMD_CITY:
        city = parse_city_info(data)
        if city and _as_str(data[0] if isinstance(data, list) else "") == "战场":
            # 战场/要塞守军面板：驻守玩家+所属盟+耐久+坐标
            return ParsedEvent(CMD_CITY, "scout", {
                "wid": city["wid"], "owner": _as_str(data[1]),
                "name": f"[{_as_str(data[1])}] 驻守部队",
                "hp": _as_int(data[4]) if len(data) > 4 else 0,
                "max_hp": _as_int(data[5]) if len(data) > 5 else 0,
                "detail": f"战场守军 盟:{city['union_name']} 耐久:{data[4] if len(data) > 4 else 0}/{data[5] if len(data) > 5 else 0}",
            }, raw_json)
        return ParsedEvent(CMD_CITY, "city", city, raw_json) if city else None

    if frame.cmd_id == CMD_SYNC:
        dip = parse_diplomacy(data)
        return ParsedEvent(CMD_SYNC, "diplomacy", dip, raw_json) if dip else None

    if frame.cmd_id == 2200 and isinstance(data, list) and len(data) >= 3:
        import zlib
        owner, name = _as_str(data[1]), _as_str(data[2])
        return ParsedEvent(2200, "scout", {"wid": zlib.crc32(f"{owner}|{name}".encode("utf-8")) or 1,
                                           "name": name, "owner": owner,
                                           "hp": 0, "max_hp": 0}, raw_json)

    if frame.cmd_id == CMD_FORT:
        forts = parse_forts(data)
        return ParsedEvent(CMD_FORT, "forts", forts, raw_json) if forts else None

    if frame.cmd_id == CMD_LAND:
        lands = parse_land_claims(data)
        return ParsedEvent(CMD_LAND, "lands", lands, raw_json) if lands else None

    if frame.cmd_id == CMD_SCOUT:
        sc = parse_scout(data)
        return ParsedEvent(CMD_SCOUT, "scout", sc, raw_json) if sc else None

    # 战报：兼容新旧两种封装
    #   旧(cmd 92): [[report, ...], ...]
    #   新(cmd 10): [区id, [report, ...], 游标]
    reports = []
    for obj in _iter_report_objs(data):
        r = parse_report(obj)
        if r:
            r["raw_json"] = json.dumps(obj, ensure_ascii=False)  # 保留完整 112 字段对象
            reports.append(r)
    return ParsedEvent(frame.cmd_id, "reports", reports, raw_json)


def _iter_rows(data: Any) -> list:
    if isinstance(data, list):
        return data
    return []


def _iter_report_objs(data: Any) -> list[dict]:
    """从任意战报封装形状中提取战报 dict（含 battle_id 的对象）。"""
    out: list[dict] = []

    def walk(x: Any, depth: int) -> None:
        if isinstance(x, dict):
            if "battle_id" in x:
                out.append(x)
            return
        if isinstance(x, list) and depth < 3:
            for y in x:
                walk(y, depth + 1)

    walk(data, 0)
    return out


def _as_int(v: Any) -> int:
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _as_str(v: Any) -> str:
    return v if isinstance(v, str) else ("" if v is None else str(v))


# ---------------------------------------------------------------- 组帧（模拟器/测试用）

def build_frame(cmd_id: int, data: Any, dtype: int = TYPE_ZLIB_JSON) -> bytes:
    """
    把 JSON 数据打包成一帧游戏协议报文（供模拟器与测试使用）。
    帧 = [4B size][4B cmdId][9B 头(其中 type 在绝对偏移12)][负载]，
    size = len(帧) - 4。
    """
    js = json.dumps(data, ensure_ascii=False).encode("utf-8")
    if dtype == TYPE_ZLIB_JSON:
        rest = bytearray(9)  # 绝对偏移 8..16，rest[4] 即 buf[12] = type
        rest[4] = TYPE_ZLIB_JSON
        rest += zlib.compress(js)          # 绝对偏移 17 起 = payload
    elif dtype == TYPE_XOR_STR:
        rest = bytearray(5)  # rest[4] 即 buf[12] = type，XOR 流从绝对偏移 13 起
        rest[4] = TYPE_XOR_STR
        rest += bytes(b ^ XOR_KEY for b in js)
    else:
        raise ValueError(f"不支持的类型 {dtype}")
    size = len(rest) + 4
    return size.to_bytes(4, "big") + cmd_id.to_bytes(4, "big") + bytes(rest)
