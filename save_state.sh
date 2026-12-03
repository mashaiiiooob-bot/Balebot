#!/bin/bash
# ذخیره‌ی state در شاخه‌ی state (هم هنگام اجرا هر ۶۰ ثانیه، هم در پایان)
set -euo pipefail
cd state || exit 0
git config user.name "balebot-state"
git config user.email "balebot-state@users.noreply.github.com"
git add -A
if ! git diff --cached --quiet; then
  git commit --amend -q -m "state"
  # Push with verification - capture output and check exit code
  if ! git push --force origin HEAD:state 2>&1; then
    echo "ERROR: Failed to push state to git branch" >&2
    exit 1
  fi
fi
