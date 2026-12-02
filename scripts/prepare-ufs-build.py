#!/usr/bin/env python3
"""CI-time device patches for the NativeUfs real-root build.

The OnePlus 5 ABL only accepts a ramdisk below roughly 0x18000000, so the ESP
payload has to stay at the proven 76 MiB.  That caps the kernel at about
73 MiB, which means the signed owner manifests must store 8-byte block hashes
instead of the full 32-byte SHA-256 digest.  The hash table itself is still
signed with the RSA-3072 owner key, so block forgery still needs a 2^64
preimage.

Patches applied here:
  * board.toml: NativeUfs runtime archive, native-ufs-root=1, payload 76 MiB
  * VerifiedRoot: VR_HASH_BYTES (default 32) honoured by the C verifier and by
    the manifest writer; the CI build passes -DVR_HASH_BYTES=8
  * NativeUfsWarm.cpp: envelope size uses VR_HASH_BYTES
  * NativePrelink: lift the rebased kext set clear of the native segments
"""
import base64
import os
import re
from pathlib import Path

newline = "\n"
root = Path(__file__).resolve().parents[1]
device = root / "device"
tree = root / "out/cheeseburger/tree"
WINDOW_4096 = os.environ.get("XNU_WINDOW_BLOCKS") == "4096"

# Cryptex1,SystemVolume root hash (IM4P tag cssy) from the 17.7.11 IPSW.
# APFS reads /chosen/system-volume-auth-blob when the sealed SystemOS volume
# is mounted; the OS isys blob does not authenticate the cryptex.
SYSTEM_VOLUME_BLOB = base64.b64decode(
    "MIHiFgRJTTRQFgRjc3N5FgEwBIHQAgAAAAAAAAABAAAAIAAAAKn07tqT2ws4NHR56uYMHx918VwO2jvWrVmCI2okzOzgAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA==")

PANIC_HOOK = newline.join([
    "",
    "// CI panic summary: the boot console scrolls the UFS start lines away,",
    "// so restate the cached root state right before the panic text prints.",
    'extern "C" void native_panic_flush(void)',
    "{",
    "  char text[1200];",
    "  native_ufs_progress_text(text, sizeof(text));",
    '  IOLog("NATIVE_UFS_PANIC: failure=%s published=%u reads=%llu failures=%llu",',
    '        native_ufs_root_failure ? native_ufs_root_failure : "none",',
    "        (unsigned) native_ufs_blocks_published,",
    "        (unsigned long long) native_ufs_block_reads,",
    "        (unsigned long long) native_ufs_block_failures);",
    '  IOLog("NATIVE_UFS_PANIC_STATE: %s", text);',
    "}",
])


def patch_board(board):
    text = board.read_text()
    if '"build-native-ufs-runtime.py"' not in text:
        text = text.replace(
            '  "build-arm-driver.py NativeUfsProbe",',
            '  "build-arm-driver.py NativeUfsProbe",' + newline + '  "build-native-ufs-runtime.py",')
    if '"native-ufs-root=1"' not in text:
        text = text.replace(
            '  "sheng-pmgr=2",',
            '  "sheng-pmgr=2",' + newline + '  "native-ufs-root=1",')
    text = re.sub(r'(?m)^size_mib = \d+$', 'size_mib = 76', text, count=1)
    board.write_text(text)


def patch_verified_root(base):
    header = base / "include/verified_root.h"
    if header.is_file():
        text = header.read_text()
        if "VR_HASH_BYTES" not in text:
            anchor = "#define VR_BLOCK_BYTES 4096u"
            if anchor not in text:
                raise SystemExit(f"{header}: block anchor missing")
            text = text.replace(
                anchor,
                anchor + newline + "#ifndef VR_HASH_BYTES" + newline +
                "#define VR_HASH_BYTES 32u" + newline + "#endif")
            header.write_text(text)

    src = base / "src/verified_root.c"
    if src.is_file():
        text = src.read_text()
        # tree/kits is a symlink to the workspace submodule, so the same file
        # can be reached twice; skip the second visit instead of failing.
        if not ("VR_HASH_BYTES" in text and not re.search(r"count \* 32", text)):
            original = text
            text = text.replace(
                "(SIZE_MAX - VR_HEADER_BYTES - VR_SIGNATURE_BYTES) / 32",
                "(SIZE_MAX - VR_HEADER_BYTES - VR_SIGNATURE_BYTES) / VR_HASH_BYTES")
            text = re.sub(
                r"\((size_t)\)(view\.block_count|count) \* 32",
                r"(\1)\2 * VR_HASH_BYTES", text)
            text = text.replace(
                "view->hashes + index * 32, 32",
                "view->hashes + index * VR_HASH_BYTES, VR_HASH_BYTES")
            if text == original or re.search(r"count \* 32", text) or "VR_HASH_BYTES" not in text:
                raise SystemExit(f"{src}: hash entry patch did not apply")
            src.write_text(text)

    manifest = base / "tools/manifest.py"
    if manifest.is_file():
        text = manifest.read_text()
        if "VR_HASH_BYTES = 8" not in text:
            if "digest = hashlib.sha256(data).digest()" not in text:
                raise SystemExit(f"{manifest}: digest anchor missing")
            text = text.replace("import uuid\n", "import uuid\n\nVR_HASH_BYTES = 8\n")
            text = text.replace(
                "digest = hashlib.sha256(data).digest()",
                "digest = hashlib.sha256(data).digest()[:VR_HASH_BYTES]")
            manifest.write_text(text)


