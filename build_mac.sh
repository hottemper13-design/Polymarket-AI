#!/bin/bash
# Builds "Poly AI.app" (both bots) on a Mac, tests it, and zips it into dist/.
#   bash build_mac.sh            needs Python 3.11+ and internet
set -euo pipefail
cd "$(dirname "$0")"
VERSION="${1:-$(sed -n 's/^APP_VERSION = "\([^"]*\)".*/\1/p' caller_app.py)}"
[ "$(uname -m)" = arm64 ] && CHIP=apple-silicon || CHIP=intel
NAME="Poly AI"; APP="dist/$NAME.app"; ZIP="PolyAI-mac-$CHIP.zip"
sed -i '' "s/^APP_VERSION = \"[^\"]*\"/APP_VERSION = \"$VERSION\"/" caller_app.py

python3 -m pip install -r requirements.txt pyinstaller pillow pyflakes
python3 -m pyflakes btc_engine.py caller_app.py updater.py five_m.py phone_server.py live_check.py tape_backtest.py look_font.py look_wood.py sounds.py

# the 5M bot, from its own repo
rm -rf build/five_m && mkdir -p build
git clone --depth 1 https://github.com/hottemper13-design/5M-Poly-AI build/five_m
python3 -m py_compile build/five_m/btc5_call_bot.py

python3 -m PyInstaller --noconfirm --clean --windowed --name "$NAME" --icon app.ico \
  --osx-bundle-identifier com.hottemper13.polyai \
  --add-data app.ico:. --add-data build/five_m/btc5_call_bot.py:five_m_bot \
  --collect-submodules websockets --collect-all polymarket_us --collect-all httpx --collect-all nacl --collect-all certifi \
  --hidden-import _cffi_backend --hidden-import btc_engine --hidden-import updater --hidden-import phone_server \
  --hidden-import five_m --hidden-import live_check --hidden-import tape_backtest --hidden-import look_font --hidden-import look_wood --hidden-import sounds --hidden-import sound_data --hidden-import one_app --hidden-import mac_support --hidden-import Foundation \
  --exclude-module tkinter --exclude-module matplotlib --exclude-module PyQt5 --exclude-module PyQt6 \
  caller_app.py

PLIST="$APP/Contents/Info.plist"
/usr/libexec/PlistBuddy -c "Set :CFBundleShortVersionString $VERSION" "$PLIST"
/usr/libexec/PlistBuddy -c "Add :CFBundleVersion string $VERSION" "$PLIST" 2>/dev/null \
  || /usr/libexec/PlistBuddy -c "Set :CFBundleVersion $VERSION" "$PLIST"
codesign --force --deep --sign - "$APP"          # free "ad-hoc" signature; Apple silicon requires one
codesign --verify --deep --strict "$APP"

BIN="$APP/Contents/MacOS/$NAME"
"$BIN" --self-test || { cat "${TMPDIR:-/tmp}/btc15m_selftest.txt"; exit 1; }
echo "15M self-test passed"

# run the packaged 5M engine for real and wait for its dashboard
T=$(mktemp -d); cp build/five_m/btc5_call_bot.py "$T/"
POLY5M_DIR="$T" "$BIN" --engine --app > "$T/out.log" 2>&1 &
PID=$!; OK=0
for _ in $(seq 60); do
  P=$(cat "$T/app_port_5m.txt" 2>/dev/null || echo 8791)
  if curl -fs "http://127.0.0.1:$P/api/state" > "$T/state.json"; then OK=1; break; fi
  sleep 1
done
sleep 15; cat "$T/out.log" "$T/btc5_call_bot.log" 2>/dev/null | tail -40 || true
if grep -q CERTIFICATE_VERIFY_FAILED "$T/out.log" "$T/btc5_call_bot.log"; then OK=0; fi
curl -fs "http://127.0.0.1:${P:-8791}/api/quit" >/dev/null || true
sleep 3; kill "$PID" 2>/dev/null || true
[ "$OK" = 1 ] || { echo "the packaged 5M engine failed its test"; exit 1; }
echo "5M engine test passed"

(cd dist && ditto -c -k --sequesterRsrc --keepParent "$NAME.app" "$ZIP" && shasum -a 256 "$ZIP" > "$ZIP.sha256")
echo "Done: dist/$ZIP"
