# -*- coding: utf-8 -*-
"""
流量侦察：在所有网卡上抓 TCP 流量并按流聚合，找出率土之滨游戏服的通信端口，
并用协议特征（帧长/类型字节/zlib头）自动识别我们的协议。

用法: python capture/recon_flows.py [秒数，默认30]
"""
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

conf.use_pcap = True

flows = {}          # key -> [packets, bytes, first_payload_hex, proto_hits]
proto_hits = {}     # 命中我们协议特征的流


def looks_like_ours(p: bytes) -> str:
    """判断一段载荷是否符合率土协议帧特征，返回命中的描述。"""
    if len(p) >= 18:
        size = int.from_bytes(p[0:4], "big")
        cmd = int.from_bytes(p[4:8], "big")
        t = p[12]
        if size == len(p) - 4 and t in (2, 3, 5) and 0 < cmd < 70000:
            desc = f"完整帧 cmd={cmd} type={t}"
            if t == 3 and p[17:19] == b"\x78\x9c":
                desc += " + zlib ✓"
            return desc
        # 分片帧：只要 type 字节和 zlib 头对得上也标记
        if t in (2, 3, 5) and (t != 3 or p[17:19] == b"\x78\x9c"):
            return f"疑似帧(分片) cmd={cmd} type={t}"
    return ""


def cb(pkt):
    if not (pkt.haslayer(IP) and pkt.haslayer(TCP) and pkt.haslayer(Raw)):
        return
    ip, tcp = pkt[IP], pkt[TCP]
    key = (ip.src, int(tcp.sport), ip.dst, int(tcp.dport))
    pl = bytes(pkt[Raw].load)
    e = flows.setdefault(key, [0, 0, "", 0])
    e[0] += 1
    e[1] += len(pl)
    if not e[2]:
        e[2] = pl[:24].hex()
        hit = looks_like_ours(pl)
        if hit:
            e[3] += 1
            proto_hits[key] = hit


def main():
    secs = int(sys.argv[1]) if len(sys.argv) > 1 else 30
    ifaces = list(conf.ifaces.keys())
    print(f"[侦察] 在 {len(ifaces)} 块网卡上抓 TCP+UDP 流量，{secs} 秒...")
    sniff(filter="tcp or udp", iface=ifaces, prn=cb, store=False, timeout=secs)

    print(f"\n[侦察] 共 {len(flows)} 条流（有载荷的），按流量排序 TOP 30：")
    print(f"{'包':>5} {'字节':>9}  {'源':<26} -> {'目标':<26} 首载荷")
    for key, (pkts, byts, hx, hits) in sorted(flows.items(), key=lambda x: -x[1][1])[:30]:
        src = f"{key[0]}:{key[1]}"
        dst = f"{key[2]}:{key[3]}"
        mark = " ★" if key in proto_hits else ""
        print(f"{pkts:>5} {byts:>9}  {src:<26} -> {dst:<26} {hx[:40]}{mark}")

    print("\n[侦察] 命中率土协议特征的流：")
    if proto_hits:
        for key, desc in proto_hits.items():
            print(f"  {key[0]}:{key[1]} -> {key[2]}:{key[3]}   {desc}")
    else:
        print("  （无）—— 游戏可能没在推数据，进游戏点开【同盟成员】或【战报】再测")


if __name__ == "__main__":
    main()
