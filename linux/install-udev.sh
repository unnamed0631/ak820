#!/usr/bin/env sh
# Install the hidraw permissions rule for the AK820 lighting interfaces.
set -eu
HERE="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
RULE="$HERE/60-ak820.rules"
DEST="/etc/udev/rules.d/60-ak820.rules"

if [ "$(id -u)" -ne 0 ]; then
  echo "This script needs root. Re-running with sudo..."
  exec sudo -- "$0" "$@"
fi

cp "$RULE" "$DEST"
udevadm control --reload-rules
udevadm trigger --subsystem-match=hidraw
echo "installed $DEST"
echo "unplug/replug the keyboard, then run: ak820 list"
