#!/usr/bin/env bash
# Build Lets Learn.app and a .dmg.  Must be run ON a Mac (PyInstaller cannot cross-compile).
# Usage: bash packaging/build_macos.sh
# Optional signing/notarization: export CODESIGN_IDENTITY="Developer ID Application: Name (TEAMID)"
#                                export NOTARY_PROFILE="<notarytool keychain profile>"
set -euo pipefail
cd "$(dirname "$0")/.."

PY=${PYTHON:-python3.12}
[ -d .venv-mac ] || $PY -m venv .venv-mac
source .venv-mac/bin/activate
pip install -r requirements.txt -r packaging/requirements-build.txt
export PYTHONPATH="$PWD"
python packaging/prefetch_models.py
pyinstaller packaging/lets-learn.spec --noconfirm --distpath dist --workpath build/pyi

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  codesign --deep --force --options runtime --timestamp --sign "$CODESIGN_IDENTITY" "dist/Lets Learn.app"
fi

rm -rf build/dmg && mkdir -p build/dmg
cp -R "dist/Lets Learn.app" build/dmg/
cp packaging/macos_setup_url.command "build/dmg/Setup bavatini-lets-learn URL.command"
chmod +x "build/dmg/Setup bavatini-lets-learn URL.command"
ln -s /Applications build/dmg/Applications
ARCH=$(uname -m)
hdiutil create -volname "Lets Learn" -srcfolder build/dmg -ov -format UDZO "dist/Lets-Learn-$ARCH.dmg"

if [ -n "${CODESIGN_IDENTITY:-}" ] && [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "dist/Lets-Learn-$ARCH.dmg" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "dist/Lets-Learn-$ARCH.dmg"
fi
echo "Done: dist/Lets-Learn-$ARCH.dmg"
