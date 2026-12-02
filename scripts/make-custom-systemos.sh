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
ls -l /Volumes/SystemOS/System/Library/Caches/com.apple.dyld | head -5

hdiutil detach "$work/src" >/dev/null
hdiutil detach /Volumes/SystemOS >/dev/null

plist="$work/attach.plist"
hdiutil attach -readonly -nomount -plist "$work/custom.dmg" >"$plist"
dev=$(plutil -extract system-entities.0.dev-entry raw -o - "$plist")
raw="/dev/r${dev#/dev/}"
echo "raw device $raw"
dd if="$raw" of="$OUT" bs=1m status=none
hdiutil detach "$dev" >/dev/null

ls -l "$OUT"
shasum -a 256 "$OUT"
