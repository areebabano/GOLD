@echo off
REM ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
REM  CEO Briefing — Gold Tier (Ralph Wiggum Launcher)
REM  Schedule: Sunday at 11:00 PM via Windows Task Scheduler
REM  Uses start_ralph_task.py to create state file + launch Claude
REM ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

set VAULT_DIR=D:\AI_Employee_Vault
set LOG_FILE=%VAULT_DIR%\Logs\cron-briefing.log

echo === CEO Briefing Gold Run: %date% %time% === >> "%LOG_FILE%"

cd /d "%VAULT_DIR%"

REM ── Step 1: Run accounting watcher for fresh financial data ──────────
echo [1/3] Running accounting watcher... >> "%LOG_FILE%"
python "%VAULT_DIR%\Skills\Odoo_Accounting\accounting_watcher.py" >> "%LOG_FILE%" 2>&1

REM ── Step 2: Run daily briefing for fresh dashboard data ──────────────
echo [2/3] Running daily briefing... >> "%LOG_FILE%"
python "%VAULT_DIR%\Skills\Daily_Briefing\daily_briefing.py" >> "%LOG_FILE%" 2>&1

REM ── Step 3: Calculate Monday date and launch Ralph Wiggum ────────────
REM  Get next Monday's date (briefing is FOR the coming week)
REM  PowerShell one-liner to get next Monday in YYYY-MM-DD format
echo [3/3] Launching CEO Briefing via Ralph Wiggum... >> "%LOG_FILE%"

for /f %%d in ('powershell -NoProfile -Command "(Get-Date).AddDays(1).ToString('yyyy-MM-dd')"') do set MONDAY_DATE=%%d

set BRIEFING_FILE=%MONDAY_DATE%_Monday_CEO_Briefing.md

echo Target briefing: %BRIEFING_FILE% >> "%LOG_FILE%"

python "%VAULT_DIR%\scripts\start_ralph_task.py" "Generate Gold Tier CEO Briefing following .claude/skills/ceo-briefing/SKILL.md. The reporting period is the last 7 days. Save the briefing to /Briefings/%BRIEFING_FILE%. Read all data sources listed in the skill file. Complete all 6 steps with checkpoints. Output <TASK_COMPLETE> when done." "%BRIEFING_FILE%" --max 10 >> "%LOG_FILE%" 2>&1

echo === Completed: %date% %time% === >> "%LOG_FILE%"
