@echo off
chcp 65001 >nul
cd /d "%~dp0"
set PORT=8090

echo ============================================
echo   htmlDesigner 本地服务
echo   http://127.0.0.1:%PORT%/index.html
echo   （关掉这个窗口即停止服务）
echo ============================================
echo.

where python >nul 2>nul
if %errorlevel%==0 (
  start "" http://127.0.0.1:%PORT%/index.html
  python -m http.server %PORT% --bind 127.0.0.1
  goto :eof
)

where py >nul 2>nul
if %errorlevel%==0 (
  start "" http://127.0.0.1:%PORT%/index.html
  py -m http.server %PORT% --bind 127.0.0.1
  goto :eof
)

if exist "C:\php\php.exe" (
  start "" http://127.0.0.1:%PORT%/index.html
  "C:\php\php.exe" -S 127.0.0.1:%PORT% -t .
  goto :eof
)

echo 没找到 python / py / php。
echo 直接双击 index.html 也能用 —— 只是「预览」面板的内部状态读取会受 file:// 限制（渲染与脚本执行本身正常）。
pause
