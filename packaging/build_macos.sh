#!/usr/bin/env bash
# Build Lets Learn.app and a .dmg.  Must be run ON a Mac (PyInstaller cannot cross-compile).
# Usage: bash packaging/build_macos.sh
# Optional signing/notarization: export CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)"
#                                export NOTARY_PROFILE="<notarytool keychain profile>"
set -euo pipefail
cd "$(dirname "$0")/.."

if [ -n "${PYTHON:-}" ]; then
  PY="$PYTHON"
elif command -v python3.12 >/dev/null 2>&1; then
  PY="python3.12"
else
  PY="python3"
fi

[ -d .venv-mac ] || "$PY" -m venv .venv-mac
source .venv-mac/bin/activate
pip install -r requirements.txt -r packaging/requirements-build.txt
export PYTHONPATH="$PWD"
python packaging/prefetch_models.py
pyinstaller packaging/lets-learn.spec --noconfirm --distpath dist --workpath build/pyi

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  codesign --deep --force --options runtime --timestamp --sign "$CODESIGN_IDENTITY" "dist/Lets Learn.app"
else
  # Ad-hoc signature so Apple Silicon (arm64) allows launching the bundle locally.
  codesign --deep --force --sign - "dist/Lets Learn.app"
fi

rm -rf build/dmg && mkdir -p build/dmg
ditto "dist/Lets Learn.app" "build/dmg/Lets Learn.app"
cp packaging/macos_setup_url.command "build/dmg/Setup bavatini-lets-learn URL.command"
chmod +x "build/dmg/Setup bavatini-lets-learn URL.command"
ln -s /Applications build/dmg/Applications
ARCH=$(uname -m)

for attempt in 1 2 3; do
  if hdiutil create -volname "Lets Learn" -srcfolder build/dmg -ov -format UDZO "dist/Lets-Learn-$ARCH.dmg"; then
    break
  fi
  if [ "$attempt" -eq 3 ]; then
    echo "ERROR: hdiutil failed after 3 attempts" >&2
    exit 1
  fi
  sleep 3
done

if [ -n "${CODESIGN_IDENTITY:-}" ] && [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "dist/Lets-Learn-$ARCH.dmg" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "dist/Lets-Learn-$ARCH.dmg"
fi
echo "Done: dist/Lets-Learn-$ARCH.dmg"