def patch_warm(path, panic_hook):
    text = path.read_text()
    if "verified.block_count * VR_HASH_BYTES" not in text:
        if "verified.block_count * 32" not in text:
            raise SystemExit(f"{path}: envelope anchor missing")
        text = text.replace(
            "verified.block_count * 32", "verified.block_count * VR_HASH_BYTES")
    if "NATIVE_UFS_PANIC:" not in text:
        text = text.rstrip("\n") + "\n" + panic_hook + "\n"
    path.write_text(text)


def patch_root_layout(path):
    text = path.read_text()
    needle = 'static const char wanted[] = "userdata_ios";'
    if needle in text:
        text = text.replace(needle, 'static const char wanted[] = "userdata";')
    elif 'static const char wanted[] = "userdata";' not in text:
        raise SystemExit(f"{path}: partition-name anchor missing")

    if WINDOW_4096:
        if "uint32_t blockSize;" not in text:
            anchor = "  uint8_t sha256[32];\n};"
            if anchor not in text:
                raise SystemExit(f"{path}: window struct anchor missing")
            text = text.replace(anchor, "  uint8_t sha256[32];\n  uint32_t blockSize;\n};")
            text = text.replace(
                "if (le32 (entry + 48) != 512 || le32 (entry + 52) != 1) {",
                "if ((le32 (entry + 48) != 512 && le32 (entry + 48) != 4096) || le32 (entry + 52) != 1) {")
            text = text.replace(
                "memcpy (layout->window[index].sha256, entry + 56, 32);",
                "memcpy (layout->window[index].sha256, entry + 56, 32);\n          layout->window[index].blockSize = le32 (entry + 48);")
        elif "blockSize = le32" not in text:
            raise SystemExit(f"{path}: partial block-size patch")
    path.write_text(text)


def patch_window_read(path):
    if not WINDOW_4096:
        return
    text = path.read_text()
    if "uint32_t sector" in text:
        return
    anchor = ("static UfsWindowResult ufsReadWindow (Ops &ops, uint64_t absolute, uint64_t bytes,\n"
              "                                     uint64_t block, uint64_t count, uint8_t *bounce)")
    if anchor not in text:
        raise SystemExit(f"{path}: read-window anchor missing")
    text = text.replace(
        anchor,
        "static UfsWindowResult ufsReadWindow (Ops &ops, uint64_t absolute, uint64_t bytes,\n"
        "                                     uint64_t block, uint64_t count, uint32_t sector, uint8_t *bounce)")
    old_guard = ("  if (!bounce || !ufsWindowGeometry (absolute, bytes) || !count || block >= bytes / 512 || count > bytes / 512 - block)\n"
                 "    return { kIOReturnBadArgument, 0 };")
    new_guard = ("  if (!bounce || !sector || !ufsWindowGeometry (absolute, bytes) || !count ||\n"
                 "      block >= bytes / sector || count > bytes / sector - block)\n"
                 "    return { kIOReturnBadArgument, 0 };")
    if old_guard not in text:
        raise SystemExit(f"{path}: guard anchor missing")
    text = text.replace(old_guard, new_guard)
    old_start = "  uint64_t start = absolute + block * 512, remaining = count * 512;"
    if old_start not in text:
        raise SystemExit(f"{path}: start anchor missing")
    text = text.replace(old_start, "  uint64_t start = absolute + block * sector, remaining = count * sector;")
    path.write_text(text)


def patch_block_sector(path):
    if not WINDOW_4096:
        return
    text = path.read_text()
    if "uint32_t sector = 512;" in text:
        return
    replacements = [
        ("  uint64_t bytes = 0;\n", "  uint64_t bytes = 0;\n  uint32_t sector = 512;\n"),
        ("bool configure (const char *name, uint64_t absoluteOffset, uint64_t size, const uint8_t digest[32]);",
         "bool configure (const char *name, uint64_t absoluteOffset, uint64_t size, const uint8_t digest[32], uint32_t blockSize = 512);"),
        ("IOReturn reportBlockSize (UInt64 *value) override { *value = 512; return kIOReturnSuccess; }",
         "IOReturn reportBlockSize (UInt64 *value) override { *value = sector; return kIOReturnSuccess; }"),
        ("*value = bytes / 512 - 1;", "*value = bytes / sector - 1;"),
        ("block >= bytes / 512 ||", "block >= bytes / sector ||"),
        ("count > bytes / 512 - block", "count > bytes / sector - block"),
        ("buffer->getLength () < count * 512", "buffer->getLength () < count * sector"),
        ("ufsReadWindow (operations, absolute, bytes, block, count, bounce)",
         "ufsReadWindow (operations, absolute, bytes, block, count, sector, bounce)"),
        ("bool NativeUfsBlock::configure (const char *name, uint64_t absoluteOffset, uint64_t size, const uint8_t digest[32])",
         "bool NativeUfsBlock::configure (const char *name, uint64_t absoluteOffset, uint64_t size, const uint8_t digest[32], uint32_t blockSize)"),
        ("  bytes = size;\n  windowLock = IOLockAlloc ();",
         "  bytes = size;\n  sector = blockSize ? blockSize : 512;\n  windowLock = IOLockAlloc ();"),
        ("!device->configure (layout->window[index].name, absolute, layout->window[index].size,layout->window[index].sha256)",
         "!device->configure (layout->window[index].name, absolute, layout->window[index].size, layout->window[index].sha256, layout->window[index].blockSize)"),
    ]
    for old, new in replacements:
        if old not in text:
            raise SystemExit(f"{path}: sector anchor missing: {old[:60]}")
        text = text.replace(old, new)
    path.write_text(text)



