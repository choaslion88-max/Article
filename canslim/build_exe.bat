@echo off
REM Windows에서 직접 exe 빌드 (Python 3.11~3.12 설치 필요)
cd /d %~dp0
python -m pip install -r requirements.txt pyinstaller
python -m PyInstaller --noconfirm --onefile --windowed --name CANSLIM_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg app.py
python -m PyInstaller --noconfirm --onefile --windowed --name EarningsMomentum_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg em_app.py
python -m PyInstaller --noconfirm --onefile --windowed --name EarningsInflection_Screener ^
  --collect-all yfinance --collect-all curl_cffi --collect-all FinanceDataReader ^
  --collect-data certifi --hidden-import matplotlib.backends.backend_tkagg ei_app.py
echo.
echo 완료: dist\CANSLIM_Screener.exe, dist\EarningsMomentum_Screener.exe, dist\EarningsInflection_Screener.exe
pause
