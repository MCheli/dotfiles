# dotfiles

Mark Cheli's shell and terminal setup, kept in one place so a new Mac, Linux desktop, server or Raspberry Pi feels the same within a few minutes. bash and zsh share one set of aliases, functions and exports; each shell adds only what is its own. It also holds a small tool for the Mac mini that runs his Claude Code sessions.

## What it sets up

- **Shells.** zsh with Powerlevel10k, autosuggestions and syntax highlighting; bash with Starship or a coloured fallback prompt. Starship works in both, with four styles. Shared aliases and functions in `shell/`, history and PATH settings for both.
- **Terminal.** The Dracula theme for Terminal.app on macOS, or GNOME Terminal and Ptyxis on a Linux desktop, and the MesloLGS Nerd Font. Over SSH the GUI parts are skipped and the prompt falls back when the font or Powerlevel10k isn't there.
- **Tools.** git (global ignore and a config template), Vim, SSH client defaults, VS Code (Dracula, the Nerd Font, a list of extensions), and Claude Code user settings and notes for Linux machines (`config/claude`).
- **Packages.** Homebrew on macOS (installed if missing); apt, dnf, yum or pacman on Linux.

## Install

On a machine you work at:

```bash
git clone https://github.com/MCheli/dotfiles.git ~/dotfiles
cd ~/dotfiles
./scripts/setup.sh
```

It asks which shell to use. On a new Ubuntu desktop or server, everything in one go with no questions (zsh with Powerlevel10k, the shared aliases, git, Vim, SSH defaults plus the `83rr-poweredge` shortcut, the Claude Code settings, and on a desktop the Nerd Font and Dracula colours). It asks for your password for `apt` and `chsh`:

```bash
sudo apt-get install -y git && git clone https://github.com/MCheli/dotfiles.git ~/repos/dotfiles && ~/repos/dotfiles/scripts/setup.sh --linux-machine --git-name "Your Name" --git-email you@example.com
```

Pieces can be picked one by one: `--shell zsh|bash|keep`, `--non-interactive`, `--with-ssh`, `--with-claude`, `--with-terminal` (see `scripts/setup.sh --help`). Re-running is safe: existing Claude Code settings win and only missing keys and permission rules are added (the old file is backed up).

On a remote server, one line clones into `~/dotfiles` and runs the setup:

```bash
curl -fsSL https://raw.githubusercontent.com/MCheli/dotfiles/main/scripts/bootstrap.sh | bash
```

Update with `scripts/update.sh`, remove with `scripts/uninstall.sh`.

## Customizing

- **git:** copy `templates/gitconfig.template` to `~/.gitconfig` and fill in your name and email, or pass `--git-name` and `--git-email` to `setup.sh`.
- **Powerlevel10k:** run `p10k configure`, then `cp ~/.p10k.zsh ~/dotfiles/zsh/p10k.zsh` to keep it.
- **Starship:** `bash config/starship/setup.sh` to set it up, `bash config/starship/switch-style.sh` to switch between Colorful, Lean, Pure and Powerline.
- **VS Code:** `bash config/vscode/setup.sh` (`--skip` to skip it, `--force` to run it over SSH).
- **Your own aliases:** `shell/aliases.sh` for both shells, `~/.bashrc.local` or `~/.zsh_local` for one.

## Mac mini tools

### bus-session-reaper

Archives finished session-bus sessions (the tool that starts Claude Code sessions on the Mac mini) so they don't pile up in the Claude app. Every 30 minutes a LaunchAgent runs `bin/bus-session-reaper`, which calls `claude stop <short-id>` (archive, transcript kept; the bus can still resume it) on each bus job that:

- is recorded in a bus registry (`~/.session-bus-remote` or `~/.session-bus`) and has a written `.result.md`;
- is live, idle and `done` in `claude agents --json` (never working, busy, blocked or waiting on a prompt);
- has had its result for at least 60 minutes and shown no activity (job state, timeline, transcript) for 60 minutes;
- is not named in `~/.config/bus-session-reaper/keep.txt`.

