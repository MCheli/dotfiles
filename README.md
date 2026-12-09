# MCheli's Dotfiles

Mark Cheli's cross-platform dotfiles setup with automated installation for macOS, Linux, and remote servers. Supports both **bash** and **zsh** with shared configuration.

## Features

- **Cross-platform**: Works on macOS, Ubuntu, Debian, Fedora, Arch Linux, and Raspberry Pi
- **Dual shell support**: Both bash and zsh configurations with shared components
- **One-line install**: Bootstrap from any remote server
- **Beautiful terminal**: Powerlevel10k theme for zsh, colorized prompt for bash
- **Smart fallbacks**: Works even when dependencies aren't available
- **SSH-aware**: Different behavior for local vs remote installations
- **Shell choice**: Interactive prompt to choose your preferred shell

## Quick Install

### Local Installation

```bash
git clone https://github.com/MCheli/dotfiles.git ~/dotfiles
cd ~/dotfiles
./scripts/setup.sh
```

### New Linux machine (Ubuntu desktop or server)

Everything in one go, no questions: zsh as the login shell with Powerlevel10k, the shared aliases, git, vim,
SSH defaults plus the `83rr-poweredge` shortcut, Claude Code settings and notes (`config/claude`), and on a
desktop the Nerd Font plus Dracula colours in GNOME Terminal or Ptyxis. It asks for your password for `apt`
and `chsh`.

```bash
sudo apt-get install -y git && git clone https://github.com/MCheli/dotfiles.git ~/repos/dotfiles && ~/repos/dotfiles/scripts/setup.sh --linux-machine --git-name "Your Name" --git-email you@example.com
```

Pieces can be picked one by one: `--shell zsh|bash|keep`, `--non-interactive`, `--with-ssh`, `--with-claude`,
`--with-terminal` (see `scripts/setup.sh --help`). Re-running is safe: existing Claude Code settings win and
only missing keys and permission rules are added (the old file is backed up).

### Remote Server (One-liner)

```bash
curl -fsSL https://raw.githubusercontent.com/MCheli/dotfiles/main/scripts/bootstrap.sh | bash
```

or

```bash
wget -qO- https://raw.githubusercontent.com/MCheli/dotfiles/main/scripts/bootstrap.sh | bash
```

## What's Included

### Shell Configuration
- **Bash and Zsh support** with shared configuration
- **Enhanced prompts**: Powerlevel10k (zsh), Starship (both), or colorized fallback
- **Starship prompt** - cross-shell compatible theming with git integration
- **Shared aliases and functions** across both shells
- **Autosuggestions and syntax highlighting** (zsh)
- **Optimized history** settings for both shells
- **Cross-platform PATH** configuration

### Terminal Appearance
- **Dracula theme** for Terminal.app (macOS)
- **MesloLGS Nerd Font** with automatic installation
- **Font fallbacks** for SSH sessions

### Development Tools
- **Git configuration** with useful aliases
- **SSH client** configuration with security defaults
- **Vim/Neovim** setup with sensible defaults
- **Visual Studio Code** with Dracula theme, Nerd Font, and essential extensions
- **Common aliases** and shell functions

## Customization

### Git Configuration
Edit `config/git/gitconfig.template` and add your details:
```bash
cp config/git/gitconfig.template ~/.gitconfig
# Edit ~/.gitconfig with your name and email
```

### Powerlevel10k Theme
After installation, configure your prompt:
```bash
p10k configure
```

Save your configuration to the dotfiles:
```bash
cp ~/.p10k.zsh ~/dotfiles/zsh/p10k.zsh
```

### Starship Prompt
Enhanced cross-shell prompt theming with multiple styles:
```bash
# Manual Starship setup (with style selection)
bash config/starship/setup.sh

# Switch styles anytime
bash config/starship/switch-style.sh

# Available styles:
# 1) Colorful - Colorful segments like P10K rainbow
# 2) Lean - Minimalist single-line like P10K lean
# 3) Pure - Clean two-line like P10K pure
# 4) Powerline - Classic powerline with arrows
```

Features:
- Works in both bash and zsh
- Git branch and status indicators
- Language/runtime version display
- Docker context awareness
- Multiple Powerlevel10k-inspired themes

