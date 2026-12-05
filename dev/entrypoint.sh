#!/bin/sh
# Entrypoint for dev/compose.yml: install the plugin from the mounted source (once), apply the
# development settings, then hand over to the image's own init (s6-overlay, must be PID 1).
set -e

BASEDIR=/octoprint/octoprint

if ! pip show OctoPrint-Marlin >/dev/null 2>&1; then
  echo "[dev] Installing OctoPrint-Marlin (editable) from /plugin-src"
  pip install --no-warn-script-location -e "/plugin-src[develop]"
fi

python /plugin-src/dev/dev_settings.py "$BASEDIR"

exec /init "$@"