Jobs that aren't bus tasks are never touched. It never runs `claude rm` or `claude purge`.

```bash
bus-session-reaper --dry-run          # show what would be stopped, and why the rest are skipped
bus-session-reaper                    # one real pass (what the LaunchAgent runs)
python3 -I bin/bus-session-reaper install    # symlink to ~/.local/bin, keep.txt, LaunchAgent in gui/$UID
python3 -I bin/bus-session-reaper uninstall  # unload and remove the LaunchAgent
python3 -m unittest tests/test_bus_session_reaper.py
```

Each pass also frees disk (`--no-prune` skips it): it deletes the `tmp/` scratch of jobs in `~/.claude/jobs` that are done, stopped or failed and untouched for 3 days (a `tmp/.keep` file protects one), and runs `git worktree remove` (never `--force`) on unlocked worktrees of repos in `~/repos` that have been idle for a day and whose work is in origin's default branch or was a merged PR. git refuses any worktree with changes or untracked files. Added on 2026-12-09, after these leftovers had filled the Mac mini's disk to 99%.

To keep a session from being reaped, add its name (one per line) to `~/.config/bus-session-reaper/keep.txt`. Actions are logged to `~/Library/Logs/bus-session-reaper.log`; launchd output goes to `~/Library/Logs/bus-session-reaper.launchd.log`. The plist template lives in `launchd/`.

### claude-health

A 15-minute health check for Claude Code on the Mac mini, added on 2026-12-10 after two silent failures: on Dec 9 a Homebrew upgrade left the Claude daemon running without Local Network permission, and on Dec 10 the Claude CLI hung for 12 hours. Nobody noticed until Mark asked. The LaunchAgent `com.markcheli.claude-health` runs `bin/claude-health` every 15 minutes (and at load). Each check has its own timeout and kills what it started if it hangs:

- `claude --version` and `claude auth status` (logged in) answer within 20 s, `claude agents --json` within 25 s;
- exactly one `claude daemon run` process, its parent is launchd (pid 1) and it is `com.markcheli.claude-daemon`'s pid (`launchctl list`);
- a TCP connect to 192.168.1.179:443 from the script's own python (`lan-self`, the Local Network permission check);
- the same connect from `/opt/homebrew/bin/node` (`lan-node`), as a **warning only**: under launchd, Homebrew node started outside a Claude session has no Local Network permission and always gets `EHOSTUNREACH`, while node children of Claude sessions do reach the LAN. It is logged (`WARN lan-node: …`) and kept under `warnings` in `state.json`, but never pushed; the daemon check covers the Dec 9 failure;
- `gh api user` returns a login;
- more than 10% free on `/`.

When something fails it sends one push to Mark's phone (ntfy topic `homelab`, priority 4, the same route as the server's `cron-notify.sh`: the NodePort `http://192.168.1.179:30105/`, then `https://ntfy.markcheli.com/`) that says in plain words what failed. A check that keeps failing is pushed again at most once an hour; when it passes again there is one low-priority "recovered" push. Nothing is sent while all is well. The publish token (ntfy user `alerts`, write-only) is read with `~/.local/bin/agent-op` from the 1Password Agents item "ntfy alerts publish token" only when a push is due, and reaches `/usr/bin/curl` through a mode-600 header file, never the command line. Apple's curl is used because it doesn't need Local Network permission.

