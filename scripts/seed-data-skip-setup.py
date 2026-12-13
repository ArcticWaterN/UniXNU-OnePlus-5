#!/usr/bin/env python3
"""Make a Data seed that boots to SpringBoard instead of Setup: the preference changes github.com/dipa-studio/ios-sweet
(tools/sweet-root-tweaks.py) established on hardware, applied to a copy of an existing packed Data seed.

  seed-data-skip-setup.py BASE.dbr OUTPUT.dbr

BASE is a DBRDISK1 packed APFS container (drivers/DarwinBoot/Test/packed_ramdisk.py format). It is expanded to a raw image, attached
read-write on this Mac, the preference files below are merged into /private/var/mobile/Library/Preferences, and the result is packed
again. The volume UUID is unchanged. Nothing is written to Git or to the OS inputs; BASE is not modified.
  com.apple.purplebuddy            SetupDone, SetupFinishedAllSteps, SetupVersion 11, daemonizeNeedsToRun false   (skips Setup)
  com.apple.purplebuddy.notbackedup  the mini-buddy flags false
  com.apple.managedconfiguration.notbackedup  LockdownActivationIndicatesCloudConfigurationAvailable false
  com.apple.springboard            BKNoWatchdogs, FBLaunchWatchdogExceptions{com.apple.purplebuddy: 100}, MCForceShowCloudConfigurationUI false
  com.apple.migration              LastSystemVersion (no data migration on every boot)
and the container directories under /private/var/containers that on a device live on the data volume.

The image is attached with -owners off, which stores 99:99 ownership; iOS mounts the Data volume with owners
enforced and runs setupd/cfprefsd as mobile (501), so a 0600 file owned by 99 is invisible to it.  The merge
therefore makes the preference files world-readable/writable and the /mobile preference chain writable.
"""
import hashlib, json, os, plistlib, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'drivers/DarwinBoot/Test'))
import packed_ramdisk

BUILD, VERSION = '21H461', '17.7.11'
MOBILE = 501

def merge_pref(var, name, values):
    path = var / 'mobile/Library/Preferences' / (name + '.plist')
    path.parent.mkdir(parents=True, exist_ok=True)
    data = plistlib.loads(path.read_bytes()) if path.exists() else {}
    data.update(values)
    path.write_bytes(plistlib.dumps(data, fmt=plistlib.FMT_BINARY))
    os.chmod(path, 0o666)
    print('pref', name, sorted(values))

def open_to_mobile(mount):
    """The no-owners attach stores 99:99; mobile (501) must be able to read and cache the domain."""
    prefs = mount / 'mobile/Library/Preferences'
    for rel in ('mobile', 'mobile/Library', 'mobile/Library/Preferences'):
        d = mount / rel
        if d.is_dir():
            os.chmod(d, 0o777)
            print('chmod', d.relative_to(mount), oct(0o777))
    global_prefs = prefs / '.GlobalPreferences.plist'
    if not global_prefs.exists():
        global_prefs.write_bytes(plistlib.dumps({'AppleLanguages': ['en-US'], 'AppleLocale': 'en_US'},
                                                fmt=plistlib.FMT_BINARY))
        print('pref .GlobalPreferences')
    for p in prefs.glob('*.plist'):
        os.chmod(p, 0o666)
    # mobile_obliterator --init treats a Data volume without the completed-wipe
    # marker as an interrupted obliteration and erases it on every boot, which
    # also erases SetupDone.  A real device Data volume carries this marker.
    marker = mount / '.obliterated'
    if not marker.exists():
        marker.write_bytes(b'')
        print('marker .obliterated')
    os.chmod(marker, 0o666)



ACTIVATION_UUID = '6D3C0C4F-6C0E-4F1B-9E2C-3A4B5C6D7E8F'


def seed_activation(mount):
    """mobileactivationd's DataArk: pre-create its system container and the
    dev-fused Hactivation state (github.com/dipa-studio/ios-sweet)."""
    ark = {
        '-ActivationState': 'Activated',
        '-BrickState': False,
        '-BuildVersion': BUILD,
        '-ProductVersion': VERSION,
        '-DataMigrationCompleted': True,
        '-PreSydroDataMigrationCompleted': True,
    }
    base = mount / 'containers' / 'Data' / 'System' / ACTIVATION_UUID
    internal = base / 'Library' / 'internal'
    internal.mkdir(parents=True, exist_ok=True)
    meta = {
        'MCMMetadataVersion': 2,
        'MCMMetadataSchemaVersion': 1,
        'MCMMetadataIdentifier': 'com.apple.mobileactivationd',
        'MCMMetadataUUID': ACTIVATION_UUID,
        'MCMMetadataContentClass': 2,
    }
    (base / '.com.apple.mobile_container_manager.metadata.plist').write_bytes(
        plistlib.dumps(meta, fmt=plistlib.FMT_BINARY))
    (internal / 'data_ark.plist').write_bytes(plistlib.dumps(ark, fmt=plistlib.FMT_BINARY))
    # Older, pre-container store path seen in mobileactivationd's strings.
    mad = mount / 'mobile' / 'Library' / 'mad'
    mad.mkdir(parents=True, exist_ok=True)
    (mad / 'data_ark.plist').write_bytes(plistlib.dumps(ark, fmt=plistlib.FMT_BINARY))
    for d in (base, base / 'Library', internal, mad):
        os.chmod(d, 0o777)
    for f in (base / '.com.apple.mobile_container_manager.metadata.plist',
              internal / 'data_ark.plist', mad / 'data_ark.plist'):
        os.chmod(f, 0o666)
    print('activation ark', internal.relative_to(mount), mad.relative_to(mount))


