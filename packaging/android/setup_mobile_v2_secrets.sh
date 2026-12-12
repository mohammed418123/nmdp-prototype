#!/usr/bin/env bash
# Run once in an authenticated GitHub Codespace or trusted admin environment.
# Never print, commit, or upload the private key as a build artifact.
set -euo pipefail
umask 077
REPO="mohammed418123/nmdp-prototype"
gh auth status >/dev/null 2>&1 || { echo "Authenticate GitHub CLI as the repository owner first."; exit 1; }
for cmd in openssl keytool base64; do command -v "$cmd" >/dev/null || { echo "Required tool missing: $cmd"; exit 1; }; done
names="$(gh secret list --repo "$REPO" --app actions --json name --jq '.[].name')"
for name in NMDP_CHANNEL_PRIVATE_KEY_V2 NMDP_ANDROID_KEYSTORE_B64_V2 NMDP_ANDROID_KEYSTORE_PASS_V2; do
  if grep -qx "$name" <<< "$names"; then
    echo "Existing signing secret found: $name. Stopping to avoid replacing a key."
    exit 1
  fi
done
dir="$(mktemp -d "$HOME/.nmdp-v2-signing.XXXXXXXX")"
chmod 700 "$dir"
trap 'echo "Signing backup retained privately in $dir; do not upload it to Git or share it."' EXIT
openssl genpkey -algorithm RSA -pkeyopt rsa_keygen_bits:3072 -out "$dir/channel.pem" 2>/dev/null
openssl rand -hex 24 | tr -d '\n' > "$dir/pass"
keytool -genkeypair -storetype PKCS12 -keystore "$dir/sign.keystore" -alias nmdp -keyalg RSA -keysize 3072 -validity 10000 -storepass:file "$dir/pass" -keypass:file "$dir/pass" -dname "CN=NMDP Trial V2, C=YE" >/dev/null 2>&1
gh secret set NMDP_CHANNEL_PRIVATE_KEY_V2 --repo "$REPO" --app actions < "$dir/channel.pem"
base64 -w0 "$dir/sign.keystore" | gh secret set NMDP_ANDROID_KEYSTORE_B64_V2 --repo "$REPO" --app actions
gh secret set NMDP_ANDROID_KEYSTORE_PASS_V2 --repo "$REPO" --app actions < "$dir/pass"
echo "All three signing secrets have been configured."
gh secret list --repo "$REPO" --app actions --json name --jq '.[].name'
