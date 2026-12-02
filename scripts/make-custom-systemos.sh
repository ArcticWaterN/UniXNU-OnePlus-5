#!/bin/bash
# Build an unsealed APFS SystemOS image that carries only the dyld shared
# cache, so the kernel can mount it at /private/preboot without a sealed
# root snapshot.  macOS runner only (hdiutil).
set -euo pipefail

DMG=${1:-out/ipsw/21H461/044-76034-038.dmg}
OUT=${2:-build/custom-systemos.img}
SIZE_MIB=${3:-4608}

test -f "$DMG"
mkdir -p "$(dirname "$OUT")"
work=$(mktemp -d)
cleanup() {
  hdiutil detach "$work/src" >/dev/null 2>&1 || true
  hdiutil detach /Volumes/SystemOS >/dev/null 2>&1 || true
  rm -rf "$work"
}
trap cleanup EXIT

mkdir -p "$work/src"
hdiutil create -size "${SIZE_MIB}m" -fs APFS -volname SystemOS -type UDIF "$work/custom.dmg" >/dev/null
hdiutil attach "$work/custom.dmg" >/dev/null
hdiutil attach -readonly -nobrowse -mountpoint "$work/src" "$DMG" >/dev/null

mkdir -p /Volumes/SystemOS/System/Library/Caches
ditto "$work/src/System/Library/Caches/com.apple.dyld" \
      /Volumes/SystemOS/System/Library/Caches/com.apple.dyld
du -sh /Volumes/SystemOS/System/Library/Caches/com.apple.dyld

hdiutil detach "$work/src" >/dev/null
hdiutil detach /Volumes/SystemOS >/dev/null

plist="$work/attach.plist"
hdiutil attach -readonly -nomount -plist "$work/custom.dmg" >"$plist"
dev=$(python3 - "$plist" <<'PY'
import plistlib
import sys

data = plistlib.load(open(sys.argv[1], "rb"))
entities = data["system-entities"]
apfs = [e for e in entities if e.get("content-hint") == "Apple_APFS"]
if not apfs:
    raise SystemExit("no Apple_APFS partition in the created image")
print(apfs[0]["dev-entry"])
PY
)
raw="/dev/r${dev#/dev/}"
echo "apfs partition $dev -> $raw"
dd if="$raw" of="$OUT" bs=1m status=none
hdiutil detach "$dev" >/dev/null

python3 - "$OUT" <<'PY'
import sys
from pathlib import Path

data = Path(sys.argv[1]).read_bytes()
print("image bytes", len(data))
print("first 64 bytes", data[:64].hex())
if b"NXSB" not in data[:4096]:
    raise SystemExit("image does not start with an APFS container")
PY
shasum -a 256 "$OUT"
