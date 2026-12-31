#!/bin/sh
# Builds the Mac app into dist. With --install, also puts it in Applications.
set -eu
cd "$(dirname "$0")/.."
name="Monthly Spend Report"
uv run --group app pyinstaller --noconfirm --clean --log-level ERROR \
  --windowed --name "$name" --icon "$PWD/packaging/icon.icns" \
  --osx-bundle-identifier io.github.monthlyspendreport.app \
  --collect-data monthly_spend_report --hidden-import keyring.backends.macOS \
  --specpath build --workpath build --distpath dist \
  --add-data "$PWD/LICENSE:." packaging/app.py 2>&1 | grep -v VIRTUAL_ENV || true
version=$(uv version --short 2>/dev/null)
plutil -replace CFBundleShortVersionString -string "$version" "dist/$name.app/Contents/Info.plist"
codesign --force --deep --sign - "dist/$name.app" 2>/dev/null # the change above broke the seal
codesign --verify --deep "dist/$name.app"
echo "Built dist/$name.app $version"
if [ "${1:-}" = "--install" ]; then
  # Matches the path because macOS cuts process names to 16 characters.
  if pgrep -qf "/Applications/$name.app/Contents/MacOS/"; then
    echo "Quit $name first, then run this again." >&2
    exit 1
  fi
  # Your data is not inside the app, so replacing it is safe.
  rm -rf "/Applications/$name.app"
  ditto "dist/$name.app" "/Applications/$name.app"
  echo "Installed. Open $name from Applications or Spotlight."
fi
