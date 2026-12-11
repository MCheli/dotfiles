<!-- dotfiles:claude-notes:start (managed by ~/repos/dotfiles/config/claude; edit there) -->
# Mark's machine notes (Linux)

## Rules
- Never print, echo, log or commit a secret value. Pass it straight into the command that needs it and report only ok/fail. Credentials live in 1Password; this machine has no agent service account, so ask Mark rather than hunting for tokens.
- Mark's GitHub account is MCheli; repos are cloned under ~/repos.
- Never create a project or write a dependency version from memory. Scaffold with the framework's official create command at @latest (e.g. `pnpm create nuxt@latest`), add packages with `pnpm add <pkg>` / `uv add <pkg>` without a version, and when a version must be written, look it up first at the source (`pnpm view <pkg> version`, `uv pip index versions <pkg>` or https://pypi.org/pypi/<pkg>/json, the framework's current docs) and say where it came from. If an existing project is behind a major, say so and plan the migration.

## LAN
- Homelab server: `ssh 83rr-poweredge` (user mcheli, 192.168.1.179, key auth only). Its deploy checkout is ~/83rr-poweredge (`make help`).
- Check the network with `nc -vz -w 5 192.168.1.108 443` (gateway) and `nc -vz -w 5 192.168.1.179 22` (server). On "No route to host", stop and say so; don't try other routes.

## Shell
- Interactive zsh/bash alias `cat` to `cat -n`, `mv` to `mv -iv` and `ps` to `ps aux` (skipped when CLAUDECODE=1). In scripts use `command cat`, `command mv -f`, `command ps` or absolute paths.
- Shell config comes from ~/repos/dotfiles (symlinked); machine-only settings go in ~/.zsh_local or ~/.bashrc.local.
<!-- dotfiles:claude-notes:end -->
