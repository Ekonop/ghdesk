#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${XDG_BIN_HOME:-$HOME/.local/bin}"
DATA_DIR="${XDG_DATA_HOME:-$HOME/.local/share}"

DESKTOP_PATH="$DATA_DIR/applications/ghdesk.desktop"
ICON_PATH="$DATA_DIR/icons/hicolor/scalable/apps/ghdesk.svg"
BIN_PATH="$BIN_DIR/ghdesk"

refresh_desktop() {
    command -v update-desktop-database >/dev/null 2>&1 && update-desktop-database "$DATA_DIR/applications" >/dev/null 2>&1 || true
    command -v gtk-update-icon-cache >/dev/null 2>&1 && gtk-update-icon-cache -f -t "$DATA_DIR/icons/hicolor" >/dev/null 2>&1 || true
    command -v kbuildsycoca6 >/dev/null 2>&1 && kbuildsycoca6 --noincremental >/dev/null 2>&1 || true
}

if [[ "${1:-}" == "--uninstall" ]]; then
    rm -f "$BIN_PATH" "$DESKTOP_PATH" "$ICON_PATH"
    refresh_desktop
    echo "Removed ghdesk user-local files (config at ~/.config/ghdesk left untouched)."
    exit 0
fi

mkdir -p "$BIN_DIR" "$(dirname "$DESKTOP_PATH")" "$(dirname "$ICON_PATH")"
chmod +x "$ROOT_DIR/ghdesk.py"
ln -sf "$ROOT_DIR/ghdesk.py" "$BIN_PATH"
cp -f "$ROOT_DIR/data/ghdesk.svg" "$ICON_PATH"
sed "s|@BIN_DIR@|${BIN_DIR}|g" "$ROOT_DIR/data/ghdesk.desktop.in" > "$DESKTOP_PATH"
refresh_desktop

echo "Installed ghdesk:"
echo "  Binary:  $BIN_PATH"
echo "  Desktop: $DESKTOP_PATH"
echo "  Icon:    $ICON_PATH"
