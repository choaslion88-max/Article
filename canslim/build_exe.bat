@echo off
REM Windows에서 직접 exe 빌드 (Python 3.11~3.12 설치 필요)
cd /d %~dp0
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name CANSLIM_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg app.py
python -m PyInstaller --noconfirm --onefile --windowed --name Earnings_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg es_app.py
python -m PyInstaller --noconfirm --onefile --windowed --name Leaders_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg ld_app.py
echo.
echo 완료: dist\CANSLIM_Screener.exe, dist\Earnings_Screener.exe, dist\Leaders_Screener.exe
pause
