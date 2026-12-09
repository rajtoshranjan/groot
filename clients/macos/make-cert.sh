#!/usr/bin/env bash
# Creates the "Groot Local" code-signing certificate once, in your login
# keychain, so every build of the helper is the same app to macOS and keeps its
# permissions (microphone, Accessibility, Screen Recording). It signs only this
# helper; nothing else trusts it. The keychain entry is the one thing outside
# the repo. Remove it with: security delete-identity -c "Groot Local"
set -euo pipefail

NAME="Groot Local"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"

if security find-certificate -c "$NAME" "$KEYCHAIN" >/dev/null 2>&1; then
  echo "The \"$NAME\" certificate already exists. Nothing to do."
  exit 0
fi

HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$HERE/build/cert"
mkdir -p "$WORK"
chmod 700 "$WORK"
trap 'rm -rf "$WORK"' EXIT

# A random password protects the key only on its way into the keychain.
PASS="$(/usr/bin/openssl rand -hex 16)"
/usr/bin/openssl req -x509 -newkey rsa:2048 -sha256 -days 3650 -nodes \
  -keyout "$WORK/key.pem" -out "$WORK/cert.pem" -subj "/CN=$NAME" \
  -addext "basicConstraints=critical,CA:false" \
  -addext "keyUsage=critical,digitalSignature" \
  -addext "extendedKeyUsage=critical,codeSigning" 2>/dev/null
/usr/bin/openssl pkcs12 -export -inkey "$WORK/key.pem" -in "$WORK/cert.pem" \
  -name "$NAME" -out "$WORK/groot.p12" -passout "pass:$PASS"

echo "Adding \"$NAME\" to your login keychain. macOS may ask for your password."
security import "$WORK/groot.p12" -k "$KEYCHAIN" -P "$PASS" -T /usr/bin/codesign
security add-trusted-cert -p codeSign -k "$KEYCHAIN" "$WORK/cert.pem"
echo "Done. Rebuild the helper with clients/macos/build.sh."
