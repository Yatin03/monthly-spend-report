#!/bin/sh
# Builds dist/KharchaGatha.app for this Mac. With --install, also puts it in Applications.
set -eu
cd "$(dirname "$0")/.."
uv run --group app pyinstaller --noconfirm --clean --log-level ERROR \
  --windowed --name KharchaGatha --icon "$PWD/packaging/KharchaGatha.icns" \
  --osx-bundle-identifier io.github.kharchagatha.app \
  --collect-data kharchagatha --hidden-import keyring.backends.macOS \
  --specpath build --workpath build --distpath dist \
  --add-data "$PWD/LICENSE:." packaging/app.py 2>&1 | grep -v VIRTUAL_ENV || true
codesign --verify --deep dist/KharchaGatha.app
echo "Built dist/KharchaGatha.app"
if [ "${1:-}" = "--install" ]; then
  if pgrep -xq KharchaGatha; then
    echo "Quit KharchaGatha first, then run this again." >&2
    exit 1
  fi
  # Your data is not inside the app, so replacing it is safe.
  rm -rf /Applications/KharchaGatha.app
  ditto dist/KharchaGatha.app /Applications/KharchaGatha.app
  echo "Installed. Open KharchaGatha from Applications or Spotlight."
fi
