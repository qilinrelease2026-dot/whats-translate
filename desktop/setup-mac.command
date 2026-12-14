#!/usr/bin/env bash
# WhatsTranslate - create standalone app shortcuts (macOS / Linux)
# Opens WhatsApp Web and the phrasebook in a browser app window,
# where the Chrome/Edge translation extension works normally.
set -euo pipefail

# ---- Change this if your gateway runs on another address ----
GATEWAY="http://127.0.0.1:8765"

echo ""
echo "============================================================"
echo " WhatsTranslate - Desktop Shortcut Setup (macOS / Linux)"
echo "============================================================"
echo ""

# ---- Locate Chrome or Edge ----
BROWSER=""
CANDIDATES=(
  "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
  "$HOME/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
  "/usr/bin/google-chrome"
  "/usr/bin/chromium"
  "/usr/bin/microsoft-edge"
  "/opt/google/chrome/chrome"
)
for c in "${CANDIDATES[@]}"; do
  if [ -x "$c" ]; then BROWSER="$c"; break; fi
done
if [ -z "$BROWSER" ] && command -v google-chrome >/dev/null 2>&1; then
  BROWSER="$(command -v google-chrome)"
fi
if [ -z "$BROWSER" ] && command -v chromium >/dev/null 2>&1; then
  BROWSER="$(command -v chromium)"
fi

if [ -z "$BROWSER" ]; then
  echo " [ERROR] Chrome or Edge not found."
  echo " Install Chrome or Edge first, then run this script again."
  echo ""
  exit 1
fi
echo " Browser found: $BROWSER"
echo ""

UNAME="$(uname -s)"

if [ "$UNAME" = "Darwin" ]; then
  # ---- macOS: create real .app bundles on the Desktop ----
  DEST="$HOME/Desktop"
  make_app() {
    local name="$1" url="$2" slug="$3" app="$DEST/$1.app"
    mkdir -p "$app/Contents/MacOS"
    cat > "$app/Contents/Info.plist" <<PLIST
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>$name</string>
  <key>CFBundleExecutable</key><string>launcher</string>
  <key>CFBundleIdentifier</key><string>com.whatstranslate.$slug</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>LSMinimumSystemVersion</key><string>10.13</string>
</dict>
</plist>
PLIST
    cat > "$app/Contents/MacOS/launcher" <<LAUNCH
#!/bin/bash
exec "$BROWSER" --app="$url"
LAUNCH
    chmod +x "$app/Contents/MacOS/launcher"
    echo " [OK] $name.app"
  }
  make_app "WhatsApp Work" "https://web.whatsapp.com" "whatsapp-work"
  make_app "WhatsTranslate Phrasebook" "$GATEWAY/m" "phrasebook"
  echo ""
  echo " Note: on first open, right-click the .app and choose Open"
  echo " if macOS warns about an unidentified developer."
else
  # ---- Linux: create .desktop launchers ----
  DEST="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
  mkdir -p "$DEST"
  make_desktop() {
    local name="$1" url="$2" file="$DEST/whatstranslate-$3.desktop"
    # .desktop Exec: quote both the browser path and the URL so
    # spaces in either cannot break the launcher.
    cat > "$file" <<DESKTOP
[Desktop Entry]
Type=Application
Name=$name
Comment=WhatsTranslate standalone window
Exec="$BROWSER" --app="$url"
Terminal=false
Categories=Office;Network;
DESKTOP
    chmod +x "$file"
    echo " [OK] $file"
  }
  make_desktop "WhatsApp Work" "https://web.whatsapp.com" "whatsapp"
  make_desktop "WhatsTranslate Phrasebook" "$GATEWAY/m" "phrasebook"
  echo ""
  echo " Launchers created in $DEST (find them in your app menu)."
fi

echo ""
echo "============================================================"
echo " Done. Next steps:"
echo "  1. Install the WhatsTranslate extension in Chrome/Edge."
echo "  2. Open web.whatsapp.com and scan the QR code once."
echo "  3. From now on use the new standalone app shortcut."
echo "============================================================"
echo ""
