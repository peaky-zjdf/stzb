# -*- coding: utf-8 -*-
"""NeoX 配置解密：32B 头 + 8 字节重复密钥 XOR（已破：8e509fe8596791fb）。"""
import json
import sys
from pathlib import Path

KEY = bytes.fromhex('8e509fe8596791fb')


def decrypt(raw: bytes) -> bytes:
    body = raw[32:]
    return bytes(body[i] ^ KEY[i % len(KEY)] for i in range(len(body)))


def to_json(dec: bytes):
    """剥掉注释头/尾部杂字节，提取 JSON 对象（容忍尾部缺右括号）。"""
    text = dec.decode('utf-8', errors='replace')
    start = min([i for i in (text.find('{'), text.find('[')) if i >= 0], default=0)
    body = text[start:]
    # 尾部裁到最后一 个 }/]
    end = max(body.rfind('}'), body.rfind(']')) + 1
    body = body[:end]
    # 用括号栈补齐缺失的右括号（尾部校验字节会吃掉收尾）
    stack = []
    for ch in body:
        if ch in '{[':
            stack.append(ch)
        elif ch in '}]':
            if stack:
                stack.pop()
    tail = ''.join('}' if c == '{' else ']' for c in reversed(stack))
    try:
        return json.loads(body + tail)
    except Exception:
        return None


def main():
    src = Path(sys.argv[1] if len(sys.argv) > 1 else 'json')
    out = Path(sys.argv[2] if len(sys.argv) > 2 else 'decrypted')
    out.mkdir(parents=True, exist_ok=True)
    for fn in sorted(src.glob('*.json')):
        raw = fn.read_bytes()
        if len(raw) < 40:
            continue
        dec = decrypt(raw)
        (out / fn.name).write_bytes(dec)  # 明文备份
        obj = to_json(dec)
        if obj is not None:
            (out / (fn.name + '.parsed.json')).write_text(
                json.dumps(obj, ensure_ascii=False, indent=1), encoding='utf-8')
            print(f'[JSON] {fn.name}: {len(dec)}B -> {type(obj).__name__}, '
                  f'{len(obj) if hasattr(obj, "__len__") else "?"} 项')
        else:
            print(f'[RAW ] {fn.name}: {len(dec)}B 明文已存, JSON 未识别')


if __name__ == '__main__':
    main()
