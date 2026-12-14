@echo off
chcp 65001 >nul
title 军功服务器 · 开机自启管理
cd /d "%~dp0"

echo ==============================================
echo   军功服务器 · 开机自启
echo ==============================================
echo   1. 安装开机自启（开机自动启动服务器）
echo   2. 取消开机自启
echo   3. 退出
echo ==============================================
set /p CHOICE=请选择 [1/2/3]:
if "%CHOICE%"=="1" goto :on
if "%CHOICE%"=="2" goto :off
exit /b

:on
schtasks /create /tn "JungongServer军功服务器" /tr "\"%~dp0JungongServer.exe\"" /sc onlogon /rl highest /f >nul 2>&1
if errorlevel 1 (
  echo [X] 创建失败 —— 请右键「以管理员身份运行」本脚本
) else (
  echo [OK] 已安装开机自启
)
pause & exit /b

:off
schtasks /delete /tn "JungongServer军功服务器" /f >nul 2>&1
echo [OK] 已取消开机自启
pause & exit /b
