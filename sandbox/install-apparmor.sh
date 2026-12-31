#!/bin/sh
# Run once with sudo on Ubuntu 23.10 or newer: puts cell where only root can replace it, and lets it
# create user namespaces. Undo: sudo rm /usr/local/bin/cell /etc/apparmor.d/travo-cell, then reboot.
set -eu
cd "$(dirname "$0")"
built="${1:-$(getent passwd "${SUDO_USER:-$(id -un)}" | cut -d: -f6)/.local/share/travo/bin/cell}"
install -m 755 "$built" /usr/local/bin/cell
if [ -d /etc/apparmor.d ] && command -v apparmor_parser >/dev/null; then
    install -m 644 cell.apparmor /etc/apparmor.d/travo-cell
    apparmor_parser -r /etc/apparmor.d/travo-cell
fi
echo "cell is ready"
