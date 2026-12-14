@echo off
rem =====================================================
rem  构建采集端 exe（StzbCapture.exe）
rem  需要: Python 3.10+、pip install pyinstaller scapy
rem =====================================================
cd /d "%~dp0"

echo [1/2] PyInstaller 打包中...
python -m PyInstaller --onefile --console --name StzbCapture ^
    --paths . --distpath dist --workpath build_tmp --specpath build_tmp ^
    capture\agent.py
if errorlevel 1 (
    echo 构建失败！
    exit /b 1
)

echo [2/2] 复制配置文件...
copy /Y capture\agent_config.json dist\agent_config.json >nul

echo.
echo 构建完成: dist\StzbCapture.exe
echo 分发给盟友: 整个 dist\ 目录 + 安装 Npcap + 修改 agent_config.json
pause
