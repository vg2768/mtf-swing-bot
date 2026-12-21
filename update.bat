@echo off
rem Evening update, run by the Windows scheduled task "MTF bot paper update".
rem Fetches prices, updates the paper tests, then saves the results to Git and pushes them to GitHub.
cd /d "%~dp0"
set GCM_INTERACTIVE=never
set GIT_TERMINAL_PROMPT=0
echo Started %date% %time% > output\update.log
python -m mtfbot fetch --source bhavcopy >> output\update.log 2>&1 && python -m mtfbot paper >> output\update.log 2>&1
if errorlevel 1 goto failed
git add output docs >> output\update.log 2>&1
git diff --cached --quiet || git commit -q -m "Record paper test results (update of %date%)" >> output\update.log 2>&1
if errorlevel 1 goto failed
git push -q origin main >> output\update.log 2>&1
if errorlevel 1 goto failed
echo Finished OK %date% %time% >> output\update.log
exit /b 0
:failed
echo FAILED %date% %time% >> output\update.log
exit /b 1
