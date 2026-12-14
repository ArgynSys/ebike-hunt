#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
set -a
[[ -f ./.env ]] && source ./.env
set +a
mkdir -p ./data
VNC_DISPLAY=${VNC_DISPLAY:-:99}
NOVNC_WEB_ROOT=${NOVNC_WEB_ROOT:-./novnc}
if ! pgrep -f "Xvfb ${VNC_DISPLAY}" >/dev/null; then
  Xvfb "${VNC_DISPLAY}" -screen 0 1440x1000x24 -nolisten tcp &
fi
unset WAYLAND_DISPLAY XDG_SESSION_TYPE
export DISPLAY="${VNC_DISPLAY}"
sleep 1
if ! pgrep -f "x11vnc.*${VNC_DISPLAY}" >/dev/null; then
  x11vnc -display "${VNC_DISPLAY}" -forever -shared -localhost -nopw -rfbport 5900 &
fi
if ! pgrep -f 'websockify.*6080' >/dev/null; then
  ./.venv/bin/websockify --web="${NOVNC_WEB_ROOT}" 127.0.0.1:6080 localhost:5900 &
fi
wait
