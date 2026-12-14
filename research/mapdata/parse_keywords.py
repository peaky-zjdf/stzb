# -*- coding: utf-8 -*-
"""解析 client_keyword_cfg_world_city_*.bin 城池名录（密钥已破）。"""
import glob
import re
import struct
import sys

KEY = bytes.fromhex('8e509fe8596791fb')


def decrypt(raw: bytes) -> bytes:
    return bytes(raw[i] ^ KEY[i % 8] for i in range(len(raw)))


def parse_records(dec: bytes):
    """记录形如: [uint32 字数][UTF-16LE 名称][uint32...xN]。"""
    entries = []
    i = 0
    n = len(dec)
    while i + 4 <= n:
        # 尝试读 name_len（字数），合理性: 1-8
        (nlen,) = struct.unpack_from('<I', dec, i)
        if not (1 <= nlen <= 8) or i + 4 + nlen * 2 > n:
            i += 1
            continue
        name_bytes = dec[i + 4:i + 4 + nlen * 2]
        try:
            name = name_bytes.decode('utf-16-le')
        except Exception:
            i += 1
            continue
        if not re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9·]+', name):
            i += 1
            continue
        # 名称后跟若干 uint32
        rest = i + 4 + nlen * 2
        nums = []
        j = rest
        while j + 4 <= n and len(nums) < 8:
            (v,) = struct.unpack_from('<I', dec, j)
            # 遇到疑似下一记录的 name_len 则停
            if 1 <= v <= 8 and j + 4 + v * 2 <= n:
                try:
                    nxt = dec[j + 4:j + 4 + v * 2].decode('utf-16-le')
                    if re.fullmatch(r'[\u4e00-\u9fffA-Za-z0-9·]+', nxt):
                        break
                except Exception:
                    pass
            nums.append(v)
            j += 4
        entries.append((name, nums, i))
        i = j if j > rest else rest
    return entries


def main():
    all_entries = {}
    for fn in sorted(glob.glob(sys.argv[1] + '/client_keyword_cfg_world_city_*.bin')):
        dec = decrypt(open(fn, 'rb').read())
        entries = parse_records(dec)
        tid = re.search(r'world_city_(\d+)\.bin$', fn)
        tid = tid.group(1) if tid else '?'
        for name, nums, off in entries:
            all_entries.setdefault(name, []).append((tid, nums))
        print(f'{tid}: {len(entries)} 条')
    print()
    print('总条目(去重名):', len(all_entries))
    for probe in ['榆中', '晋阳', '武威', '洛阳', '长安', '邺城', '皋狼要塞']:
        if probe in all_entries:
            print(f'{probe}: {all_entries[probe][:3]}')
        else:
            print(f'{probe}: 未找到')


if __name__ == '__main__':
    main()
