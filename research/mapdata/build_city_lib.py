# -*- coding: utf-8 -*-
"""生成城池坐标总库 city_lib.json（X6070 = 地图家族 A）。

家族 A 变体（榆中实测 (292,395) 吻合）: 2,14,24,54,74,204,214,224,234,244,254,
274,284,294,304,314,334,344,374,394,1014,1034,1074,1214,1234,1274,1294,1334,1344
"""
import glob
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from parse_keywords import decrypt, parse_records  # noqa: E402

FAMILY_A = {'2', '14', '24', '54', '74', '204', '214', '224', '234', '244', '254',
            '274', '284', '294', '304', '314', '334', '344', '374', '394',
            '1014', '1034', '1074', '1214', '1234', '1274', '1294', '1334', '1344'}

# 州府/区域坐标（mini_map_3d_cfg_info STATE_IDS 等，wid 编码）
LANDMARKS = {
    '司隶': 7490725, '雍州': 6690449, '冀州': 4121072, '青州': 7281335,
    '徐州': 11121251, '并州': 3360647, '凉州': 2480227, '益州': 8840137,
    '幽州': 861171, '荆州北': 8870511,
}


def main():
    src = Path(__file__).resolve().parent / 'keywords'
    merged = {}   # (name, wid) -> {variants:set, fields:tuple}
    for fn in sorted(src.glob('client_keyword_cfg_world_city_*.bin')):
        tid = re.search(r'world_city_(\d+)\.bin$', fn.name).group(1)
        if tid not in FAMILY_A:
            continue
        dec = decrypt(fn.read_bytes())
        for name, nums, off in parse_records(dec):
            if len(nums) < 4:
                continue
            wid = nums[3]
            if not (100000 <= wid <= 99999999):
                continue
            rec = merged.setdefault((name, wid), {'variants': set(), 'fields': tuple(nums[:3])})
            rec['variants'].add(tid)

    cities = []
    for (name, wid), rec in sorted(merged.items(), key=lambda kv: kv[0][1]):
        x, y = wid // 10000, wid % 10000
        kind = '港口/关卡' if name.endswith('港') else '城池'
        cities.append({
            'name': name, 'wid': wid, 'x': x, 'y': y, 'kind': kind,
            'variants': len(rec['variants']),
        })

    out = Path(__file__).resolve().parent / 'city_lib.json'
    out.write_text(json.dumps({
        'map_family': 'A (X6070)',
        'landmarks': {k: {'wid': v, 'x': v // 10000, 'y': v % 10000}
                      for k, v in LANDMARKS.items()},
        'cities': cities,
    }, ensure_ascii=False, indent=1), encoding='utf-8')

    print(f'城池/关卡条目: {len(cities)}')
    ports = sum(1 for c in cities if c['kind'] != '城池')
    print(f'  城池 {len(cities) - ports}, 港口/关卡 {ports}')
    print(f'  坐标范围: x {min(c["x"] for c in cities)}~{max(c["x"] for c in cities)}, '
          f'y {min(c["y"] for c in cities)}~{max(c["y"] for c in cities)}')
    # 已知校验点
    checks = {'榆中': (292, 395), '晋阳': (375, 696), '武威': (211, 195),
              '长安': (669, 440), '洛阳': (751, 751)}
    ok = 0
    for name, (x, y) in checks.items():
        hit = [c for c in cities if c['name'] == name and (c['x'], c['y']) == (x, y)]
        ok += bool(hit)
        print(f'  校验 {name} ({x},{y}): {"✓" if hit else "✗"}')
    print(f'  校验通过 {ok}/{len(checks)} -> {out}')


if __name__ == '__main__':
    main()
