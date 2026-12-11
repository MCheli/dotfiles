#!/bin/bash
# Register claude/hooks/command-policy.py as a PreToolUse hook (matcher
# "Bash") in ~/.claude/settings.json on the Mac mini. Run it once, by hand,
# in Terminal (Claude sessions can't write ~/.claude in dontAsk mode).
#
# Idempotent: if the entry is already there, nothing changes. Otherwise the
# file is backed up to settings.json.bak-<timestamp> and only
# hooks.PreToolUse gains one entry; every other key is kept as it was.
#
#   claude/install-policy-hook.sh             # install
#   claude/install-policy-hook.sh --dry-run   # show the result, write nothing
#   SETTINGS=/path/settings.json claude/install-policy-hook.sh   # other file
set -euo pipefail

FRAGMENT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/policy-settings.json"
SETTINGS="${SETTINGS:-$HOME/.claude/settings.json}"
DRY_RUN=0
[[ "${1:-}" == "--dry-run" ]] && DRY_RUN=1

/usr/bin/python3 -I - "$SETTINGS" "$FRAGMENT" "$DRY_RUN" <<'PY'
import json, os, shutil, sys, tempfile, time

settings_path, fragment_path, dry_run = sys.argv[1], sys.argv[2], sys.argv[3] == "1"
with open(fragment_path) as f:
    wanted = json.load(f)["hooks"]["PreToolUse"][0]
command = wanted["hooks"][0]["command"]

target = os.path.realpath(settings_path)  # write through a symlinked settings file
if os.path.exists(target):
    with open(target) as f:
        text = f.read()
    settings = json.loads(text) if text.strip() else {}
else:
    settings = {}
if not isinstance(settings, dict):
    sys.exit("settings file is not a JSON object; not touching it")

hooks = settings.setdefault("hooks", {})
if not isinstance(hooks, dict) or not isinstance(hooks.setdefault("PreToolUse", []), list):
    sys.exit("hooks.PreToolUse has an unexpected shape; not touching it")
pre = hooks["PreToolUse"]
for entry in pre:
    for h in (entry or {}).get("hooks", []):
        if h.get("command") == command:
            print("already installed in %s; nothing changed" % settings_path)
            sys.exit(0)
pre.append(wanted)

out = json.dumps(settings, indent=2) + "\n"
if dry_run:
    print(out)
    sys.exit(0)
if os.path.exists(target):
    backup = "%s.bak-%s" % (target, time.strftime("%Y%m%d-%H%M%S"))
    shutil.copy2(target, backup)
    print("backup: %s" % backup)
else:
    os.makedirs(os.path.dirname(target), exist_ok=True)
fd, tmp = tempfile.mkstemp(dir=os.path.dirname(target), prefix=".settings.")
with os.fdopen(fd, "w") as f:
    f.write(out)
if os.path.exists(target):
    shutil.copymode(target, tmp)
os.replace(tmp, target)
print("installed the command-policy hook in %s" % settings_path)
PY
