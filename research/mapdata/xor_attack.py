# -*- coding: utf-8 -*-
"""重复密钥 XOR 频率分析攻击（JSON 文本特征）。"""
import sys

HIGH = set(b' ":,{}[]0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ')


def score(bs: bytes) -> int:
    s = 0
    for b in bs:
        if b in HIGH:
            s += 3
        elif 0x80 <= b <= 0xBF or 0xE4 <= b <= 0xE9:
            s += 2
        elif b < 0x20 and b not in (9, 10, 13):
            s -= 5
    return s


def attack(fn: str, L: int):
    body = open(fn, 'rb').read()[32:]
    key = bytearray(L)
    for j in range(L):
        stream = body[j::L]
        key[j] = max(range(256), key=lambda k: score(bytes(b ^ k for b in stream)))
    dec = bytes(body[i] ^ key[i % L] for i in range(len(body)))
    head = dec[:60]
    tail = dec[-20:]
    mark = ''
    if dec[:1] in (b'{', b'[') and dec[-1:] in (b'}', b']'):
        try:
            import json
            obj = json.loads(dec)
            mark = ' *** VALID JSON! *** ' + json.dumps(obj, ensure_ascii=False)[:150]
        except Exception:
            mark = ' (括号匹配但解析失败)'
    print(f'{fn.split("/")[-1]} L={L} key={bytes(key).hex()}')
    print(f'   头60: {head!r}')
    print(f'   尾20: {tail!r}{mark}')


if __name__ == '__main__':
    base = sys.argv[1] if len(sys.argv) > 1 else '.'
    for fn in ['city_id_config.auto.json', 'map3d_npc_city_config.auto.json']:
        for L in [4, 8, 16, 32, 48]:
            attack(f'{base}/{fn}', L)
        print()
