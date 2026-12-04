#!/bin/bash
# Claude Code user setup: merge config/claude/settings.json into ~/.claude/settings.json
# and add Mark's machine notes to ~/.claude/CLAUDE.md. Safe to re-run.
#  - Settings you already have win: only missing keys are added, and permission
#    lists are unioned. The old file is backed up first.
#  - CLAUDE.md: the managed block (between dotfiles:claude-notes markers) is
#    added or refreshed; anything else in the file is left alone.
set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
CLAUDE_DIR="${CLAUDE_CONFIG_DIR:-$HOME/.claude}"
mkdir -p "$CLAUDE_DIR"

echo "Setting up Claude Code user settings..."

if ! command -v python3 &>/dev/null; then
    echo "! python3 not found - skipping Claude Code settings"
    exit 0
fi

python3 -I - "$SCRIPT_DIR/settings.json" "$CLAUDE_DIR/settings.json" <<'PY'
import json, os, shutil, sys, time
src, dst = sys.argv[1], sys.argv[2]
with open(src) as f:
    want = json.load(f)
have = {}
if os.path.exists(dst):
    with open(dst) as f:
        have = json.load(f)
    shutil.copy2(dst, dst + ".backup." + time.strftime("%Y%m%d_%H%M%S"))

def merge(have, want):
    for k, v in want.items():
        if k not in have:
            have[k] = v
        elif isinstance(have[k], dict) and isinstance(v, dict):
            merge(have[k], v)
        elif isinstance(have[k], list) and isinstance(v, list):
            have[k] = have[k] + [x for x in v if x not in have[k]]
        # scalars: keep what's already there
    return have

out = merge(have, want)
tmp = dst + ".tmp"
with open(tmp, "w") as f:
    json.dump(out, f, indent=2)
    f.write("\n")
os.replace(tmp, dst)
print("✓ Claude Code settings merged into", dst)
PY

python3 -I - "$SCRIPT_DIR/CLAUDE.md" "$CLAUDE_DIR/CLAUDE.md" <<'PY'
import os, re, sys
src, dst = sys.argv[1], sys.argv[2]
block = open(src).read().strip() + "\n"
start, end = "<!-- dotfiles:claude-notes:start", "<!-- dotfiles:claude-notes:end -->"
text = open(dst).read() if os.path.exists(dst) else ""
if start in text and end in text:
    pre = text[:text.index(start)]
    post = text[text.index(end) + len(end):].lstrip("\n")
    text = pre + block + (("\n" + post) if post else "")
else:
    text = (text.rstrip("\n") + "\n\n" if text.strip() else "") + block
open(dst, "w").write(text)
print("✓ Machine notes written to", dst)
PY
