@echo off
rem Usage:  report.bat write jobs\mini      (same commands as python -m report_agent.cli)
cd /d "%~dp0"
python -m report_agent.cli %*
