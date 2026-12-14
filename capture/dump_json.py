# -*- coding: utf-8 -*-
"""
JSON 转储：把 8001 流上 type=3（zlib JSON）帧解码后存盘，
用于分析未知协议号（如 6231/10）的数据结构。

用法: python capture/dump_json.py --iface <网卡> --duration 60 [--cmds 6231,10]
"""
import argparse
import json
import os
import sys
import time
from pathlib import Path

_Npcap_DIR = r"C:\Windows\System32\Npcap"
if os.path.isdir(_Npcap_DIR):
    try:
        os.add_dll_directory(_Npcap_DIR)
    except (OSError, AttributeError):
        pass
    os.environ["PATH"] = _Npcap_DIR + os.pathsep + os.environ.get("PATH", "")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from scapy.all import conf, sniff, IP, TCP, Raw  # noqa: E402
from protocol import StreamReassembler, parse_frame, parse_zlib  # noqa: E402

conf.use_pcap = True
DUMP_DIR = Path(__file__).resolve().parent.parent / "research" / "dumps"
DUMP_DIR.mkdir(parents=True, exist_ok=True)

reasm = StreamReassembler()
want: set[int] = set()
saved = 0
MAX_FILES = 80


def decode_payload(f):
    """按类型解码负载：3=zlib JSON, 2=裸 JSON, 5=XOR 混淆字符串。"""
    from protocol import decode_type5, TYPE_ZLIB_JSON, TYPE_XOR_STR
    if f.type == TYPE_ZLIB_JSON:
        return parse_zlib(f.payload), "zlib"
    if f.type == 2:
        return f.payload, "raw"
    if f.type == TYPE_XOR_STR:
        return decode_type5(f.raw[12:]).encode("utf-8"), "xor"
    return None, ""


def cb(pkt):
    global saved
    if not (pkt.haslayer(IP) and pkt.haslayer(TCP) and pkt.haslayer(Raw)):
        return
    ip, tcp = pkt[IP], pkt[TCP]
    key = (ip.src, int(tcp.sport), ip.dst, int(tcp.dport))
    for raw in reasm.feed(key, bytes(pkt[Raw].load)):
        try:
            f = parse_frame(raw)
        except Exception:
            continue
        if f is None or (want and f.cmd_id not in want):
            continue
        data, kind = decode_payload(f)
        if data is None:
            continue
        if saved >= MAX_FILES:
            continue
        saved += 1
        fn = DUMP_DIR / f"cmd{f.cmd_id}_{int(time.time())}_{saved}.json"
        try:
            txt = data.decode("utf-8")
            parsed = json.loads(txt)
            fn.write_text(json.dumps(parsed, ensure_ascii=False, indent=1), encoding="utf-8")
            shape = type(parsed).__name__
            if isinstance(parsed, list):
                shape += f"[{len(parsed)}]"
                first = json.dumps(parsed[0], ensure_ascii=False)[:180] if parsed else ""
            else:
                first = json.dumps(parsed, ensure_ascii=False)[:180]
            print(f"[转储] cmd={f.cmd_id}({kind}) {len(data)}B -> {fn.name}  形状={shape}  首元素={first}")
        except Exception as e:
            fn2 = DUMP_DIR / f"cmd{f.cmd_id}_{int(time.time())}_{saved}.bin"
            fn2.write_bytes(data)
            print(f"[转储] cmd={f.cmd_id}({kind}) {len(data)}B 非JSON({e}) -> {fn2.name}")


def main():
    global want
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", required=True)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--cmds", default="", help="只转储这些协议号，逗号分隔；空=全部")
    ap.add_argument("--filter", default="tcp and src port 8001")
    args = ap.parse_args()
    if args.cmds:
        want = {int(x) for x in args.cmds.split(",") if x.strip()}
    print(f"[转储] 网卡 {args.iface}，协议号 {sorted(want) or '全部'}，{args.duration} 秒...")
    sniff(filter=args.filter, iface=args.iface, prn=cb, store=False, timeout=args.duration)
    print(f"[转储] 完成，共保存 {saved} 个文件 -> {DUMP_DIR}")


if __name__ == "__main__":
    main()
