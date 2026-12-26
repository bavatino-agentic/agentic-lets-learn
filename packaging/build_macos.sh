#!/usr/bin/env bash
# Build Lets Learn.app and a .dmg.  Must be run ON a Mac (PyInstaller cannot cross-compile).
# Usage: bash packaging/build_macos.sh
# Signing/notarization:
#   export CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)"
#   export NOTARY_PROFILE="<notarytool keychain profile>"
#   export REQUIRE_SIGNING=1   # fail instead of ad-hoc signing (used for tagged releases)
set -euo pipefail
cd "$(dirname "$0")/.."

# Fail fast on missing or partial signing/notarization configuration.
has_identity=0
has_notary=0
[ -n "${CODESIGN_IDENTITY:-}" ] && has_identity=1
[ -n "${NOTARY_PROFILE:-}" ] && has_notary=1

if [ "${REQUIRE_SIGNING:-0}" = "1" ] && { [ "$has_identity" -eq 0 ] || [ "$has_notary" -eq 0 ]; }; then
  echo "ERROR: REQUIRE_SIGNING=1 requires both CODESIGN_IDENTITY and NOTARY_PROFILE." >&2
  exit 1
fi
if [ "$has_identity" -ne "$has_notary" ]; then
  echo "ERROR: Partial signing configuration detected; set both CODESIGN_IDENTITY and NOTARY_PROFILE (or neither for unsigned local builds)." >&2
  exit 1
fi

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

if [ "$has_identity" -eq 1 ]; then
  codesign --deep --force --options runtime --timestamp --sign "$CODESIGN_IDENTITY" "dist/Lets Learn.app"
else
  # Ad-hoc signature only for non-release local/manual builds on Apple Silicon.
  codesign --deep --force --sign - "dist/Lets Learn.app"
fi

rm -rf build/dmg && mkdir -p build/dmg
ditto "dist/Lets Learn.app" "build/dmg/Lets Learn.app"
cp packaging/macos_setup_url.command "build/dmg/Setup bavatini-lets-learn URL.command"
chmod +x "build/dmg/Setup bavatini-lets-learn URL.command"
ln -s /Applications build/dmg/Applications
ARCH=$(uname -m)
DMG_PATH="dist/Lets-Learn-$ARCH.dmg"

for attempt in 1 2 3; do
  if hdiutil create -volname "Lets Learn" -srcfolder build/dmg -ov -format UDZO "$DMG_PATH"; then
    break
  fi
  if [ "$attempt" -eq 3 ]; then
    echo "ERROR: hdiutil failed after 3 attempts" >&2
    exit 1
  fi
  sleep 3
done

if [ "$has_identity" -eq 1 ] && [ "$has_notary" -eq 1 ]; then
  xcrun notarytool submit "$DMG_PATH" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG_PATH"
fi

if [ ! -s "$DMG_PATH" ]; then
  echo "ERROR: Expected macOS installer $DMG_PATH was not produced or is empty." >&2
  exit 1
fi

echo "Done: $DMG_PATH"