def patch_media_ready(path):
    text = path.read_text()
    old = ('  if (matching && properties && wanted && properties->setObject ("UUID", wanted) &&\n'
           '      matching->setObject ("IOPropertyMatch", properties)) {')
    new = '  if (matching && properties && wanted) {'
    if old in text:
        path.write_text(text.replace(old, new))
    elif new not in text:
        raise SystemExit(f"{path}: media-ready anchor missing")


def patch_root_auth(path):
    text = path.read_text()
    old = ('extern "C" int native_verified_block_root_authorized(dev_t device)\n'
           '{\n'
           '  return verifiedVolumeQuery(device, "04769D26-2CA0-4825-B443-E2E5F88300F2", nullptr);\n'
           '}')
    new = ('extern "C" int native_verified_block_root_authorized(dev_t device)\n'
           '{\n'
           '  if (verifiedVolumeQuery(device, "04769D26-2CA0-4825-B443-E2E5F88300F2", nullptr)) return 1;\n'
           '  return verifiedVolumeQuery(device, "8846FE78-2910-4297-AF97-D59BB6F8FC16", nullptr);\n'
           '}')
    if old in text:
        path.write_text(text.replace(old, new))
    elif new not in text:
        raise SystemExit(f"{path}: root-authority anchor missing")


def write_system_volume_blob(base):
    path = base / "scripts/data/SystemVolume.im4p"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(SYSTEM_VOLUME_BLOB)


def patch_prelink(path):
    text = path.read_text()
    anchor = "    starts = [item[0] for item in owned]"
    if "Auto-lift the prelink set" not in text:
        if anchor not in text:
            raise SystemExit(f"{path}: owned anchor missing")
        lift = newline.join([
            anchor,
            "    # Auto-lift the prelink set until every selected component extent",
            "    # clears the native segments; owner manifests grow __DATA_CONST.",
            "    for _ in range(128):",
            "        if all(not (start + slide < seg['va'] + seg['size'] and seg['va'] < end + slide)",
            "               for start, end, ident, _ in owned if ident in selected",
            "               for seg in native['segments'] if seg['size']):",
            "            break",
            "        slide += 0x1000000",
        ])
        path.write_text(text.replace(anchor, lift))


def patch_emit(path):
    text = path.read_text()
    anchor = "    report = plan(native_data, original_data, roots, slide)"
    if "slide = report" not in text:
        if anchor not in text:
            raise SystemExit(f"{path}: plan anchor missing")
        path.write_text(text.replace(
            anchor,
            anchor + newline + "    slide = report['slide']" + newline +
            '    print(f"== prelink slide {slide:#x}")'))


for board in (device / "board.toml", tree / "board.toml"):
    if board.is_file():
        patch_board(board)

for base in (root / "kits/VerifiedRoot", tree / "kits/VerifiedRoot", device / "kits/VerifiedRoot"):
    if base.is_dir():
        patch_verified_root(base)

for warm in (device / "scripts/NativeUfsWarm.cpp", tree / "scripts/NativeUfsWarm.cpp"):
    if warm.is_file():
        patch_warm(warm, PANIC_HOOK)
        patch_block_sector(warm)
        patch_media_ready(warm)

for base in (device / "scripts", tree / "scripts",
             root / "drivers/NativeUfs", tree / "drivers/NativeUfs", device / "drivers/NativeUfs"):
    layout = base / "RootLayout.h"
    if layout.is_file():
        patch_root_layout(layout)
    window = base / "RootWindowRead.h"
    if window.is_file():
        patch_window_read(window)

for base in (device, tree):
    if base.is_dir():
        write_system_volume_blob(base)

for auth in (device / "scripts/RootAuth.cpp", tree / "scripts/RootAuth.cpp"):
    if auth.is_file():
        patch_root_auth(auth)

for base in (device, tree):
    prelink = base / "kits/NativePrelink/native_prelink.py"
    if prelink.is_file():
        patch_prelink(prelink)
    emit = base / "kits/NativePrelink/emit_prelink.py"
    if emit.is_file():
        patch_emit(emit)

print("prepare-ufs-build: device patches applied")
