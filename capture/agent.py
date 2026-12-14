# -*- coding: utf-8 -*-
"""
率土之滨军功系统 · 采集端（打包为单个 exe 分发给盟友）
========================================================
原理：登录游戏后，游戏服(源端口 8001)持续向客户端推送明文协议数据。
本工具用 Npcap 被动监听这些数据，解析出 主公簿/同盟成员/同盟战报，
批量上报到军功服务器。不修改任何游戏数据，纯只读监听。

功能:
  - 实时抓包（Npcap），TCP 流重组，大包分片不再丢
  - 断网缓存：上报失败先落盘 spool.jsonl，恢复后自动补传
  - 离线重放：--replay xx.pcap 可把抓到的包重新解析上报（便于补数据/调试）

用法:
  python capture/agent.py --server http://服务器IP:8787 --token stzb-jungong-2026
  python capture/agent.py --list-ifaces            # 查看网卡
  python capture/agent.py --replay test.pcap       # 离线重放
  python capture/agent.py --iface "Npcap Loopback Adapter" --duration 60   # 抓 60 秒
"""
from __future__ import annotations

import argparse
import json
import os
import queue
import sys
import threading
import time
import uuid
from pathlib import Path

# Npcap 的 wpcap.dll 安装在 System32\Npcap（不在默认 DLL 搜索路径），先加进来
_Npcap_DIR = r"C:\Windows\System32\Npcap"
if os.path.isdir(_Npcap_DIR):
    try:
        os.add_dll_directory(_Npcap_DIR)
    except (OSError, AttributeError):
        pass
    os.environ["PATH"] = _Npcap_DIR + os.pathsep + os.environ.get("PATH", "")

if getattr(sys, "frozen", False):
    # PyInstaller 打包后：配置/缓存/协议库都放在 exe 同级目录
    APP_DIR = Path(sys.argv[0]).resolve().parent
    sys.path.insert(0, str(APP_DIR))
else:
    APP_DIR = Path(__file__).resolve().parent
    sys.path.insert(0, str(APP_DIR.parent))

from protocol import StreamReassembler, handle_frame  # noqa: E402

BASE_DIR = APP_DIR
CONFIG_PATH = BASE_DIR / "agent_config.json"
SPOOL_PATH = BASE_DIR / "spool.jsonl"

DEFAULT_CONFIG = {
    "server_url": "http://127.0.0.1:8787",
    "token": "stzb-jungong-2026",
    "iface": "",                 # 留空自动选择（有流量的网卡 / Npcap Loopback）
    "bpf_filter": "tcp and src port 8001",
    "upload_interval_sec": 5,
    "upload_max_batch": 500,
    "agent_id": "",              # 留空自动生成并持久化
}