### Visual Studio Code
The setup includes optional VS Code configuration:
```bash
# Manual VS Code setup
bash config/vscode/setup.sh

# Skip VS Code setup
bash config/vscode/setup.sh --skip

# Force setup even on SSH sessions
bash config/vscode/setup.sh --force
```

Features included:
- Dracula theme with VS Code icons
- MesloLGS Nerd Font for editor and terminal
- Essential extensions (Python, Git, TypeScript, Docker)
- Terminal integration with shell configuration

### Shell Switching
The setup supports both bash and zsh. During installation, you'll be prompted to choose:

```bash
# Switch shells after installation
exec bash    # Switch to bash
exec zsh     # Switch to zsh

# Change default shell permanently
chsh -s $(which bash)    # Set bash as default
chsh -s $(which zsh)     # Set zsh as default
```

### Custom Aliases
Add personal aliases to:
- `shell/aliases.sh` for both shells
- `~/.bashrc.local` for bash-specific settings
- `~/.zsh_local` for zsh-specific settings

## Platform-Specific Notes

### macOS
- Automatically installs Homebrew if needed
- Configures Terminal.app with Dracula theme
- Installs Nerd Font via Homebrew

### Linux
- Supports apt, dnf, yum, and pacman package managers
- Installs dependencies from distribution repositories
- Downloads Nerd Font for desktop environments

### Remote Servers
- Skips GUI-specific configurations
- Uses fallback prompt when Powerlevel10k unavailable
- Minimal dependencies for fast setup

## Mac mini tools

### bus-session-reaper
Archives finished [session-bus](https://github.com/MCheli/mac-mini-collector) sessions on the Mac mini so they don't pile up in the Claude app. Every 30 minutes a LaunchAgent runs `bin/bus-session-reaper`, which calls `claude stop <short-id>` (archive, transcript kept; the bus can still resume it) on each bus job that:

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

## Maintenance

### Update Everything
```bash
~/dotfiles/scripts/update.sh
```

### Reinstall
```bash
cd ~/dotfiles
git pull
./scripts/setup.sh
```

### Uninstall
```bash
~/dotfiles/scripts/uninstall.sh
```

## Directory Structure

```
dotfiles/
├── bin/             # Tools installed to ~/.local/bin (bus-session-reaper)
├── launchd/         # LaunchAgent templates for the Mac mini
├── tests/           # Unit tests (python3 -m unittest tests/...)
├── scripts/          # Installation and maintenance scripts
├── shell/           # Shared shell configuration (bash + zsh)
│   ├── aliases.sh   # Common aliases for both shells
│   ├── functions.sh # Utility functions for both shells
│   └── exports.sh   # Environment variables and PATH
├── bash/            # Bash-specific configuration
│   ├── bashrc       # Bash interactive shell config
│   └── bash_profile # Bash login shell config
├── zsh/             # Zsh-specific configuration
│   ├── zshrc        # Zsh interactive shell config
│   └── p10k.zsh     # Powerlevel10k theme settings
├── config/          # Application configurations
│   ├── git/         # Git configuration and templates
│   ├── vim/         # Vim/Neovim configuration
│   ├── vscode/      # Visual Studio Code settings and extensions
│   ├── starship/    # Starship prompt configuration and setup
│   ├── claude/      # Claude Code user settings + CLAUDE.md notes for Linux machines
│   └── ssh/         # SSH client configuration
├── terminal/        # Terminal themes and profiles
└── templates/       # Configuration templates
```

## Troubleshooting

### Font Issues
If you see broken characters:
1. Ensure a Nerd Font is installed on your **local** machine (not the server)
2. Set your terminal to use "MesloLGS Nerd Font Mono"
3. For SSH connections, the font is rendered locally

### Permission Errors
If you get permission errors during installation:
```bash
sudo chown -R $(whoami) ~/dotfiles
chmod +x ~/dotfiles/scripts/*.sh
```

### Shell Not Changed
If zsh doesn't become your default shell:
```bash
chsh -s $(which zsh)
```

## Contributing

Feel free to fork this repository and customize it for your own needs. The setup scripts are designed to be modular and easy to modify.

## License

This dotfiles configuration is released under the MIT License.