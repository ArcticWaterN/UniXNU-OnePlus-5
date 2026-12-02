#!/usr/bin/env python3
"""Attach the exact iPadOS OS/SystemOS media and sign VerifiedRoot manifests.

This is the B-line macOS host step.  It uses the original UDIF members from the
IPSW, an ephemeral 3072-bit owner key, and kits/VerifiedRoot/tools/manifest.py.
It deliberately does not need the A-line build/verified-root-host dylib: the
manifest.make() call hashes every 4 KiB block and verifies the RSA signature
with openssl before writing manifest.bin.
"""
import hashlib
import importlib.util
import json
import os
import plistlib
import subprocess
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".cache/firmware/target-volumes"
KEYS = ROOT / "build/verified-root-host/keys"
KEYS.mkdir(parents=True, exist_ok=True)
owner = KEYS / "owner.pem"
public = KEYS / "owner-public.pem"
if not owner.is_file():
    subprocess.run(["openssl", "genrsa", "-out", str(owner), "3072"], check=True)
if not public.is_file():
    subprocess.run(["openssl", "rsa", "-in", str(owner), "-pubout", "-out", str(public)], check=True)

spec = importlib.util.spec_from_file_location("verified_manifest", ROOT / "kits/VerifiedRoot/tools/manifest.py")
manifest = importlib.util.module_from_spec(spec)
spec.loader.exec_module(manifest)


def attach(source):
    mount = CACHE / (source.name + ".mount")
    mount.mkdir(parents=True, exist_ok=True)
    subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True, text=True)
    subprocess.run(["hdiutil", "attach", "-readonly", "-nobrowse", "-mountpoint", str(mount), str(source)],
                   check=True, capture_output=True, text=True)
    images = plistlib.loads(subprocess.check_output(["hdiutil", "info", "-plist"]))["images"]
    found = [item for item in images if Path(item["image-path"]).resolve() == source.resolve()
             and item.get("writeable") is False]
    if len(found) != 1:
        raise SystemExit(f"no read-only attachment for {source}")
    entities = found[0]["system-entities"]
    whole = [item["dev-entry"] for item in entities if item.get("content-hint") == "GUID_partition_scheme"]
    if len(whole) != 1:
        whole = [entities[0]["dev-entry"]]
    info = plistlib.loads(subprocess.check_output(["diskutil", "info", "-plist", whole[0]]))
    volume = plistlib.loads(subprocess.check_output(["diskutil", "info", "-plist", str(mount)]))
    return mount, whole[0], info, volume


def sign(name, filename, expected_sha, expected_size, expected_uuid):
    source = CACHE / filename
    if not source.is_file():
        raise SystemExit(f"missing original media: {source}")
    digest = hashlib.sha256()
    with source.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    if digest.hexdigest() != expected_sha:
        raise SystemExit(f"{filename} is not the expected original compressed member")
    mount, device, info, volume = attach(source)
    try:
        if (info.get("BusProtocol") != "Disk Image" or info.get("Writable") is not False or
                info.get("DeviceNode") != device or info.get("TotalSize") != expected_size or
                volume.get("VolumeUUID") != str(expected_uuid).upper() or volume.get("Writable") is not False):
            raise SystemExit(f"unexpected media metadata for {filename}: {info} / {volume}")
        disk = Path("/dev/r" + Path(device).name)
        output = ROOT / "build" / ("verified-root-" + name)
        with disk.open("rb", buffering=1024 * 1024) as stream:
            record = manifest.make(stream, expected_size, owner, public, expected_uuid, 1, output)
        print(json.dumps(record, indent=2))
    finally:
        subprocess.run(["hdiutil", "detach", str(mount), "-force"], capture_output=True, text=True)


if not (ROOT / "build/verified-root-os/manifest.bin").is_file():
    sign("os", "044-76040-038.dmg",
         "3f99b859c9728379110b66657c7b15285bcb1925ad8b5726542e2cdcf8b1028d",
         6077580800, uuid.UUID("04769D26-2CA0-4825-B443-E2E5F88300F2"))

# The unsealed APFS image that carries only the dyld shared cache replaces the
# original sealed SystemOS volume: the IPSW volume has no bootable root
# snapshot, so the kernel cannot mount it as a sealed SystemOS.
custom = Path(os.environ.get("CUSTOM_SYSTEMOS_IMAGE", str(ROOT / "build/custom-systemos.img")))
if custom.is_file():
    size = custom.stat().st_size
    output = ROOT / "build/verified-root-systemos"
    with custom.open("rb", buffering=1024 * 1024) as stream:
        record = manifest.make(stream, size, owner, public,
                               uuid.UUID("8846FE78-2910-4297-AF97-D59BB6F8FC16"), 1, output)
    print(json.dumps(record, indent=2))
else:
    sign("systemos", "044-76034-038.dmg",
         "b4908cde41d23e6bc05e6af51a2c9eeb00cf0f863a6a18b1600c96a3fd70414f",
         3303014400, uuid.UUID("8846FE78-2910-4297-AF97-D59BB6F8FC16"))
