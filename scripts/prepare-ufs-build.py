#!/usr/bin/env python3
"""CI-time device patches for the NativeUfs real-root build.

board.toml gains the NativeUfs runtime archive and the native-ufs-root boot
argument.  The prelink kit needs to lift the rebased kext set once the signed
owner manifests enlarge the kernel __DATA_CONST segment; without the lift the
emitted candidate collides with a native segment.
"""
import re
from pathlib import Path

newline = "\n"
root = Path(__file__).resolve().parents[1]
bases = [root / "device", root / "out/cheeseburger/tree"]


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
    # The linked kernel now carries the signed owner manifests, so the ESP
    # payload image must grow past the hard-coded 76 MiB.
    text = re.sub(r'(?m)^size_mib = \d+$', 'size_mib = 192', text, count=1)
    board.write_text(text)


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


for base in bases:
    board = base / "board.toml"
    if board.is_file():
        patch_board(board)
    prelink = base / "kits/NativePrelink/native_prelink.py"
    if prelink.is_file():
        patch_prelink(prelink)
    emit = base / "kits/NativePrelink/emit_prelink.py"
    if emit.is_file():
        patch_emit(emit)

print("prepare-ufs-build: device patches applied")
