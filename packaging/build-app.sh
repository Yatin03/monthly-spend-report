#!/bin/sh
# Builds dist/BillDiff.app for this Mac. With --install, also puts it in Applications.
set -eu
cd "$(dirname "$0")/.."
uv run --group app pyinstaller --noconfirm --clean --log-level ERROR \
  --windowed --name BillDiff --icon "$PWD/packaging/BillDiff.icns" \
  --osx-bundle-identifier io.github.billdiff.app \
  --collect-data billdiff --hidden-import keyring.backends.macOS \
  --specpath build --workpath build --distpath dist \
  --add-data "$PWD/LICENSE:." packaging/app.py 2>&1 | grep -v VIRTUAL_ENV || true
codesign --verify --deep dist/BillDiff.app
echo "Built dist/BillDiff.app"
if [ "${1:-}" = "--install" ]; then
  if pgrep -xq BillDiff; then
    echo "Quit BillDiff first, then run this again." >&2
    exit 1
  fi
  # Your data is not inside the app, so replacing it is safe.
  rm -rf /Applications/BillDiff.app
  ditto dist/BillDiff.app /Applications/BillDiff.app
  echo "Installed. Open BillDiff from Applications or Spotlight."
fi
