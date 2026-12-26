# Arch + Hyprland + Caelestia Dotfiles

Personal dotfiles for an Arch Linux laptop running Hyprland (Lua config) with the Caelestia Shell, plus a set of small custom Wayland utilities.

Maintained by **Whinzen Ayhon** · [2026 Portfolio](https://wynn014.github.io/2026-portfolio/) · [Homelab NOC](https://github.com/Wynn014/homelab-noc)

## Stack

- **OS:** Arch Linux
- **Compositor:** Hyprland, configured in Lua (`hyprland.lua`)
- **Shell / bar / lock screen:** Caelestia Shell
- **Terminal:** Kitty (85% opacity), plus a Quake-style dropdown terminal
- **Launcher:** Wofi (frosted-glass theme) and the Caelestia launcher
- **File manager:** Nautilus (translucent window rule)
- **Custom utilities:** Python + GTK3 apps, Bash scripts, and one small native Wayland C watcher
- **Helpers used:** cliphist, wl-clipboard, grim, slurp, ffmpeg, brightnessctl, playerctl, wpctl, notify-send, TLP, Tailscale (optional)

## Repository Layout

```text
.
├── README.md
├── .gitignore
├── config/
│   ├── hypr/
│   │   ├── hyprland.lua                        # Main Hyprland config and all keybinds
│   │   ├── hyprland.conf                       # Legacy loader config
│   │   ├── scheme/current.lua                  # Caelestia colour scheme bridge
│   │   ├── workspace-layout.json               # Saved workspace app layout (titles generic)
│   │   ├── homelab-bookmarks.example.json      # Template for the home-lab launcher bookmarks
│   │   ├── workspace-wallpapers.example.json   # Template for per-workspace wallpapers
│   │   └── scripts/                            # Custom scripts and utilities
│   │       ├── autostart-apps.sh
│   │       ├── cliphist-wofi.sh
│   │       ├── cycle-wallpaper.sh
│   │       ├── dropdown-terminal.sh
│   │       ├── homelab-launcher.py
│   │       ├── hotkey-cheatsheet.py
│   │       ├── idle-dim.sh
│   │       ├── live-wallpaper-pause.sh
│   │       ├── pomodoro.py
│   │       ├── pomodoro-overlay.py
│   │       ├── power-profile-cycle.sh
│   │       ├── quick-notes.py
│   │       ├── screen-record-toggle.sh
│   │       ├── sync-caelestia-border.sh
│   │       ├── wallpaper-restore.sh
│   │       ├── workspace-manager.py
│   │       └── workspace-wallpaper.py
│   ├── caelestia/
│   │   ├── shell.json                          # Caelestia transparency settings
│   │   └── hypr-user.lua                       # Caelestia Hyprland overrides
│   ├── kitty/kitty.conf
│   ├── wofi/                                   # config + style.css
│   ├── fastfetch/config.jsonc
│   ├── btop/                                   # btop.conf + themes/caelestia.theme
│   ├── gtk-3.0/                                # GTK dark theme (gtk.css, thunar.css)
│   └── gtk-4.0/                                # GTK dark theme (gtk.css, thunar.css)
├── local/bin/                                  # Smart Idle Dimmer watcher source + build script
│   ├── idle-dim-watch.c
│   ├── ext-idle-notify-v1-client-protocol.h
│   ├── ext-idle-notify-v1-protocol.c
│   └── build.sh
└── shell/.bashrc
```

## Hotkeys

`Super` is the Windows key.

### Custom Features

| Hotkey | Action |
| --- | --- |
| `Super + Home` | Toggle the hotkey cheat-sheet overlay (reads `hyprland.lua` live, searchable) |
| ``Super + ``` | Toggle the Quake-style dropdown terminal |
| `Super + L` | Lock the screen (Caelestia lock screen) |
| `Super + Page_Up` | Start screen recording (saved to `~/Videos/Recordings/`) |
| `Super + Page_Down` | Stop screen recording |
| `Super + Shift + H` | SSH / Home-Lab / Tailscale launcher |
| `Super + N` | Quick-note scratchpad (auto-saving, undo/redo) |
| `Super + Shift + P` | Pomodoro focus timer menu |
| `Super + Shift + W` | Smart workspace switcher / layout restorer |
| `Super + Shift + V` | Clipboard history (cliphist + wofi) |
| `Super + Alt + P` | Cycle power profile (power-saver / balanced / performance, via TLP) |
| `Super + Alt + Space` | Media play / pause |
| `Super + Alt + .` | Next track |
| `Super + Alt + ,` | Previous track |

### Apps and Windows

| Hotkey | Action |
| --- | --- |
| `Super + Q` | Open terminal (kitty) |
| `Super + E` | Open file manager (Nautilus) |
| `Super + R` | Open app launcher (wofi) |
| `Super + W` | Toggle Caelestia launcher |
| `Super + B` | Open Google Chrome |
| `Super + D` | Open Grok Bot |
| `Super + C` | Close focused window |
| `Super + V` | Toggle floating |
| `Super + F` | Maximize window |
| `Super + P` | Pseudo-tile |
| `Super + J` | Toggle split (dwindle) |
| `Super + Arrow keys` | Move focus |
| `Super + Left / Right mouse` | Drag / resize window |
| `Super + M` | Exit Hyprland |

### Workspaces and Screenshots

| Hotkey | Action |
| --- | --- |
| `Super + 1..0` | Switch to workspace 1 to 10 |
| `Super + Shift + 1..0` | Move window to workspace 1 to 10 |
| `Super + S` | Toggle special workspace "magic" |
| `Super + Shift + S` | Move window to special workspace "magic" |
| `Super + Scroll` | Next / previous workspace |
| `Print` | Screenshot a selected region (saved and copied) |
| `Super + Print` | Screenshot the full screen (saved and copied) |

### Media and Brightness Keys

| Key | Action |
| --- | --- |
| `Volume Up / Down / Mute` | Adjust or mute output volume |
| `Mic Mute` | Toggle microphone mute |
| `Brightness Up / Down` | Adjust screen brightness |
| `Media Play / Pause / Next / Previous` | Control media playback |

## Automatic Features

- **Per-workspace wallpapers:** a daemon watches Hyprland's event socket and swaps the wallpaper per workspace, configured in `~/.config/hypr/workspace-wallpapers.json`.
- **Smart idle dimmer:** after 3 minutes of inactivity the screen fades to 20% brightness (skipped while media plays or a window is fullscreen) and returns to the exact previous brightness on activity.
- **Autostart:** `autostart-apps.sh` starts the clipboard history watchers, the workspace layout restorer, the wallpaper daemon, and the idle dimmer.

## Quick Setup

1. Clone the repo:

   ```bash
   git clone https://github.com/Wynn014/dotfiles.git ~/dotfiles
   cd ~/dotfiles
   ```

2. Back up your existing configs, then copy the ones you want:

   ```bash
   cp -r config/hypr config/caelestia config/kitty config/wofi ~/.config/
   chmod +x ~/.config/hypr/scripts/*
   ```

3. Create the personal config files from the templates and edit them for your own setup:

   ```bash
   cp config/hypr/homelab-bookmarks.example.json ~/.config/hypr/homelab-bookmarks.json
   cp config/hypr/workspace-wallpapers.example.json ~/.config/hypr/workspace-wallpapers.json
   ```

   If `homelab-bookmarks.json` is missing, the launcher falls back to safe placeholder bookmarks.

4. Build the idle dimmer watcher (needs `gcc`, `wayland`, `wayland-protocols`):

   ```bash
   ./local/bin/build.sh
   ```

5. Reload Hyprland:

   ```bash
   hyprctl reload
   ```

## Privacy

This repo is a scrubbed public copy. It contains no credentials, SSH keys, personal bookmarks, real LAN or Tailscale addresses, or personal files. Machine-specific bookmark and wallpaper files are shipped only as `.example.json` templates.
