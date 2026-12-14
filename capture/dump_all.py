#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""全协议转储：抓取所有 8001 帧（任意 cmdId），落盘 raw + 解码 JSON。

用途：地图/城池数据侦察。配合用户在游戏内操作（开大地图、拖动、点城池/关卡、
开天下大势/州府界面），之后分析各 cmd 载荷找城池清单（name+wid/type/level）。

用法:
  python capture/dump_all.py --iface "\Device\NPF_{...}" --seconds 120
输出: research/dumps/map_recon/
"""
import argparse
import json
import sys
import time
import zlib
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from protocol import (  # noqa: E402
    TYPE_XOR_STR,
    TYPE_ZLIB_JSON,
    StreamReassembler,
    decode_type5,
    parse_frame,
    parse_zlib,
)

from scapy.all import conf, sniff, IP, TCP, Raw  # noqa: E402

conf.use_pcap = True


def decode_payload(f):
    """按类型解码负载：3=zlib JSON, 2=裸 JSON, 5=XOR 混淆字符串。"""
    if f.type == TYPE_ZLIB_JSON:
        data = parse_zlib(f.payload)
    elif f.type == 2:
        data = f.payload
    elif f.type == TYPE_XOR_STR:
        data = decode_type5(f.raw[12:]).encode("utf-8")
    else:
        return None, ""
    try:
        return json.loads(data.decode("utf-8")), "json"
    except Exception:
        return data, "bin"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--iface", required=True)
    ap.add_argument("--seconds", type=int, default=120)
    ap.add_argument("--dst-ip", default="45.253.243.238")
    ap.add_argument("--port", type=int, default=8001)
    ap.add_argument("--outdir", default=str(Path(__file__).resolve().parent.parent
                                             / "research" / "dumps" / "map_recon"))
    args = ap.parse_args()

    out = Path(args.outdir)
    out.mkdir(parents=True, exist_ok=True)

    frames_meta = []
    counts = Counter()
    t0 = time.time()
    reasm = StreamReassembler()

    def handle(raw):
        try:
            f = parse_frame(raw)
        except Exception:
            return
        if f is None:
            return
        counts[f.cmd_id] += 1
        rec = {"cmd": f.cmd_id, "type": f.type, "len": len(raw), "ts": time.time()}
        try:
            data, kind = decode_payload(f)
            rec["kind"] = kind
            if kind == "json":
                fn = out / f"cmd{f.cmd_id}_{int(t0)}_{counts[f.cmd_id]}.json"
                fn.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            else:
                fn = out / f"cmd{f.cmd_id}_{int(t0)}_{counts[f.cmd_id]}.bin"
                fn.write_bytes(data or raw)
                rec["bin"] = True
        except Exception:
            fn = out / f"cmd{f.cmd_id}_{int(t0)}_{counts[f.cmd_id]}.bin"
            fn.write_bytes(bytes(raw))
            rec["bin"] = True
        frames_meta.append(rec)

    def on_pkt(pkt):
        if pkt.haslayer(TCP) and pkt.haslayer(Raw):
            if pkt[IP].src == args.dst_ip and pkt[TCP].sport == args.port:
                key = (pkt[IP].src, pkt[TCP].sport, pkt[IP].dst, pkt[TCP].dport)
                for raw in reasm.feed(key, bytes(pkt[Raw].load)):
                    handle(raw)

    print(f"[*] 全协议转储启动: iface={args.iface} 时长={args.seconds}s -> {out}")
    sniff(iface=args.iface,
          filter=f"tcp and src port {args.port}",
          prn=on_pkt,
          timeout=args.seconds)

    meta = {"counts": dict(counts), "frames": frames_meta}
    (out / "manifest.json").write_text(
        json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    print("[*] 完成。cmd 帧数统计:")
    for cmd, n in counts.most_common():
        print(f"    cmd {cmd}: {n} 帧")
    total = sum(counts.values())
    print(f"    合计 {total} 帧 -> {out}")


if __name__ == "__main__":
    main()
