@echo off
rem Evening update, run by the Windows scheduled task "MTF bot paper update".
cd /d "%~dp0"
echo Started %date% %time% > output\update.log
python -m mtfbot fetch --source bhavcopy >> output\update.log 2>&1 && python -m mtfbot paper >> output\update.log 2>&1
if errorlevel 1 (
  echo FAILED %date% %time% >> output\update.log
  exit /b 1
)
echo Finished OK %date% %time% >> output\update.log
