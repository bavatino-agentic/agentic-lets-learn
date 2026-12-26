#!/usr/bin/env bash
# Build Bavatino.app and a .dmg.  Must be run ON a Mac (PyInstaller cannot cross-compile).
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
pyinstaller packaging/bavatino.spec --noconfirm --distpath dist --workpath build/pyi

if [ -n "${CODESIGN_IDENTITY:-}" ]; then
  codesign --deep --force --options runtime --timestamp --sign "$CODESIGN_IDENTITY" dist/Bavatino.app
fi

rm -rf build/dmg && mkdir -p build/dmg
cp -R dist/Bavatino.app build/dmg/
ln -s /Applications build/dmg/Applications
ARCH=$(uname -m)
hdiutil create -volname "Bavatino" -srcfolder build/dmg -ov -format UDZO "dist/Bavatino-$ARCH.dmg"

if [ -n "${CODESIGN_IDENTITY:-}" ] && [ -n "${NOTARY_PROFILE:-}" ]; then
  xcrun notarytool submit "dist/Bavatino-$ARCH.dmg" --keychain-profile "$NOTARY_PROFILE" --wait
  xcrun stapler staple "dist/Bavatino-$ARCH.dmg"
fi
echo "Done: dist/Bavatino-$ARCH.dmg"
