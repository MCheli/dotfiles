#!/bin/bash
# Linux desktop terminal look, to match the Mac's Terminal.app Dracula profile:
# Dracula colours and the MesloLGS Nerd Font (needed for Powerlevel10k icons).
# Works on GNOME Terminal (Ubuntu 24.04 and earlier) and Ptyxis (Ubuntu 25.10+).
# Changes only the default profile. Safe to re-run; skips quietly elsewhere.

FONT="MesloLGS Nerd Font Mono 12"

if [[ -z "$DISPLAY" && -z "$WAYLAND_DISPLAY" ]]; then
    echo "No desktop session - skipping terminal colours/font"
    exit 0
fi
if ! command -v gsettings &>/dev/null; then
    echo "gsettings not found - skipping terminal colours/font"
    exit 0
fi
if ! fc-list 2>/dev/null | grep -qi "MesloLGS Nerd Font"; then
    echo "Note: MesloLGS Nerd Font isn't installed yet; the font setting applies once it is"
fi

has_schema() { gsettings list-schemas 2>/dev/null | grep -qx "$1"; }
done_any=0

# --- GNOME Terminal ---
if has_schema org.gnome.Terminal.ProfilesList; then
    uuid="$(gsettings get org.gnome.Terminal.ProfilesList default | tr -d "'")"
    if [[ -n "$uuid" ]]; then
        p="org.gnome.Terminal.Legacy.Profile:/org/gnome/terminal/legacy/profiles:/:$uuid/"
        gsettings set "$p" use-theme-colors false
        gsettings set "$p" background-color '#282A36'
        gsettings set "$p" foreground-color '#F8F8F2'
        gsettings set "$p" bold-color-same-as-fg true
        gsettings set "$p" cursor-colors-set true
        gsettings set "$p" cursor-background-color '#F8F8F2'
        gsettings set "$p" cursor-foreground-color '#282A36'
        gsettings set "$p" highlight-colors-set true
        gsettings set "$p" highlight-background-color '#44475A'
        gsettings set "$p" highlight-foreground-color '#F8F8F2'
        gsettings set "$p" palette "['#21222C', '#FF5555', '#50FA7B', '#F1FA8C', '#BD93F9', '#FF79C6', '#8BE9FD', '#F8F8F2', '#6272A4', '#FF6E6E', '#69FF94', '#FFFFA5', '#D6ACFF', '#FF92DF', '#A4FFFF', '#FFFFFF']"
        gsettings set "$p" use-system-font false
        gsettings set "$p" font "$FONT"
        echo "✓ GNOME Terminal: Dracula colours + $FONT on the default profile"
        done_any=1
    fi
fi

# --- Ptyxis (Ubuntu 25.10+ default terminal) ---
if has_schema org.gnome.Ptyxis; then
    gsettings set org.gnome.Ptyxis use-system-font false 2>/dev/null
    gsettings set org.gnome.Ptyxis font-name "$FONT" 2>/dev/null
    uuid="$(gsettings get org.gnome.Ptyxis default-profile-uuid 2>/dev/null | tr -d "'")"
    if [[ -n "$uuid" ]]; then
        gsettings set "org.gnome.Ptyxis.Profile:/org/gnome/Ptyxis/Profiles/$uuid/" palette-id 'dracula' 2>/dev/null \
            || echo "Note: Ptyxis has no 'dracula' palette here; pick it in Preferences > Profile"
    fi
    echo "✓ Ptyxis: $FONT (and Dracula palette where available)"
    done_any=1
fi

if [[ "$done_any" == 0 ]]; then
    echo "No GNOME Terminal or Ptyxis found - set your terminal font to 'MesloLGS Nerd Font Mono' by hand"
fi
exit 0
