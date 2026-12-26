#!/usr/bin/env bash
# One-time setup on macOS so http://bavatini-lets-learn/ and http://bavatini-api:8000 route to Lets Learn.
# Double-click this file from the DMG (or run: bash "Setup bavatini-lets-learn URL.command").
set -euo pipefail

HOST_LINE="127.0.0.1 bavatini-lets-learn bavatini-api # Lets Learn"
ANCHOR_NAME="com.bavatini.letslearn"
ANCHOR="/etc/pf.anchors/$ANCHOR_NAME"
PF_CONF="/etc/pf.conf"
PLIST="/Library/LaunchDaemons/$ANCHOR_NAME.pf.plist"

echo "Configuring http://bavatini-lets-learn/ and http://bavatini-api:8000 for Lets Learn (administrator password required)..."

if ! grep -q "bavatini-lets-learn" /etc/hosts || ! grep -q "bavatini-api" /etc/hosts; then
  printf "\n%s\n" "$HOST_LINE" | sudo tee -a /etc/hosts >/dev/null
  echo "Added bavatini-lets-learn and bavatini-api to /etc/hosts"
else
  echo "bavatini-lets-learn and bavatini-api are already present in /etc/hosts"
fi

echo "rdr pass on lo0 inet proto tcp from any to 127.0.0.1 port 80 -> 127.0.0.1 port 8501" | sudo tee "$ANCHOR" >/dev/null
sudo chmod 644 "$ANCHOR"

# Register the anchor in /etc/pf.conf (idempotently) respecting pf.conf section ordering.
if ! grep -q "rdr-anchor \"$ANCHOR_NAME\"" "$PF_CONF"; then
  sudo cp "$PF_CONF" "$PF_CONF.bak.letslearn"
  if grep -q 'rdr-anchor "com\.apple/\*"' "$PF_CONF"; then
    sudo awk -v line="rdr-anchor \"$ANCHOR_NAME\"" '
      { print }
      /rdr-anchor "com\.apple\/\*"/ && !done { print line; done=1 }
    ' "$PF_CONF.bak.letslearn" | sudo tee "$PF_CONF" >/dev/null
  else
    printf "\nrdr-anchor \"%s\"\n" "$ANCHOR_NAME" | sudo tee -a "$PF_CONF" >/dev/null
  fi
fi

if ! grep -q "load anchor \"$ANCHOR_NAME\"" "$PF_CONF"; then
  printf "load anchor \"%s\" from \"%s\"\n" "$ANCHOR_NAME" "$ANCHOR" | sudo tee -a "$PF_CONF" >/dev/null
fi

sudo tee "$PLIST" >/dev/null <<'EOF'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key>
  <string>com.bavatini.letslearn.pf</string>
  <key>ProgramArguments</key>
  <array>
    <string>/sbin/pfctl</string>
    <string>-ef</string>
    <string>/etc/pf.conf</string>
  </array>
  <key>RunAtLoad</key>
  <true/>
</dict>
</plist>
EOF
sudo chown root:wheel "$PLIST"
sudo chmod 644 "$PLIST"

sudo pfctl -ef "$PF_CONF" 2>/dev/null || sudo pfctl -f "$PF_CONF"
sudo launchctl bootout system "$PLIST" 2>/dev/null || true
sudo launchctl bootstrap system "$PLIST"

echo "Done! Lets Learn is now available at http://bavatini-lets-learn/ (API: http://bavatini-api:8000) when running."
