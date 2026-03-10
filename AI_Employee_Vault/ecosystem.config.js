/**
 * PM2 Ecosystem Configuration — Gold Tier
 *
 * Manages all long-running watcher and router processes.
 *
 * Usage:
 *   pm2 start ecosystem.config.js     # Start all processes
 *   pm2 list                          # View process status
 *   pm2 logs                          # View all logs
 *   pm2 save                          # Persist process list
 *   pm2 startup                       # Auto-start on boot
 *   pm2 stop all                      # Stop all processes
 *   pm2 restart all                   # Restart all processes
 */

module.exports = {
  apps: [
    {
      name: "file-watcher",
      script: "Skills/File_System_Watcher/fs_watcher.py",
      interpreter: "python",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        VAULT_PATH: __dirname,
      },
    },
    {
      name: "gmail-watcher",
      script: "Skills/Gmail_Watcher/gmail_watcher.py",
      interpreter: "python",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 10000,
      env: {
        VAULT_PATH: __dirname,
      },
    },
    {
      name: "approval-gate",
      script: "Skills/Approval_Gate/approval_gate.py",
      interpreter: "python",
      args: "--watch",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        VAULT_PATH: __dirname,
      },
    },
    {
      name: "approval-watcher",
      script: "Skills/Approval_Watcher/approval_watcher.py",
      interpreter: "python",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        VAULT_PATH: __dirname,
      },
    },
    {
      name: "domain-router",
      script: "Skills/Cross_Domain_Router/router.py",
      interpreter: "python",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 10,
      restart_delay: 5000,
      env: {
        VAULT_PATH: __dirname,
      },
    },
    {
      name: "watchdog-gold",
      script: "scripts/watchdog_gold.py",
      interpreter: "python",
      args: "--watch",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 5,
      restart_delay: 10000,
      env: {
        VAULT_PATH: __dirname,
        WATCHDOG_POLL_INTERVAL: "60",
      },
    },
    {
      name: "social-monitor",
      script: "Skills/Social_Media_Agent/social_monitor.py",
      interpreter: "python",
      args: "--watch",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 5,
      restart_delay: 10000,
      cron_restart: "0 */6 * * *",
      env: {
        VAULT_PATH: __dirname,
        SOCIAL_DRY_RUN: "true",
      },
    },
    {
      name: "twitter-watcher",
      script: "Skills/Twitter_Agent/twitter_watcher.py",
      interpreter: "python",
      args: "--watch",
      cwd: __dirname,
      watch: false,
      autorestart: true,
      max_restarts: 5,
      restart_delay: 10000,
      cron_restart: "0 */2 * * *",
      env: {
        VAULT_PATH: __dirname,
        TWITTER_DRY_RUN: "true",
      },
    },
  ],
};
