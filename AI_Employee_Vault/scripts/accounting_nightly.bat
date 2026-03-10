@echo off
REM Accounting Nightly Check — Gold Tier
REM Runs via Windows Task Scheduler at 11 PM daily
REM Generates /Accounting/Current_Month.md and flags overdue invoices

cd /d D:\AI_Employee_Vault
python Skills\Odoo_Accounting\accounting_watcher.py
echo Accounting check completed at %date% %time%
