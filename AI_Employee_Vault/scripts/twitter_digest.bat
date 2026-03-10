@echo off
REM Twitter Daily Digest — Gold Tier
REM Runs via Windows Task Scheduler at 7 AM daily
REM Generates /Briefings/Twitter_Daily_<date>.md

cd /d D:\AI_Employee_Vault
python Skills\Twitter_Agent\twitter_watcher.py
echo Twitter digest completed at %date% %time%
