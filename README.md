# ghdesk

![Platform](https://img.shields.io/badge/platform-Linux-1f2937?style=flat-square) ![UI](https://img.shields.io/badge/UI-GTK3%20%2B%20WebKit2GTK-0f766e?style=flat-square) ![Python](https://img.shields.io/badge/python-PyGObject-0284c7?style=flat-square)


<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/architecture-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/architecture-light.svg" />
    <img src="docs/assets/architecture-dark.svg" width="900" alt="Lightweight native WebKit2GTK wrapper for GitHub on Linux with gh CLI OAuth integration, live unread notifications, and Ctrl+K Quick Jump." />
  </picture>
  <br />
  <sub>Generated from <a href="diagrams/architecture.motion"><code>diagrams/architecture.motion</code></a> using <a href="https://github.com/Ekonop/readme-motion">readme-motion</a>.</sub>
</p>

Lightweight native WebKit2GTK desktop wrapper for GitHub on Linux.

## Features

- **Persistent WebKit2GTK session** (`~/.local/share/ghdesk/cookies.sqlite`) — sign in once inside the app.
- **Main-browser OAuth integration** via `gh` CLI (`gh auth login --web` / `gh auth token`).
- **Live unread notifications** — polls `GET /notifications` every 60s (`If-Modified-Since`, silent when offline), updates HeaderBar badge, window title `(N)`, system tray label, and sends native `libnotify` desktop alerts for newly arrived items.
- **Smart URL routing** — keeps GitHub domains in-app; opens external links in your default browser via `xdg-open`.
- **Quick Jump palette (`Ctrl+K`)** — jump to GitHub pages, live-fetched repos from `gh`, `owner/repo`, URLs, or search.
- **Dark-matched GTK3 HeaderBar** (`#0d1117`), single-instance `Gtk.Application`, close-to-tray, persistent window geometry and zoom (`~/.config/ghdesk/config.json`).

## Dependencies (Arch Linux)

```bash
sudo pacman -S --needed python python-gobject gtk3 webkit2gtk-4.1 \
  libayatana-appindicator libnotify github-cli
```

## Install (user-local)

```bash
./install.sh
```

Uninstall:

```bash
./install.sh --uninstall
```

## Keyboard Shortcuts

| Keys | Action |
| --- | --- |
| `Ctrl+K` / `Ctrl+L` | Quick Jump / Go to `owner/repo` or URL |
| `Alt+Left` / `Alt+Right` | Back / Forward |
| `Ctrl+R` / `F5` (`Ctrl+Shift+R`) | Reload (Hard reload) |
| `Ctrl+N` | Notifications |
| `Ctrl+O` | Open current page in main browser |
| `Ctrl++` / `Ctrl+-` / `Ctrl+0` | Zoom in / out / reset |
| `F12` / `Ctrl+Shift+I` | WebKit DevTools |
| `Ctrl+W` / `Ctrl+Q` | Hide to tray / Quit |

## License

MIT
