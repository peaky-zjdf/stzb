@echo off
chcp 65001 >nul
title 率土之滨军功 · 采集端
cd /d "%~dp0"

echo ==============================================
echo   率土之滨军功 · 采集端一键启动
echo ==============================================

REM ---- 1. 检测 Npcap 抓包驱动 ----
if not exist "%SystemRoot%\System32\Npcap\Npcap.sys" (
  echo [X] 未检测到 Npcap 驱动（抓包必需，免费）
  echo     即将打开下载页，请安装时务必勾选
  echo     "Install in WinPcap API-compatible Mode"
  start https://npcap.com/#download
  echo.
  echo 装完后重新双击本脚本。
  pause
  exit /b 1
)
echo [OK] Npcap 驱动已安装

REM ---- 2. 首次运行：填写服务器地址 ----
if exist agent_config.json goto :skip_cfg
echo.
echo [首次运行] 请填写军功服务器地址（管理员面板上显示的"局域网访问"地址）
set /p SERVER_IP=服务器 IP（如 192.168.1.100，默认 127.0.0.1）:
if "%SERVER_IP%"=="" set SERVER_IP=127.0.0.1
set /p SERVER_TOKEN=令牌（直接回车用默认 stzb-jungong-2026）:
if "%SERVER_TOKEN%"=="" set SERVER_TOKEN=stzb-jungong-2026
(
echo {
echo   "server_url": "http://%SERVER_IP%:8787",
echo   "token": "%SERVER_TOKEN%",
echo   "iface": "",
echo   "bpf_filter": "tcp and src port 8001",
echo   "upload_interval_sec": 5,
echo   "upload_max_batch": 500
echo }
) > agent_config.json
echo [OK] 配置已保存到 agent_config.json
:skip_cfg

REM ---- 3. 启动采集（开着游戏/MuMu 即可，数据自动上报）----
echo.
echo [启动] 开始采集。保持本窗口开着，游戏在线即自动记录。
echo        关闭本窗口 = 停止采集。
echo.
StzbCapture.exe
pause
