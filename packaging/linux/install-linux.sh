#!/usr/bin/env bash
# User-local Linux installer/uninstaller for DragShift (no sudo required).
# Works for source / .venv checkouts on Arch, CachyOS, Fedora, Ubuntu (GNOME/KDE/XFCE).
#
# Usage:
#   packaging/linux/install-linux.sh
#   packaging/linux/install-linux.sh --uninstall
set -euo pipefail

usage() {
    cat <<'EOF'
Usage: install-linux.sh [--uninstall | --help]

Installs or removes DragShift user-local desktop integration (no sudo):
  - Launcher:        $HOME/.local/bin/dragshift
  - Application icon: ${XDG_DATA_HOME:-$HOME/.local/share}/icons/hicolor/256x256/apps/dragshift.png
  - Desktop entry:   ${XDG_DATA_HOME:-$HOME/.local/share}/applications/dragshift.desktop
  - Nautilus script: ${XDG_DATA_HOME:-$HOME/.local/share}/nautilus/scripts/DragShift (if Nautilus is present)
EOF
}

ACTION="install"
while [[ $# -gt 0 ]]; do
    case "$1" in
        --uninstall)
            ACTION="uninstall"
            shift
            ;;
        -h|--help)
            usage
            exit 0
            ;;
        *)
            echo "Error: unknown option: $1" >&2
            usage >&2
            exit 2
            ;;
    esac
done

REPO_DIR="$(cd -- "$(dirname -- "$0")/../.." && pwd)"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"

BIN_DIR="$HOME/.local/bin"
LAUNCHER_PATH="$BIN_DIR/dragshift"

ICON_SRC="$REPO_DIR/dragshift/assets/dragshift.png"
ICON_THEME_DIR="$DATA_HOME/icons/hicolor"
ICON_DIR="$ICON_THEME_DIR/256x256/apps"
ICON_PATH="$ICON_DIR/dragshift.png"

DESKTOP_SRC="$REPO_DIR/packaging/linux/dragshift.desktop"
APPS_DIR="$DATA_HOME/applications"
DESKTOP_PATH="$APPS_DIR/dragshift.desktop"

NAUTILUS_SCRIPTS_DIR="$DATA_HOME/nautilus/scripts"
NAUTILUS_SCRIPT_PATH="$NAUTILUS_SCRIPTS_DIR/DragShift"

refresh_desktop_caches() {
    if command -v gtk-update-icon-cache >/dev/null 2>&1 && [[ -d "$ICON_THEME_DIR" ]]; then
        gtk-update-icon-cache -f -t "$ICON_THEME_DIR" >/dev/null 2>&1 || true
    fi
    if command -v update-desktop-database >/dev/null 2>&1 && [[ -d "$APPS_DIR" ]]; then
        update-desktop-database -q "$APPS_DIR" >/dev/null 2>&1 || true
    fi
}

do_uninstall() {
    local removed=0
    local target
    for target in "$LAUNCHER_PATH" "$ICON_PATH" "$DESKTOP_PATH" "$NAUTILUS_SCRIPT_PATH"; do
        if [[ -e "$target" || -L "$target" ]]; then
            rm -f "$target"
            echo "Removed: $target"
            removed=1
        fi
    done

    refresh_desktop_caches

    if (( removed == 0 )); then
        echo "DragShift is not installed in user-local paths."
    else
        echo "DragShift user-local installation removed."
    fi
}