class EventQueue:
    """解析事件攒批上传；失败写 spool 落盘补传。"""

    def __init__(self, server_url: str, token: str, agent_id: str,
                 interval: float = 5.0, max_batch: int = 500) -> None:
        self.server_url = server_url.rstrip("/")
        self.token = token
        self.agent_id = agent_id
        self.interval = interval
        self.max_batch = max_batch
        self._q: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._buf: dict = {"reports": [], "members": {}, "book": None, "details": {},
                           "cities": {}, "diplomacy": [], "forts": {}, "scouts": {},
                           "lands": {}}
        self.stats = {"reports": 0, "members": 0, "book": 0, "battle_detail": 0,
                      "city": 0, "sent": 0, "failed": 0}

    def put(self, kind: str, data, raw_json: str = "") -> None:
        with self._lock:
            if kind == "reports":
                for r in data:
                    r = dict(r)
                    r.setdefault("raw_json", json.dumps(r, ensure_ascii=False))
                    self._buf["reports"].append(r)
            elif kind == "members":
                # 按 id 归并：兼容 单帧全量快照 与 多帧分页 两种推送方式
                for m in data:
                    mid = m.get("id")
                    if mid is not None:
                        self._buf["members"][mid] = m
            elif kind == "book":
                self._buf["book"] = data
            elif kind == "battle_detail":
                self._buf["details"][data["battle_id"]] = data
            elif kind == "city":
                self._buf["cities"][data["wid"]] = data
            elif kind == "diplomacy":
                self._buf["diplomacy"] = data
            elif kind == "forts":
                for f in data:
                    self._buf["forts"][f["fort_id"]] = f
            elif kind == "scout":
                for s in (data if isinstance(data, list) else [data]):
                    if s.get("wid"):
                        self._buf["scouts"][s["wid"]] = s
            elif kind == "lands":
                for row in (data if isinstance(data, list) else [data]):
                    if row.get("wid"):
                        self._buf["lands"][row["wid"]] = row
        self._q.put(kind)

    def _pack(self) -> dict | None:
        with self._lock:
            if not (self._buf["reports"] or self._buf["members"] or self._buf["book"]
                    or self._buf["details"] or self._buf["cities"] or self._buf["diplomacy"]
                    or self._buf["forts"] or self._buf["scouts"] or self._buf["lands"]):
                return None
            batch = {
                "agent_id": self.agent_id,
                "ts": int(time.time()),
                "reports": self._buf["reports"][:self.max_batch],
                "members": list(self._buf["members"].values()),
                "book": self._buf["book"],
                "battle_details": list(self._buf["details"].values()),
                "cities": list(self._buf["cities"].values()),
                "diplomacy": self._buf["diplomacy"],
                "forts": list(self._buf["forts"].values()),
                "scouts": list(self._buf["scouts"].values()),
                "lands": list(self._buf["lands"].values()),
            }
            if len(self._buf["reports"]) > self.max_batch:
                self._buf["reports"] = self._buf["reports"][self.max_batch:]
            else:
                self._buf["reports"] = []
            self._buf["members"] = {}
            self._buf["book"] = None
            self._buf["details"] = {}
            self._buf["cities"] = {}
            self._buf["diplomacy"] = []
            self._buf["forts"] = {}
            self._buf["scouts"] = {}
            self._buf["lands"] = {}
            return batch

    def _send(self, batch: dict) -> bool:
        import urllib.request
        body = json.dumps(batch, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(
            self.server_url + "/api/v1/upload", data=body,
            headers={"Content-Type": "application/json", "X-Agent-Token": self.token})
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                ok = json.loads(resp.read().decode("utf-8")).get("code") == 200
        except Exception as e:
            print(f"[采集端] 上报失败: {e}，已缓存待补传")
            self.stats["failed"] += 1
            return False
        if ok:
            self.stats["sent"] += 1
        return ok

    def _spool_write(self, batch: dict) -> None:
        with open(SPOOL_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(batch, ensure_ascii=False) + "\n")

    def _spool_flush(self) -> None:
        if not SPOOL_PATH.exists():
            return
        lines = SPOOL_PATH.read_text(encoding="utf-8").splitlines()
        keep = []
        for line in lines:
            try:
                batch = json.loads(line)
            except json.JSONDecodeError:
                continue
            if not self._send(batch):
                keep.append(line)
        if keep:
            SPOOL_PATH.write_text("\n".join(keep) + "\n", encoding="utf-8")
        else:
            SPOOL_PATH.unlink(missing_ok=True)

    def run(self) -> None:
        last_beat = time.time()
        while True:
            time.sleep(self.interval)
            self._spool_flush()
            batch = self._pack()
            if batch:
                if self._send(batch):
                    last_beat = time.time()
                else:
                    self._spool_write(batch)
            elif time.time() - last_beat > 60:
                # 心跳：无数据也定期上报，面板据此显示「采集端在线」
                if self._send({"agent_id": self.agent_id, "ts": int(time.time()),
                               "reports": [], "members": [], "details": [],
                               "cities": [], "diplomacy": [], "forts": [], "scouts": []}):
                    last_beat = time.time()


class Agent:
    def __init__(self, cfg: dict) -> None:
        self.cfg = cfg
        self.reasm = StreamReassembler()
        self.eq = EventQueue(cfg["server_url"], cfg["token"], cfg["agent_id"],
                             cfg["upload_interval_sec"], cfg["upload_max_batch"])
        self.frames = 0

    # ---- 单包处理：取 TCP 载荷 -> 流重组 -> 协议解析 -> 入队
    def on_packet(self, pkt) -> None:
        try:
            if not pkt.haslayer("TCP") or not pkt.haslayer("Raw"):
                return
            ip = pkt["IP"]
            tcp = pkt["TCP"]
            key = (ip.src, int(tcp.sport), ip.dst, int(tcp.dport))
            for frame in self.reasm.feed(key, bytes(pkt["Raw"].load)):
                self.frames += 1
                ev = handle_frame(frame)
                if ev is None:
                    continue
                self.eq.stats[ev.kind if ev.kind != "book" else "book"] = \
                    self.eq.stats.get(ev.kind, 0) + (len(ev.data) if isinstance(ev.data, list) else 1)
                self.eq.put(ev.kind, ev.data, ev.raw_json)
                n = len(ev.data) if isinstance(ev.data, list) else 1
                print(f"[采集端] 解析 {ev.kind} × {n}")
        except Exception as e:  # 单包异常不影响后续
            print(f"[采集端] 处理数据包异常: {e}")

    # ---- 实时抓包
    def run_live(self, iface: str, duration: float | None = None) -> None:
        from scapy.all import sniff, conf
        conf.use_pcap = True
        print(f"[采集端] 网卡: {iface or '自动'}  过滤器: {self.cfg['bpf_filter']}")
        threading.Thread(target=self.eq.run, daemon=True).start()
        sniff(filter=self.cfg["bpf_filter"], iface=iface or None,
              prn=self.on_packet, store=False,
              timeout=duration if duration and duration > 0 else None)
        # 结束前把没送出去的数据冲刷掉
        batch = self.eq._pack()
        if batch:
            self.eq._send(batch)
        self.eq._spool_flush()
        print(f"[采集端] 抓包结束: 帧 {self.frames}, 统计 {self.eq.stats}")

    # ---- 离线重放 pcap
    def run_replay(self, path: str) -> None:
        from scapy.all import PcapReader
        print(f"[采集端] 重放: {path}")
        with PcapReader(path) as reader:
            for pkt in reader:
                self.on_packet(pkt)
        batch = self.eq._pack()
        if batch:
            self.eq._send(batch)
        self.eq._spool_flush()
        print(f"[采集端] 重放完成: 帧 {self.frames}, 统计 {self.eq.stats}")


def load_config(args) -> dict:
    cfg = dict(DEFAULT_CONFIG)
    if CONFIG_PATH.exists():
        try:
            cfg.update(json.loads(CONFIG_PATH.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            pass
    for k in ("server", "token", "iface"):
        v = getattr(args, k, None)
        if v:
            cfg[{"server": "server_url"}.get(k, k)] = v
    if not cfg["agent_id"]:
        id_file = BASE_DIR / "agent_id.txt"
        if id_file.exists():
            cfg["agent_id"] = id_file.read_text(encoding="utf-8").strip()
        else:
            cfg["agent_id"] = "agent-" + uuid.uuid4().hex[:8]
            id_file.write_text(cfg["agent_id"], encoding="utf-8")
    return cfg


def pick_iface(scapy_ifaces) -> str:
    """默认挑 Npcap Loopback Adapter（MuMu 模拟器同机流量走环回），否则第一个有 IP 的网卡。"""
    names = []
    for i in scapy_ifaces.values():
        names.append(getattr(i, "name", str(i)))
    for n in names:
        if "Loopback" in n or "环回" in n:
            return n
    return names[0] if names else ""


def acquire_single_instance_lock():
    """防双开：文件锁，已有实例运行时本实例直接退出（进程崩溃自动释放锁）。"""
    if os.name != "nt":
        return None
    import msvcrt
    lock_path = BASE_DIR / "capture.lock"
    try:
        fd = os.open(str(lock_path), os.O_RDWR | os.O_CREAT)
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        return fd  # 保持打开直到进程退出（锁随之释放）
    except OSError:
        print("[采集端] 已有另一个采集端实例在运行，本实例退出（避免重复采集）")
        sys.exit(1)


def main() -> None:
    acquire_single_instance_lock()
    ap = argparse.ArgumentParser(description="率土之滨军功采集端")
    ap.add_argument("--server", help="服务器地址 http://ip:port")
    ap.add_argument("--token", help="上报令牌")
    ap.add_argument("--iface", help="网卡名（默认自动）")
    ap.add_argument("--list-ifaces", action="store_true")
    ap.add_argument("--replay", help="离线重放 pcap 文件")
    ap.add_argument("--duration", type=float, default=0, help="抓包时长秒，0=一直抓")
    args = ap.parse_args()

    if args.list_ifaces:
        from scapy.all import conf, get_if_list
        conf.use_pcap = True
        friendly = {str(i): getattr(i, "name", "") for i in conf.ifaces.values()}
        for n in get_if_list():
            print(f" - {n}" + (f"   [{friendly.get(n, '')}]" if friendly.get(n) else ""))
        return

    cfg = load_config(args)
    agent = Agent(cfg)
    print(f"[采集端] 服务端 {cfg['server_url']}  标识 {cfg['agent_id']}")
    if args.replay:
        agent.run_replay(args.replay)
    else:
        try:
            agent.run_live(cfg["iface"] or args.iface or "", args.duration)
        except PermissionError:
            print("[采集端] 需要管理员权限运行（Npcap 抓包）")
        except KeyboardInterrupt:
            print("\n[采集端] 手动停止")


if __name__ == "__main__":
    main()
