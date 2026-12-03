@echo off
rem CI-only browser-open recorder (GR_OPEN_CMD seam): appends the URL to GR_OPEN_LOG.
>>"%GR_OPEN_LOG%" echo %~1
exit /b 0
