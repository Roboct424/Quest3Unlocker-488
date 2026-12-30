# Quest3Unlocker-488 - PREFLIGHT ONLY

> ## PREFLIGHT-VALIDATED - FINAL UNLOCK NOT EXECUTED - CAN HARD-BRICK
>
> **This is not a one-click unlocker.** The irreversible unlock has not been
> executed end-to-end on 488. Do not run `client.py unlock` unless you accept
> that a failure can leave the headset permanently unbootable.
>
> `client.py unlock` requires the interactive phrase
> `I UNDERSTAND UNLOCK IS IRREVERSIBLE`; it refuses non-interactive input and
> rejects `--yes`. After that `src/main.py` still asks its own `YES`.
>
> **Base: upstream v1.0.0.** Upstream later released v1.0.2 / v2.0.1, which
> add a first-time-unlock wipe of `metadata`/`userdata`/`vision`. This fork
> has **not** been rebased on those releases and does not include that wipe.
> Read `UPSTREAM-NOTICE.md` and `docs/RECOVERY.md`.
>
> Unofficial community fork/port of
> [GoshaByte/Quest3Unlocker](https://github.com/GoshaByte/Quest3Unlocker) to
> **Meta Quest 3 (`eureka`), Horizon OS build `52433670048800520` (488)**.
> Not affiliated with Meta or GoshaByte.

The tests reached real keymaster write ROP and real block-write syscalls with
byte-identical data. The irreversible writes (`0x1c -> 0x1d -> 0x1f`), the
actual `/system` patch and the `boot`/`vbmeta` flash are implemented but have
not been executed on 488 yet.

## What it does

`client.py` is a single entry point for the test ladder and the final unlock.
It expects an **already rooted** Quest 3 build 488: the port reuses cleanroot
(`/data/local/tmp/su`) or another `su`; no root exploit is bundled.

The port exploits the fact that 488 `keymaster_b` and `tz_b` have the same
loadable ELF segments as the upstream 5314 images (only trailing certificates
differ). The keymaster ROP offsets therefore stay unchanged; the port adds
488-specific system/boot/vbmeta data, cleanroot glue, a runtime bug fix and a
fastboot/fastbootd fallback.

## Quick start

Requirements: Windows x64, Python 3.14 x64, a Quest 3 on build
`52433670048800520`, USB debugging enabled, and an active cleanroot root.

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 client.py check      # offline self-test, no device
py -3.14 client.py status     # read-only device / RPMB / keymaster preflight
```

`client.py` lists all stages:

| Command | Side effects |
| --- | --- |
| `check` | None. Offline asset / ROP chain self-test. |
| `status` | Read-only: device/build/root, EL1 RPMB dump, keymaster leak. |
| `syspatch` | Read-only full `/system` hash and four-block baseline check. |
| `rop-read` | Stage-0 pivot + read-only OVR0 ROP; **reboot afterwards** before another keymaster session. |
| `noop-rpmb` | Real authenticated RPMB write of byte-identical OVR0 sector (flags stay `0x1c`; counter may advance); automatically reboots. |
| `noop-system` | Writes the four original system blocks back via blockdev/dd, verifies full hash unchanged and restores read-only. |
| `fastboot` | Reboot-mode round-trip: bootloader and fastbootd; no flashing. |
| `unlock` | **IRREVERSIBLE.** Requires the typed phrase `I UNDERSTAND UNLOCK IS IRREVERSIBLE`, then `YES` in `src/main.py`; runs final RPMB writes, syspatch, boot/vbmeta flash and reboot. |

### Safety notes

- Run the stages in order. `rop-read` leaves the keymaster command-manager state
  transiently pivoted: a new `cc_passthrough` session fails
  (`begin fail ... status=0xffffffe1`) until the headset is rebooted. Run
  `noop-rpmb` only after a fresh reboot.
- `noop-rpmb` is a real RPMB write; it writes identical bytes and leaves the
  unlock flags unchanged. `noop-system` writes identical bytes and verifies that
  the full system SHA-256 is unchanged.
- `unlock` is the point of no return. Read `STATUS.md` and the warnings in
  upstream `README.md` first. Never unplug USB during the final stage.
- `client.py unlock` refuses non-interactive input and `--yes`; the confirmation
  phrase must be typed in a real terminal. `src/main.py` asks `YES` afterwards.
- Never relock the bootloader after using this port, and do not factory-reset
  from recovery on a patched headset. Both are upstream warnings and can lead
  to an unbootable device.
- Never flash `xbl*`, `abl*`, `imagefv*`, `tz*` or `hyp*`; this port does not.

## Why the 488 port is small

`keymaster_b` and `tz_b` loadable ELF segments are byte-for-byte identical
between the original 5314 images and the 488 images from the tested headset.
Only the trailing certificate/signature area (outside all LOAD segments)
differs:

```text
keymaster 488 vs 445: 102 differing bytes at file offsets 0x5b2d1..0x5b337
tz        488 vs 445: 101 differing bytes at file offsets 0x385619..0x38567f
```

All five keymaster LOAD segments and all 33 TZ_b LOAD segments compare equal.
Therefore all keymaster addresses, the stage-0 pivot, OVR0 read/write ROP
chains and libqsee runtime offsets remain valid for 488 slot B. The port needs
488-specific system/boot/vbmeta data, cleanroot glue and a runtime bug fix.

## 488 asset facts

```text
system stock SHA-256: 3d75522aa41ad67033ea8c72338eb50a9eeb93cd69f96f6604977be27b8b8d6b
system final SHA-256: 44f47cf705cbd6e2ecb458028a1d9efe7a51f2956113d0504f8e1a4962d42f98
system image size:    960589824
patch blocks:         76631, 76772, 76954, 85006

init 488 patches:
  0x13eb60 -> b 0x281d10                 (FBE keyring stub entry)
  0x1cbdb8 -> mov w0,#0                  (security_setenforce(0))
  0x281d10..0x281e2b -> 284-byte FBE stub from original 5314 patch

system/build.prop flags:
  ro.secure 1->0; ro.adb.secure 1->0; ro.debuggable 0->1; ro.force.debuggable 0->1

boot stock SHA-256:   c934b05272b1f5eaee85ee8fb2bfb83f74181184852fdfaef08ebed38bc4414b
boot patched SHA-256: 62f777f4bb9aa865f215ed08fd262fb49bc9bd9937d39739a1f1dd9df669970d
patched boot: cmdline "enforcing=0" + ramdisk prop.default flags above
              (ramdisk LZ4 legacy, HC12, 8 MiB blocks; size 18697307)
vbmeta stock (full 64K) SHA-256:        12605721cef5f42c... ; flags 0
vbmeta_system stock (full 64K) SHA-256: 72d19229e83706ae... ; flags 0
```

The patched boot is built from stock 488 boot; only four bytes of
`prop.default` and the cmdline change. The kernel is unchanged.

## Validation already performed

1. **Offline self-test** (`client.py check`) - PASS, all groups.
2. **Live read-only preflight** on a real 488, slot `_b`, locked/green:
   OVR0 flags `0x1c`; keymaster leak/health OK (`cm_base=0x2f801000`, `srv=0x687a9000`).
3. **Live stage-0 + read-only OVR0 ROP**: pivot on probe #1, code checks passed,
   ROP BTMK readback equalled independent EL1 RPMB dump, flags stayed `0x1c`.
4. **Live syspatch baseline**: full system SHA-256 and all four blocks matched
   stock 488; active vbmeta/vbmeta_system AVB flags are 0.
5. **Fastboot/fastbootd round-trips**: both modes reached; fastbootd sees raw
   `boot_b` (0x6000000) and `vbmeta_b` (0x10000). Bootloader mode was flaky on
   early attempts; `reboot_to_flash_mode()` now falls back to fastbootd and
   embeds AVB flags=3 in vbmeta images for that path.
6. **No-op OVR0 write ROP**: write ROP returned sr=0/st=0/w0_wr=0/w0_rb=0,
   readback equalled the original 0x2000-byte BTMK slice, EL1 slice was
   unchanged and flags stayed `0x1c`; reboot returned Android/root.
7. **No-op `/system` block write**: four original 4 KiB blocks written back
   with blockdev/dd; full system SHA-256 stayed stock; read-only restored;
   `flash.locked=1`, `green`, flags `0x1c` afterwards.

No write was performed during the read-only stages (1-5). Stages 6-7 wrote
identical data; no flag, content, boot or vbmeta byte changed. Full logs:
`evidence/` and `STATUS.md`.

**Not yet tested (irreversible):** OVR0 `0x1c -> 0x1d -> 0x1f`, actual system
patch, actual boot/vbmeta flash and post-unlock first boot/FBE verification.

## Changed files

| File | Change |
| --- | --- |
| `client.py` | unified test/unlock front end |
| `src/unlock_core.py` | 488 build gate; cleanroot `/data/local/tmp/su` and stdin workaround; keep su; chmod `/data/local/tmp` 0777; kill helpers by pid; bootloader->fastbootd fallback; pre-flagged vbmeta for fastbootd; no Tiramisu payload/fallback |
| `src/main.py` | 488 messages/build gate |
| `src/rop_unlock.py` | `bootchain_488`; add missing `S_after` to nested `q_leak` (upstream live stage-0 failed because of this; offline selftest supplied it manually) |
| `src/selftest.py` | 488 image size/blocks/bootchain |
| `src/tw/km_uc.py`, `libqsee_rt.py` | 488 bootchain paths |
| `src/tw/bootchain_488/*` | 488 keymaster_b and tz_b |
| `src/assets/images/*` | 488 boot zlib for A/B, stock vbmeta/vbmeta_system padded to 64 KiB, manifest |
| `src/assets/syspatch.json` | 488 four-block `/system` delta |
| `build_488_assets.py` | reproducible asset generator |
| `preflight_488.py`, `preflight_syspatch_488.py` | read-only live checks |
| `test_rop_read_488.py`, `test_ovr_noop_write_488.py`, `test_system_noop_write_488.py`, `test_fastboot_fallback_488.py` | staged live tests |

## Recovery and stock restore

A stock 488 OTA and verified partition backups were made before any unlock on
the tested unit. After unlocking, stock boot/vbmeta/system can in principle be
re-flashed via fastboot/fastbootd. This restores stock Android, but the
bootloader remains unlocked/orange; the upstream tool does not provide a
verified relock path. `docs/RECOVERY.md` records these limits.

## Requirements / limits

- Quest 3 `eureka`, build `52433670048800520` only. Tested on slot `_b`.
- Existing root (cleanroot 0.8.x, `/data/local/tmp/su`) is required. The 5314
  Tiramisu/SukiSU payload is not bundled or used.
- Windows host with Python 3.14 x64, `unicorn==2.1.4`, `lief==1.0.0`.
  `requirements-build.txt` adds PyInstaller for optional packaging.
- `build.py` is the inherited upstream PyInstaller wrapper for `src/main.py`
  (the unlock CLI). `client.py` and the staged test scripts are run from source.
- Keep an offline 488 OTA; there is no verified EDL/firehose recovery. A bad
  write can leave a hard brick.

## Upstream / credits / license

Original [Quest3Unlocker v1.0.0](https://github.com/GoshaByte/Quest3Unlocker)
work (keymaster ROP, 5314 boot/system patch, helpers) is © GoshaByte and has no
separate license file upstream. This repository is a fork/port; see
`UPSTREAM-NOTICE.md` and `LICENSE` for what the MIT license covers (only this
port's original additions, tests and docs; not upstream code/assets or
third-party components). See `THIRD_PARTY_NOTICES.md`.
