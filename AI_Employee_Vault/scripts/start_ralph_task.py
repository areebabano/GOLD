#!/usr/bin/env python3
"""
Ralph Wiggum Task Launcher — Gold Tier
━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

Creates a state file (.claude/hooks/current_task.json) and launches
Claude Code with the given prompt. The stop hook (check_tasks.sh) will
keep Claude running until the completion file appears or max iterations hit.

Usage:
    python scripts/start_ralph_task.py "Run the ceo-briefing skill" "2026-03-09_Monday_Briefing.md"
    python scripts/start_ralph_task.py "Process all invoices" "invoices_done.md" --max 15
    python scripts/start_ralph_task.py --status          # show current task state
    python scripts/start_ralph_task.py --cancel          # remove state file (allow stop)

The completion_file is the filename (not path) that the task must produce
in /Done/, /Briefings/, or /In_Progress/ to signal completion.
"""

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

VAULT = Path(__file__).resolve().parents[1]
HOOKS_DIR = VAULT / ".claude" / "hooks"
STATE_FILE = HOOKS_DIR / "current_task.json"
IN_PROGRESS = VAULT / "In_Progress"


def create_state(prompt: str, completion_file: str, max_iterations: int = 10) -> dict:
    """Create the state file that drives the stop hook."""
    state = {
        "prompt": prompt,
        "completion_file": completion_file,
        "iteration": 0,
        "max_iterations": max_iterations,
        "started": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }

    HOOKS_DIR.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, indent=2), encoding="utf-8")
    return state


def show_status():
    """Print current task state."""
    if not STATE_FILE.exists():
        print("[RALPH] No active task. Stop hook will allow exit.")
        return

    state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
    print("[RALPH] Active task:")
    print(f"  Prompt:          {state.get('prompt', '—')}")
    print(f"  Completion file: {state.get('completion_file', '—')}")
    print(f"  Iteration:       {state.get('iteration', 0)} / {state.get('max_iterations', 10)}")
    print(f"  Started:         {state.get('started', '—')}")

    # Check if completion file exists
    comp = state.get("completion_file", "")
    if comp:
        for d in [VAULT / "Done", VAULT / "Briefings", IN_PROGRESS]:
            if (d / comp).exists():
                print(f"  Status:          COMPLETE (found at {d / comp})")
                return
    print("  Status:          IN PROGRESS")


def cancel_task():
    """Remove state file to allow Claude to stop."""
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        STATE_FILE.unlink()
        print(f"[RALPH] Cancelled task: {state.get('prompt', '—')}")
        print("[RALPH] Stop hook will now allow exit.")
    else:
        print("[RALPH] No active task to cancel.")


def launch_claude(prompt: str):
    """Launch Claude Code with the task prompt."""
    print(f"[RALPH] Launching Claude Code...")
    print(f"[RALPH] Prompt: {prompt}")
    print(f"[RALPH] State file: {STATE_FILE}")
    print()

    try:
        result = subprocess.run(
            ["claude", "--print", prompt],
            cwd=str(VAULT),
            shell=True,
        )
        return result.returncode
    except FileNotFoundError:
        print("[RALPH] Error: 'claude' command not found. Is Claude Code installed?")
        return 1
    except KeyboardInterrupt:
        print("\n[RALPH] Interrupted by user.")
        return 130


def main():
    parser = argparse.ArgumentParser(
        description="Ralph Wiggum Task Launcher — Gold Tier",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python start_ralph_task.py "Run the ceo-briefing skill" "2026-03-09_Monday_Briefing.md"
  python start_ralph_task.py "Process overdue invoices" "invoices_complete.md" --max 15
  python start_ralph_task.py --status
  python start_ralph_task.py --cancel
        """,
    )

    parser.add_argument("prompt", nargs="?", help="Task prompt for Claude")
    parser.add_argument("completion_file", nargs="?", help="Filename that signals task completion")
    parser.add_argument("--max", type=int, default=10, help="Max iterations before timeout (default: 10)")
    parser.add_argument("--status", action="store_true", help="Show current task state")
    parser.add_argument("--cancel", action="store_true", help="Cancel current task (remove state file)")
    parser.add_argument("--no-launch", action="store_true", help="Create state file only, don't launch Claude")

    args = parser.parse_args()

    # Status check
    if args.status:
        show_status()
        return

    # Cancel
    if args.cancel:
        cancel_task()
        return

    # Validate required args for launch
    if not args.prompt or not args.completion_file:
        parser.error("Both 'prompt' and 'completion_file' are required to launch a task.")

    # Check for existing active task
    if STATE_FILE.exists():
        state = json.loads(STATE_FILE.read_text(encoding="utf-8"))
        print(f"[RALPH] WARNING: An active task already exists:")
        print(f"  Prompt: {state.get('prompt', '—')}")
        print(f"  Iteration: {state.get('iteration', 0)} / {state.get('max_iterations', 10)}")
        print()
        answer = input("Overwrite and start new task? [y/N]: ").strip().lower()
        if answer != "y":
            print("[RALPH] Aborted. Use --cancel to remove the existing task first.")
            sys.exit(1)

    # Create state file
    state = create_state(args.prompt, args.completion_file, args.max)
    print(f"[RALPH] State file created: {STATE_FILE}")
    print(f"  Prompt:          {state['prompt']}")
    print(f"  Completion file: {state['completion_file']}")
    print(f"  Max iterations:  {state['max_iterations']}")
    print(f"  Started:         {state['started']}")
    print()

    if args.no_launch:
        print("[RALPH] --no-launch: State file created. Claude will loop on next run.")
        return

    # Launch Claude
    rc = launch_claude(args.prompt)

    # Post-run status
    print()
    show_status()
    sys.exit(rc)


if __name__ == "__main__":
    main()