def main():
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    base, output = Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve()
    if output.exists():
        sys.exit('Refuse to overwrite ' + str(output))
    blob = base.read_bytes()
    logical, extents = packed_ramdisk.regions(blob)
    with tempfile.TemporaryDirectory(prefix='data-seed-', dir=str(ROOT / 'build')) as td:
        raw = Path(td) / 'seed.raw'
        with raw.open('wb') as f:
            f.truncate(logical)
            for offset, data in extents:
                f.seek(offset)
                f.write(data)
        mount = Path(td) / 'mount'
        mount.mkdir()
        attached = plistlib.loads(subprocess.check_output(
            ['hdiutil', 'attach', '-imagekey', 'diskimage-class=CRawDiskImage', '-nobrowse', '-owners', 'off',
             '-mountpoint', str(mount), '-plist', str(raw)]))
        device = attached['system-entities'][0]['dev-entry']
        try:
            if not (mount / 'mobile').is_dir():
                sys.exit('The Data seed has no /mobile; wrong base image?')
            merge_pref(mount, 'com.apple.migration', {
                'LastSystemVersion': BUILD,
                'DMUserDataDisposition': {'SyntheticDidUpgrade': False, 'buildVersion': BUILD}})
            merge_pref(mount, 'com.apple.springboard', {
                'BKNoWatchdogs': True,
                'FBLaunchWatchdogExceptions': {'com.apple.purplebuddy': 100.0},
                'MCForceShowCloudConfigurationUI': False,
                # H325: a board with no working idle timer turns the display off about 30 s after
                # SpringBoard starts, which looks exactly like "no frames".  UniXNU-qemu's root
                # builder sets the same three keys for the same reason.
                'SBDisableAutoDim': True,
                'SBDontDimOrLockOnAC': True,
                'SBDisableIdleSleep': True})
            merge_pref(mount, 'com.apple.purplebuddy', {
                'SetupDone': True, 'SetupFinishedAllSteps': True, 'SetupVersion': 11, 'daemonizeNeedsToRun': False,
                # iOS 17's PurpleBuddy lockdown domain also exposes these aliases;
                # keep every spelling true so whichever gate budd reads is set.
                'BuddySetupDone': True, 'SetupFinished': True, 'SetupAssistantFinished': True,
                'SetupComplete': True, 'hasFinishedSetup': True, 'profileInstalled': True,
                'ForceNoBuddy': True, 'SetupState': 'SetupUsingAssistant'})
            merge_pref(mount, 'com.apple.purplebuddy.notbackedup', {
                k: False for k in ('ShouldRunDiagnosticsMiniBuddy', 'ShouldRunHSA2MiniBuddy', 'ShouldRunKeychainSyncMiniBuddy',
                                   'ShouldRunMesaMiniBuddy', 'ShouldRunPaymentMiniBuddy', 'ShouldRunStandardMiniBuddy',
                                   'SilentICDPUpgrade')})
            merge_pref(mount, 'com.apple.managedconfiguration.notbackedup', {
                'LockdownActivationIndicatesCloudConfigurationAvailable': False})
            open_to_mobile(mount)
            for sub in ('Bundle', 'Data/System', 'Shared/SystemGroup', 'Temp'):
                d = mount / 'containers' / sub
                if not d.is_dir():
                    d.mkdir(parents=True)
                    os.chmod(d, 0o755)
                    print('mkdir', d.relative_to(mount))
            seed_activation(mount)
        finally:
            subprocess.run(['hdiutil', 'detach', device], check=True)
        if raw.read_bytes()[32:36] != b'NXSB':
            sys.exit('The edited image is no APFS container any more')
        metadata = packed_ramdisk.pack(raw, output)
    report = dict(base_sha256=packed_ramdisk.inspect(base)[0]['sha256'], output=metadata,
                  preferences=['com.apple.migration', 'com.apple.springboard', 'com.apple.purplebuddy',
                               'com.apple.purplebuddy.notbackedup', 'com.apple.managedconfiguration.notbackedup'],
                  build=BUILD, source='github.com/dipa-studio/ios-sweet tools/sweet-root-tweaks.py')
    output.with_suffix('.json').write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps(report, indent=2))

if __name__ == '__main__':
    main()
