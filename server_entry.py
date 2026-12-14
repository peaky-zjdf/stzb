# -*- coding: utf-8 -*-
"""率土之滨军功系统 · 一键启动入口
打包为 JungongServer.exe 后双击即用：
  - 数据库持久化在 exe 同级 data/jungong.db
  - 自动放行防火墙 8787（尽力而为）
  - 自动打开浏览器面板
  - 控制台显示局域网地址（盟友采集端填这个地址）
"""
from __future__ import annotations

import os
import socket
import subprocess
import sys
import threading
import webbrowser


def exe_dir() -> str:
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def lan_ip() -> str:
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except OSError:
        return "127.0.0.1"


def main() -> None:
    here = exe_dir()

    # 让 server/app.py 可导入（开发模式：源码在 server/；打包模式：隐藏导入已内置）
    sys.path.insert(0, os.path.join(here, "server"))
    import app as appmod  # noqa: E402

    # 数据库持久化在 exe 旁边（重装/换目录不丢数据）
    data_dir = os.path.join(here, "data")
    os.makedirs(data_dir, exist_ok=True)
    db_path = os.path.join(data_dir, "jungong.db")

    # 可选配置：exe 同级 server_config.json（{"token": "...", "port": ...}）
    token = "stzb-jungong-2026"
    port = 8787
    cfg_path = os.path.join(here, "server_config.json")
    if os.path.exists(cfg_path):
        try:
            import json
            with open(cfg_path, encoding="utf-8") as f:
                cfg = json.load(f)
            token = cfg.get("token", token)
            port = int(cfg.get("port", port))
        except Exception:
            pass

    # 防火墙放行（best-effort，无管理员权限时静默跳过）
    try:
        subprocess.run(
            ["netsh", "advfirewall", "firewall", "add", "rule",
             "name=JungongServer 8787", "dir=in", "action=allow",
             "protocol=TCP", f"localport={port}"],
            capture_output=True, timeout=10)
    except Exception:
        pass

    ip = lan_ip()
    print("=" * 52)
    print("  率土之滨军功系统 · 服务器已启动")
    print(f"  本机面板:   http://127.0.0.1:{port}")
    print(f"  局域网访问: http://{ip}:{port}   ← 盟友采集端填这个")
    print(f"  数据库:     {db_path}")
    print("  关闭本窗口即停止服务器")
    print("=" * 52)

    threading.Timer(1.5, lambda: webbrowser.open(f"http://127.0.0.1:{port}")).start()

    sys.argv = ["app", "--host", "0.0.0.0", "--port", str(port),
                "--token", token, "--db", db_path]
    appmod.main()


if __name__ == "__main__":
    main()
