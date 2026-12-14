# -*- coding: utf-8 -*-
"""
协议号侦察：统计 8001 流上所有帧的 cmdId/类型/大小/时间分布，
用于定位战报等数据所在的真实协议号（版本演进后协议号可能变化）。

用法: python capture/cmd_survey.py --iface <网卡> --duration 60
"""
import argparse
import collections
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
from protocol import StreamReassembler, parse_frame  # noqa: E402

conf.use_pcap = True

stats = {}            # cmdId -> [次数, 总字节, type集合, 首见, 末见]
samples = {}          # cmdId -> 首帧前32字节hex
events = []           # 时间线: (t, cmdId, size, type)
reasm = StreamReassembler()
t0 = time.time()


def cb(pkt):
    if not (pkt.haslayer(IP) and pkt.haslayer(TCP) and pkt.haslayer(Raw)):
        return
    ip, tcp = pkt[IP], pkt[TCP]
    key = (ip.src, int(tcp.sport), ip.dst, int(tcp.dport))
    for raw in reasm.feed(key, bytes(pkt[Raw].load)):
        try:
            f = parse_frame(raw)
        except Exception:
            continue
        if f is None:
            continue
        e = stats.setdefault(f.cmd_id, [0, 0, set(), None, None])
        e[0] += 1
        e[1] += len(raw)
        e[2].add(f.type)
        now = time.time()
        if e[3] is None:
            e[3] = now
            samples[f.cmd_id] = raw[:32].hex()
        e[4] = now
        events.append((int(now - t0), f.cmd_id, len(raw), f.type))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", required=True)
    ap.add_argument("--duration", type=int, default=60)
    ap.add_argument("--filter", default="tcp and src port 8001")
    args = ap.parse_args()

    print(f"[cmd侦察] 网卡 {args.iface}，过滤器「{args.filter}」，{args.duration} 秒...")
    sniff(filter=args.filter, iface=args.iface, prn=cb, store=False, timeout=args.duration)

    print(f"\n共解析 {len(events)} 帧，协议号分布（按字节量排序）：")
    print(f"{'cmdId':>8} {'次数':>5} {'字节':>9} {'类型':<8} {'首现(s)':>8} {'末现(s)':>8}  首帧头")
    for cmd, (n, byts, types, first, last) in sorted(stats.items(), key=lambda x: -x[1][1]):
        print(f"{cmd:>8} {n:>5} {byts:>9} {str(sorted(types)):<8} "
              f"{first - t0:>8.1f} {last - t0:>8.1f}  {samples.get(cmd, '')[:40]}")

    print("\n时间线（秒, cmdId, 大小, 类型）：")
    for e in events[:80]:
        print(" ", e)


if __name__ == "__main__":
    main()