do_install() {
    if [[ ! -f "$DESKTOP_SRC" ]]; then
        echo "Error: desktop entry template not found: $DESKTOP_SRC" >&2
        exit 1
    fi
    if [[ ! -f "$ICON_SRC" ]]; then
        echo "Error: icon asset not found: $ICON_SRC" >&2
        exit 1
    fi

    local python_bin
    if [[ -x "$REPO_DIR/.venv/bin/python" ]]; then
        python_bin="$REPO_DIR/.venv/bin/python"
    else
        python_bin="$(command -v python3 || true)"
        if [[ -z "$python_bin" ]]; then
            echo "Error: neither $REPO_DIR/.venv/bin/python nor python3 was found." >&2
            exit 1
        fi
    fi

    local quoted_repo_dir quoted_python_bin quoted_launcher_path
    printf -v quoted_repo_dir '%q' "$REPO_DIR"
    printf -v quoted_python_bin '%q' "$python_bin"
    printf -v quoted_launcher_path '%q' "$LAUNCHER_PATH"

    # 1. Install user-local launcher script
    mkdir -p "$BIN_DIR"
    cat > "$LAUNCHER_PATH" <<EOF
#!/usr/bin/env bash
set -euo pipefail
REPO_DIR=${quoted_repo_dir}
PYTHON_BIN=${quoted_python_bin}
export PYTHONPATH="\$REPO_DIR\${PYTHONPATH:+:\$PYTHONPATH}"
exec "\$PYTHON_BIN" -m dragshift "\$@"
EOF
    chmod +x "$LAUNCHER_PATH"
    echo "Installed launcher: $LAUNCHER_PATH"

    # 2. Install 256x256 hicolor application icon
    mkdir -p "$ICON_DIR"
    if "$python_bin" - "$ICON_SRC" "$ICON_PATH" <<'PY' 2>/dev/null
import sys
from PIL import Image

Image.open(sys.argv[1]).resize((256, 256), Image.LANCZOS).save(sys.argv[2])
PY
    then
        chmod 644 "$ICON_PATH"
    else
        install -m 644 "$ICON_SRC" "$ICON_PATH"
    fi
    echo "Installed icon: $ICON_PATH"

    # 3. Install freedesktop .desktop entry
    mkdir -p "$APPS_DIR"
    local exec_bin
    if [[ "$LAUNCHER_PATH" == *[[:space:]]* ]]; then
        exec_bin="\"$LAUNCHER_PATH\""
    else
        exec_bin="$LAUNCHER_PATH"
    fi

    local has_exec=0 has_icon=0 has_wmclass=0 line
    {
        while IFS= read -r line || [[ -n "$line" ]]; do
            case "$line" in
                Exec=*)
                    printf 'Exec=%s %%F\n' "$exec_bin"
                    has_exec=1
                    ;;
                Icon=*)
                    printf 'Icon=dragshift\n'
                    has_icon=1
                    ;;
                StartupWMClass=*)
                    printf 'StartupWMClass=dragshift\n'
                    has_wmclass=1
                    ;;
                *)
                    printf '%s\n' "$line"
                    ;;
            esac
        done < "$DESKTOP_SRC"
        (( has_exec )) || printf 'Exec=%s %%F\n' "$exec_bin"
        (( has_icon )) || printf 'Icon=dragshift\n'
        (( has_wmclass )) || printf 'StartupWMClass=dragshift\n'
    } > "$DESKTOP_PATH"
    chmod 644 "$DESKTOP_PATH"
    echo "Installed desktop entry: $DESKTOP_PATH"

    # 4. Install GNOME Files (Nautilus) right-click script if applicable
    if command -v nautilus >/dev/null 2>&1 || [[ -d "$NAUTILUS_SCRIPTS_DIR" ]]; then
        mkdir -p "$NAUTILUS_SCRIPTS_DIR"
        cat > "$NAUTILUS_SCRIPT_PATH" <<EOF
#!/usr/bin/env bash
set -euo pipefail
LAUNCHER_BIN=${quoted_launcher_path}
files=()
if [[ -n "\${NAUTILUS_SCRIPT_SELECTED_FILE_PATHS:-}" ]]; then
    while IFS= read -r path; do
        if [[ -n "\$path" ]]; then
            files+=("\$path")
        fi
    done <<< "\$NAUTILUS_SCRIPT_SELECTED_FILE_PATHS"
elif [[ \$# -gt 0 ]]; then
    files=("\$@")
fi
if [[ \${#files[@]} -gt 0 ]]; then
    exec "\$LAUNCHER_BIN" "\${files[@]}"
else
    exec "\$LAUNCHER_BIN"
fi
EOF
        chmod +x "$NAUTILUS_SCRIPT_PATH"
        echo "Installed Nautilus script: $NAUTILUS_SCRIPT_PATH"
    fi

    refresh_desktop_caches

    echo "DragShift installed using Python: $python_bin"
    case ":$PATH:" in
        *":$BIN_DIR:"*) ;;
        *)
            echo "Note: $BIN_DIR is not in your PATH. Add it to run 'dragshift' from a terminal."
            ;;
    esac
}

if [[ "$ACTION" == "uninstall" ]]; then
    do_uninstall
else
    do_install
fi
