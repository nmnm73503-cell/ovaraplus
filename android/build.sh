#!/usr/bin/env bash
# Builds a signed release APK with the Android SDK build-tools only (no Gradle).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="$(cd "$HERE/.." && pwd)"
SDK="${ANDROID_SDK_ROOT:-$HOME/Android/Sdk}"
BUILD_TOOLS="$SDK/build-tools/35.0.0"
PLATFORM="$SDK/platforms/android-35/android.jar"
JAVA_HOME="${JAVA_HOME:-/snap/android-studio/256/jbr}"
export JAVA_HOME
export PATH="$JAVA_HOME/bin:$PATH"
OUT="$HERE/build"
MIN_SDK=26
TARGET_SDK=35
VERSION_CODE="${VERSION_CODE:-1}"
VERSION_NAME="${VERSION_NAME:-1.0.0}"

for tool in aapt2 d8 zipalign apksigner; do
  [ -x "$BUILD_TOOLS/$tool" ] || { echo "missing $BUILD_TOOLS/$tool" >&2; exit 1; }
done
[ -f "$PLATFORM" ] || { echo "missing $PLATFORM" >&2; exit 1; }

rm -rf "$OUT"
mkdir -p "$OUT/res" "$OUT/classes" "$OUT/dex"

"$BUILD_TOOLS/aapt2" compile --dir "$HERE/app/src/main/res" -o "$OUT/res/res.zip"

"$BUILD_TOOLS/aapt2" link \
  -o "$OUT/base.apk" \
  -I "$PLATFORM" \
  --manifest "$HERE/app/src/main/AndroidManifest.xml" \
  --min-sdk-version "$MIN_SDK" \
  --target-sdk-version "$TARGET_SDK" \
  --version-code "$VERSION_CODE" \
  --version-name "$VERSION_NAME" \
  --java "$OUT/gen" \
  "$OUT/res/res.zip"

find "$HERE/app/src/main/java" "$OUT/gen" -name '*.java' | sed 's/.*/"&"/' > "$OUT/sources.txt"
"$JAVA_HOME/bin/javac" --release 17 -nowarn \
  -classpath "$PLATFORM" \
  -d "$OUT/classes" @"$OUT/sources.txt"

find "$OUT/classes" -name '*.class' -print0 | xargs -0 "$BUILD_TOOLS/d8" \
  --release --min-api "$MIN_SDK" --lib "$PLATFORM" --output "$OUT/dex"

cp "$OUT/base.apk" "$OUT/unaligned.apk"
(cd "$OUT/dex" && zip -q "$OUT/unaligned.apk" classes.dex)

"$BUILD_TOOLS/zipalign" -p -f 4 "$OUT/unaligned.apk" "$OUT/aligned.apk"

KEYSTORE="${OVARA_KEYSTORE:-$HERE/ovara-release.jks}"
if [ ! -f "$KEYSTORE" ]; then
  "$JAVA_HOME/bin/keytool" -genkeypair -v -keystore "$KEYSTORE" \
    -alias ovara -keyalg RSA -keysize 2048 -validity 10950 \
    -storepass ovaraplus -keypass ovaraplus \
    -dname "CN=Ovara Plus, O=Ovara, C=US" >/dev/null
fi

"$BUILD_TOOLS/apksigner" sign --ks "$KEYSTORE" --ks-pass pass:ovaraplus \
  --key-pass pass:ovaraplus --out "$HERE/ovara-plus.apk" "$OUT/aligned.apk"
"$BUILD_TOOLS/apksigner" verify --print-certs "$HERE/ovara-plus.apk" | head -3

echo "built $HERE/ovara-plus.apk"
