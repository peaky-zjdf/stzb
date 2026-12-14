# -*- coding: utf-8 -*-
"""
ID→名称映射生成器：从 stzbBattleSimulator 的 cfg 数据表提取
武将/战法/宝物/宝物词条/兵种 的 ID→名称映射，输出 names.json。
已知映射用于自校验（来自 2026-10 战报界面实测）。
"""
import json
from pathlib import Path

BASE = Path(__file__).resolve().parent

# 实测校验集（battle 5423080 等，游戏界面截图逐位核对过）
KNOWN_HEROES = {
    "102003": "太史慈", "100707": "卫瓘", "100035": "吕蒙",
    "100769": "典韦", "100029": "张春华", "100683": "曹彰",
}
KNOWN_SKILLS = {
    "200706": "方阵掩杀", "200233": "先驱突击", "200839": "疾击其后",
    "200989": "持节镇西", "200220": "反计之策", "200248": "计险远近",
    "200648": "白衣渡江", "200204": "神兵天降", "200198": "大赏三军",
    "200993": "舍身卫主", "200215": "空城", "200643": "愈战愈勇",
    "200029": "强势", "200687": "始计", "200957": "五兵之烈",
    "200280": "令无空悬", "200814": "汜水关",
}

# 数据表未收录的新内容，手工补录（来源：游戏界面实测）
MANUAL_SKILLS = {"200280": "令无空悬"}


def load(fn):
    return json.loads((BASE / fn).read_text(encoding="utf-8"))


def pick_name(item: dict) -> str:
    for k in ("name", "skillName", "heroName", "gearName", "featureName",
              "armyName", "title", "methodName"):
        v = item.get(k)
        if isinstance(v, str) and v and not v.isdigit():
            return v
    return ""


def to_map(items, id_keys=("id", "skillId", "heroId", "gearId", "featureId", "armyId")):
    out = {}
    for it in items:
        if not isinstance(it, dict):
            continue
        hid = None
        for k in id_keys:
            if it.get(k) is not None:
                hid = str(it[k])
                break
        nm = pick_name(it)
        if hid and nm:
            out[hid] = nm
    return out


def decode_gear_features(features: list) -> dict:
    """
    宝物词条 ID 解码：effect_id = 组号×10000 + 组内序号×100 + 等级。
    （2026-10 用 18 个真实战报样本校验，全部有效且组号与宝物 featureGroup 吻合）
    """
    out = {}
    for entry in features:
        g = entry.get("groupId")
        for i, eff in enumerate(entry.get("featureInfo", []), 1):
            eid = g * 10000 + i * 100
            for lv in range(1, 11):
                out[str(eid + lv)] = {"name": eff.get("effectName", ""),
                                      "level": lv}
    return out


def hero_policies(heroes: list) -> dict:
    out = {}
    for it in heroes:
        if isinstance(it, dict) and it.get("id"):
            out[str(it["id"])] = {
                "name": it.get("policyName", ""),
                "desc": it.get("policyDesc", ""),
            }
    return out


def main():
    heroes_raw = load("hero_extra.json")
    heroes = to_map(heroes_raw)
    skills = to_map(load("skill_extra.json"))
    skills.update(MANUAL_SKILLS)
    gears = to_map(load("gear_id.json"))
    gear_features = decode_gear_features(load("gear_feature_extra.json"))
    armies = to_map(load("army_extra.json"))
    policies = hero_policies(heroes_raw)

    print(f"武将 {len(heroes)} | 战法 {len(skills)} | 宝物 {len(gears)} | "
          f"词条 {len(gear_features)} | 兵种 {len(armies)} | 政策 {len(policies)}")

    # 自校验
    errors = 0
    for hid, want in KNOWN_HEROES.items():
        got = heroes.get(hid)
        flag = "✓" if got == want else "✗"
        if got != want:
            errors += 1
        print(f"  {flag} 武将 {hid}: 期望 {want} -> 实际 {got}")
    for sid, want in KNOWN_SKILLS.items():
        got = skills.get(sid)
        flag = "✓" if got == want else "✗"
        if got != want:
            errors += 1
        print(f"  {flag} 战法 {sid}: 期望 {want} -> 实际 {got}")
    if errors:
        print(f"!! {errors} 项校验失败，输出 names.json 仅供调试")
    else:
        print(">>> 全部校验通过")

    out = {"heroes": heroes, "skills": skills, "gears": gears,
           "gear_features": gear_features, "armies": armies,
           "policies": policies}
    (BASE / "names.json").write_text(
        json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print("已输出", BASE / "names.json")


if __name__ == "__main__":
    main()
