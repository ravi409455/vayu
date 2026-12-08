#!/usr/bin/env bash
# Put the build's own install profiles (.dm, made by the Android build) into its APK, and sign it again:
#   add-install-profile.sh <apk output folder> <keystore.properties> <build-tools folder>
# The app's updater hands the profile to Android with the APK, so the new app is compiled while it
# installs (core/update/Install.kt). The profile belongs to the compiled code, which this leaves as it is.
set -euo pipefail
OUT=$1 PROPS=$2 BT=$3
apk=$(find "$OUT" -maxdepth 1 -name '*.apk')
[[ -f "$apk" ]] || { echo "no single APK in $OUT" >&2; exit 1; }
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
mkdir -p "$work/assets/install"
while read -r min dm; do cp "$OUT/$dm" "$work/assets/install/$min.dm"; done < <(
  python3 -c 'import json, sys
for p in json.load(open(sys.argv[1]))["baselineProfiles"]: print(p["minApi"], p["baselineProfiles"][0])' "$OUT/output-metadata.json")
[[ -f "$work/assets/install/31.dm" && -f "$work/assets/install/28.dm" ]] || { echo "the build made no install profiles" >&2; exit 1; }
cp "$apk" "$work/in.apk"
(cd "$work" && zip -q in.apk assets/install/28.dm assets/install/31.dm)
"$BT/zipalign" -P 16 -f 4 "$work/in.apk" "$work/out.apk"
prop() { sed -n "s/^$1=//p" "$PROPS"; }
export KS_PASS KEY_PASS
KS_PASS=$(prop storePassword) KEY_PASS=$(prop keyPassword)
"$BT/apksigner" sign --ks "$(prop storeFile)" --ks-key-alias "$(prop keyAlias)" --ks-pass env:KS_PASS --key-pass env:KEY_PASS \
  --out "$apk" "$work/out.apk"
echo "added install profiles to $(basename "$apk")"
