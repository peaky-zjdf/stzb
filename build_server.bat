@echo off
REM 构建一键启动服务器 JungongServer.exe（需已安装 Python + PyInstaller）
cd /d "%~dp0"
python -m PyInstaller --onefile --console --name JungongServer ^
  --paths server ^
  --hidden-import app --hidden-import db --hidden-import rules ^
  --add-data "%~dp0server\templates;templates" ^
  --add-data "%~dp0server\static;static" ^
  --distpath dist_server --workpath build_server_tmp --specpath build_server_tmp ^
  server_entry.py
if exist dist_server\JungongServer.exe (
  echo.
  echo [OK] 构建完成: dist_server\JungongServer.exe
  echo      双击即可启动服务器（数据库在 exe 旁 data\jungong.db）
) else (
  echo [FAIL] 构建失败，请检查上方报错
)
pause
