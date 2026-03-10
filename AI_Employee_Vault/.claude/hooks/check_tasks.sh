#!/usr/bin/env bash
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
# Ralph Wiggum Stop Hook — Gold Tier
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#
# State-file driven stop hook for multi-step autonomous workflows.
#
# Exit codes:
#   0 = Allow stop (no active task OR task completed)
#   1 = Block stop + re-inject prompt (task incomplete, continue working)
#   2 = Continue processing (legacy Needs_Action fallback)
#
# State file: .claude/hooks/current_task.json
#   {
#     "prompt": "Run the ceo-briefing skill",
#     "completion_file": "2026-03-09_Monday_Briefing.md",
#     "iteration": 3,
#     "max_iterations": 10,
#     "started": "2026-03-09T23:00:00Z"
#   }
#
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

VAULT_DIR="$(cd "$(dirname "$0")/../.." && pwd)"
STATE_FILE="$VAULT_DIR/.claude/hooks/current_task.json"
DONE_DIR="$VAULT_DIR/Done"
ERRORS_REVIEW="$VAULT_DIR/Errors/Review"
NEEDS_ACTION="$VAULT_DIR/Needs_Action"
IN_PROGRESS="$VAULT_DIR/In_Progress"
MAX_ITERATIONS_DEFAULT=10

# ── Helper: read JSON field (pure bash, no jq dependency) ──────────────────
json_field() {
    local file="$1" field="$2"
    # Extract value for "field": "value" or "field": number
    grep -oP "\"$field\"\s*:\s*\"?\K[^\",}]+" "$file" 2>/dev/null | head -1
}

# ── Mode 1: State-file driven (Gold Tier) ──────────────────────────────────
if [ -f "$STATE_FILE" ]; then
    PROMPT=$(json_field "$STATE_FILE" "prompt")
    COMPLETION_FILE=$(json_field "$STATE_FILE" "completion_file")
    ITERATION=$(json_field "$STATE_FILE" "iteration")
    MAX_ITER=$(json_field "$STATE_FILE" "max_iterations")
    STARTED=$(json_field "$STATE_FILE" "started")

    # Default max iterations
    MAX_ITER=${MAX_ITER:-$MAX_ITERATIONS_DEFAULT}
    ITERATION=${ITERATION:-0}

    # ── Check 1: Did the task produce its completion file? ─────────────
    if [ -n "$COMPLETION_FILE" ]; then
        # Search Done/ and Briefings/ for the completion file
        FOUND=""
        for search_dir in "$DONE_DIR" "$VAULT_DIR/Briefings" "$IN_PROGRESS"; do
            if [ -f "$search_dir/$COMPLETION_FILE" ]; then
                FOUND="$search_dir/$COMPLETION_FILE"
                break
            fi
        done

        if [ -n "$FOUND" ]; then
            # Task complete — clean up silently
            rm -f "$STATE_FILE"
            rm -f "$IN_PROGRESS/ceo_briefing_"*.json 2>/dev/null
            exit 0
        fi
    fi

    # ── Check 2: Max iterations guard ─────────────────────────────────
    ITERATION=$((ITERATION + 1))

    if [ "$ITERATION" -ge "$MAX_ITER" ]; then
        echo "[RALPH] Max iterations ($MAX_ITER) reached. Moving task to Errors/Review."
        # Create error report
        TIMESTAMP=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
        ERROR_FILE="$ERRORS_REVIEW/RALPH_TIMEOUT_$(date +%Y%m%d_%H%M%S).md"
        cat > "$ERROR_FILE" << EREOF
---
type: ralph_timeout
priority: HIGH
started: $STARTED
failed: $TIMESTAMP
iterations: $ITERATION
max_iterations: $MAX_ITER
completion_file: $COMPLETION_FILE
---

# Ralph Wiggum — Task Timeout

**Prompt:** $PROMPT

**Started:** $STARTED
**Failed:** $TIMESTAMP
**Iterations:** $ITERATION / $MAX_ITER

The task did not produce its completion file (\`$COMPLETION_FILE\`) within the allowed iterations.

## Action Required
- Review the task prompt and completion criteria
- Check /In_Progress/ for partial checkpoint data
- Re-launch with \`python scripts/start_ralph_task.py\` if appropriate
EREOF
        echo "[RALPH] Error report: $ERROR_FILE"
        # Clean up
        rm -f "$STATE_FILE"
        exit 0
    fi

    # ── Check 3: Task incomplete — increment iteration and re-inject ──
    # Update iteration count in state file
    # Use Python for reliable JSON update (available on all systems)
    python3 -c "
import json, sys
try:
    with open('$STATE_FILE', 'r') as f:
        state = json.load(f)
    state['iteration'] = $ITERATION
    with open('$STATE_FILE', 'w') as f:
        json.dump(state, f, indent=2)
except Exception as e:
    print(f'[RALPH] Warning: Could not update state file: {e}', file=sys.stderr)
" 2>/dev/null || {
        # Fallback: use sed if Python fails
        sed -i "s/\"iteration\": *[0-9]*/\"iteration\": $ITERATION/" "$STATE_FILE" 2>/dev/null
    }

    echo "[RALPH] Task incomplete (iteration $ITERATION/$MAX_ITER). Re-injecting prompt."
    echo "[RALPH] Prompt: $PROMPT"
    echo "[RALPH] Waiting for: $COMPLETION_FILE"

    # Exit 1 = block stop, re-inject the task prompt
    # The stop hook output becomes the re-injected message
    echo "Continue working on this task. You are on iteration $ITERATION of $MAX_ITER. The task is NOT complete until the file '$COMPLETION_FILE' exists. Original prompt: $PROMPT"
    exit 1
fi

# ── Mode 2: No active task — exit silently ────────────────────────────────
# No current_task.json exists, so there is nothing to re-inject.
# Exit 0 with no output to avoid triggering stop hook feedback noise.
exit 0