Self-heal, for the daemon only: when the daemon isn't launchd's (more than one, a parent other than pid 1, not the LaunchAgent's pid, or the LaunchAgent has no pid) and `claude agents --json` shows no session in state `working`, it runs `claude daemon stop --any` and `launchctl kickstart -k gui/501/com.markcheli.claude-daemon`, at most once an hour, re-checks, and says so in the push. If sessions are working, or the agents list can't be read, it only alerts. A missing daemon, or a LaunchAgent that is not loaded, is alert-only.

```bash
python3 -I bin/claude-health --dry-run     # run every check and print; no push, no heal, no state
python3 -I bin/claude-health               # one real pass (what the LaunchAgent runs); exit 1 if anything failed
python3 -I bin/claude-health --test-push   # one low-priority push titled "Mac mini health check test"
python3 -I bin/claude-health install       # write ~/Library/LaunchAgents/com.markcheli.claude-health.plist, bootstrap into gui/$UID
python3 -I bin/claude-health uninstall     # boot it out and remove the plist
python3 -m unittest tests/test_claude_health.py
launchctl list | grep claude-health        # is it loaded?
```

The installed LaunchAgent runs `/usr/bin/python3 -I /Users/mcheli-mini/repos/dotfiles/bin/claude-health` from the main checkout, so `git pull` there updates it. Logs and state live in `~/Library/Logs/claude-health/` (`claude-health.log` one line per pass and per push, `launchd.log` the full output, `state.json` what is failing and when it was last pushed, plus current warnings, `last-run.json` every check's result from the latest pass, which the session-dispatch status page shows).

### git-cleanup

A weekly cleanup of what Claude Code sessions leave in `~/repos`: worktrees under `<repo>/.claude/worktrees/` and local branches (`session-bus/*`, `worktree-*`, `security/*`, ...). Sessions may not delete them themselves, so they piled up (652 local branches and 72 agent worktrees on 2026-12-16, when Mark approved this job). The LaunchAgent `com.markcheli.git-cleanup` runs `bin/git-cleanup` on Sundays at 04:30; if the Mac is asleep then, launchd runs it on the next wake.

For each git repo directly under `~/repos` (a real `.git` folder) it runs `git fetch --prune origin`, then:

- **worktrees** under `.claude/worktrees/` are removed with `git worktree remove` (never `--force`, so git itself refuses anything with changes or untracked files) when the worktree is clean, hasn't moved (HEAD or its reflog) in 24 hours and its branch is eligible (below). A lock written by a Claude session (`claude session <name> (pid N start <date>)`) is cleared only when that process is gone: no such pid, or the pid now belongs to a process started at another time. A live lock, or a lock in any other format, keeps the worktree;
- **local branches** are deleted when eligible and not checked out in any worktree;
- `git worktree prune` drops records of worktree folders that no longer exist.

Eligible means: not `main`, `master`, origin's default branch or the main checkout's branch; not touched in the last 24 hours; and either **merged** into origin's default branch (an ancestor of it, or its whole change is already there as one commit, which is how squash merges look: checked with `git commit-tree` + `git cherry`), or its **upstream is gone** (`[gone]`: the GitHub branch was deleted) and its last commit is more than 7 days old. A branch whose upstream still exists, or that never had one, is kept unless merged, so unpushed work is never deleted. Nothing outside `~/repos` is touched. When the local `origin/HEAD` points at a branch the remote no longer has, the default branch is read with `git ls-remote --symref origin HEAD`.

```bash
python3 -I bin/git-cleanup --dry-run      # print what it would remove and why the rest stays; changes nothing
python3 -I bin/git-cleanup                # one real pass (what the LaunchAgent runs); exit 1 on any error
python3 -I bin/git-cleanup --repo cookbook --dry-run   # one repo only (repeatable)
python3 -I bin/git-cleanup install        # write ~/Library/LaunchAgents/com.markcheli.git-cleanup.plist, bootstrap into gui/$UID
python3 -I bin/git-cleanup uninstall      # boot it out and remove the plist
python3 -m unittest tests/test_git_cleanup.py
```

Logs live in `~/Library/Logs/git-cleanup/`: `git-cleanup.log` (every unlock, removal and deletion with the branch's last commit, plus one summary line per run), `last-run.json` and `last-dry-run.json` (the full plan, what was kept and why, counts before and after), `launchd.log` (stdout/stderr). A run with errors (a failed fetch, a refused removal) sends one push to ntfy topic `homelab` through `claude-health`'s push helper; a clean run and a dry run send nothing. A deleted branch can be brought back from its sha in the log with `git branch <name> <sha>` until git's garbage collection drops the commit.

### Command policy hook

Mac mini sessions run in permission mode `dontAsk`, which denies every command that would otherwise prompt. Allow rules in settings only match command prefixes, so `ssh -o BatchMode=yes 83rr-poweredge …`, a compound `cd repo && pnpm install`, or `rm -rf node_modules` were denied even when they were routine. `claude/hooks/command-policy.py` is a Claude Code `PreToolUse` hook that approves reviewed command shapes instead (Python 3 standard library, runs on `/usr/bin/python3`).

For a `Bash` call it splits the command on `&&`, `||`, `;`, `|` and newlines (quote-aware, so a quoted `;` is just text) and prints `permissionDecision: "allow"`, naming the matched rules, only if **every** segment matches a rule in `claude/command-policy.json`. In every other case it prints nothing and exits 0, and Claude Code handles the call as it would without the hook (in `dontAsk`: denied). It gives no decision for anything it can't read for sure: `$(…)`, backticks, `$VAR`, process substitution, subshells and groups, brace expansion, heredocs and here-strings, input redirection, background `&`, `sudo`, `eval`, `env`/`xargs`/`exec`, any shell as a command (so `| sh` and `| bash`), `security`, `op` and `agent-op`. Output redirection is allowed only into `/tmp`, `~/repos/<repo>/…` or `~/.session-bus-remote/…` (and `/dev/null`), never into a `.git` or `.claude` folder, and never into the folder that holds the policy or the hook, so it can't widen itself. Paths are normalised and symlinks resolved before they are checked. Any error means no decision.

**It never denies or asks.** Denying stays with Claude Code: its deny and ask rules are evaluated whatever a hook returns, and an `"allow"` can't approve critical-path `rm` (such as `rm -rf ~`) or writes to protected paths like `~/.claude`. If the hook fails or is removed, the Mac falls back to the previous behaviour. It can only approve what a rule in the policy describes. Its rules hold for the command as written; they don't sandbox what an approved program then does. Writes inside a repo are allowed, and so are `python3 -m`, `uv run`, `pnpm run` and `git commit` (hooks) there, so code placed in a repo can run. That is the same trust Mark already gives repo code; keep secrets out of `~/repos`.

Rules are seeded from the denials in the Dec 11, 2026 analysis: non-destructive git, only where git finds a real `.git` under `~/repos/<repo>` with no bare-repository-shaped folder on the way, and never in the same command as `mkdir`/`touch` or a write into `~/repos` (no force push, `+ref`/`:ref`, `reset --hard`, `branch -D`, `stash drop`, `-c`, `--upload-pack`); gh reads, `gh api` GETs, `gh pr create`, `gh repo edit` with only `--description`/`--add-topic`, and `gh-safe-merge` (never `gh pr merge` or `gh auth`); `ssh` to `83rr-poweredge`/`poweredge`/192.168.1.179 with only `BatchMode`, `ConnectTimeout`, `StrictHostKeyChecking` and keep-alive `-o` options; `ping -c`, `nc -z` and GET-only `curl` to 192.168.1.0/24 and `*.markcheli.com`; `sysctl -n`, `softwareupdate --list`, `launchctl list`/`print`, `defaults read`; `corepack`, `pnpm`, `uv`, `uvx` and `python3 -m` when the working directory is inside `~/repos/<repo>`; `rm` below `/tmp` or below a repo's subfolders (never a repo root); `echo`, `printf`, `date`, `mkdir -p`, `touch`, `cd` as the first step; simple stdin filters (`head`, `tail`, `wc`, `sort`, `uniq`, `grep`, `jq`) after a pipe; and `ls`, `cat`, `head`, `tail`, `wc`, `sed -n Np` and non-recursive `grep` on files under the same roots it may write to. Options that read a file (`gh pr create --body-file`, `git commit -F`) must name a file under those roots too. Control characters, case variants of protected names (APFS ignores case), abbreviated git options, ssh options after the host, combined gh short flags and curl `@file`/`%output` values all mean no decision; an adversarial review of the first version found those and the tests keep them closed.

**Add a rule** with a PR that edits `claude/command-policy.json` and adds cases to `claude/hooks/test_command_policy.py`. Each rule has a `name`, a `regex` that must match the whole segment, a `_why`, and optionally a `forbid` regex, a `check` (`write_paths`, `delete_paths`, `cwd_in_repo`, `cd`, `curl_get`) and `globs: true`. Segments are matched with every word re-quoted (bare if it only has `[A-Za-z0-9_@%+=:,./~-]`, else in single quotes); `{ARG}` is one such word, `{ARGS}` any number. The hook reads the policy file on every call, so a merged PR takes effect after `git pull` in `~/repos/dotfiles`.

```bash
python3 -m unittest discover -s claude/hooks -p 'test_*.py' -v     # tests (CI runs them too)
echo '{"tool_name":"Bash","cwd":"'$PWD'","tool_input":{"command":"git status"}}' \
  | python3 claude/hooks/command-policy.py                          # try one command
claude/install-policy-hook.sh --dry-run                             # show the merged settings
claude/install-policy-hook.sh                                       # once, by Mark, in Terminal
```

`claude/install-policy-hook.sh` adds the entry from `claude/policy-settings.json` (`/usr/bin/python3 -I /Users/mcheli-mini/repos/dotfiles/claude/hooks/command-policy.py`, matcher `Bash`, 10 s timeout) to `hooks.PreToolUse` in `~/.claude/settings.json`. It backs the file up first, changes no other key and does nothing if the entry is already there. Run it yourself: Claude sessions can't write `~/.claude` in `dontAsk`. A different policy file can be given with `--policy PATH` or `CLAUDE_COMMAND_POLICY`. An `ask` rule in the Mac's settings (such as `Bash(gh repo edit:*)`) still wins over the hook and is denied in `dontAsk`; remove it there if the hook should handle that command.

## Layout

```
dotfiles/
├── install.sh       # Runs scripts/setup.sh
├── scripts/         # setup, bootstrap, update, uninstall, terminal themes
├── shell/           # Shared by bash and zsh: aliases, functions, exports
├── bash/            # bashrc, bash_profile
├── zsh/             # zshrc, aliases, functions, p10k.zsh
├── config/          # git, vim, vscode, starship, claude, ssh
├── terminal/        # Dracula profile for Terminal.app
├── templates/       # gitconfig and ssh_config templates
├── bin/             # Tools installed to ~/.local/bin (bus-session-reaper, claude-health, git-cleanup)
├── claude/          # Mac mini command policy hook, its policy and installer
├── launchd/         # LaunchAgent templates for the Mac mini
└── tests/           # Unit tests (python3 -m unittest tests/...); CI runs them on every PR
```

## Troubleshooting

- **Broken characters in the prompt:** the Nerd Font has to be installed on the machine you type at, not the server. Set the terminal font to "MesloLGS Nerd Font Mono".
- **zsh isn't the login shell:** `chsh -s $(which zsh)`.
- **Permission errors:** `sudo chown -R $(whoami) ~/dotfiles` and `chmod +x ~/dotfiles/scripts/*.sh`.

## Related

- [83rr-poweredge](https://github.com/MCheli/83rr-poweredge): the homelab server that the `83rr-poweredge` SSH shortcut and the Claude Code notes point to.

Fork it and change what you like; the setup scripts are split by tool so they're easy to edit.

This dotfiles configuration is released under the MIT License.

Built by [Mark Cheli](https://www.markcheli.com/projects#dotfiles).
