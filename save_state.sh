#!/bin/bash
# ذخیره‌ی state در شاخه‌ی state (هم هنگام اجرا هر ۶۰ ثانیه، هم در پایان)
set -euo pipefail
# قفل: ذخیره‌کننده‌ی ۶۰ثانیه‌ای، ادعای ارسال (outbox) و مرحله‌ی پایانی ممکن است همزمان اجرا شوند؛ بدون قفل index.lock می‌دهد و ذخیره از دست می‌رود
exec 9>/tmp/balebot_state.lock
flock -w 30 9 || { echo "ERROR: state lock timeout" >&2; exit 1; }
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
