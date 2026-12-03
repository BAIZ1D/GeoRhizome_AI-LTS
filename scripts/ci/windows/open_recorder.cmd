@echo off
rem CI-only browser-open recorder (GR_OPEN_CMD seam): appends the URL to GR_OPEN_LOG and echoes a
rem marker into the launcher output so CI can check it came right after the success line.
>>"%GR_OPEN_LOG%" echo %~1
echo [OPEN] %~1
exit /b 0
