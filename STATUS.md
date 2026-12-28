# 488 port — test log summary (2026-12-28)

Device: Quest 3 (`eureka`), build `52433670048800520`, slot `_b`,
locked / green / `ro.boot.vbmeta.device_state=locked`,
OVR0 flags `0x1c`.

## Offline

`python src/main.py --check` → `SELF-TEST PASSED` (6 groups).

Asset checks:

- live `system_b` SHA-256 == OTA 488 `system` SHA-256 ==
  `3d75522aa41ad67033ea8c72338eb50a9eeb93cd69f96f6604977be27b8b8d6b`;
- syspatch generator wrote final SHA-256
  `44f47cf705cbd6e2ecb458028a1d9efe7a51f2956113d0504f8e1a4962d42f98`;
- patched boot SHA-256
  `62f777f4bb9aa865f215ed08fd262fb49bc9bd9937d39739a1f1dd9df669970d`;
- patched boot ramdisk decompresses, with only the four `prop.default` bytes
  changed; cmdline is `enforcing=0`;
- keymaster_a/b and tz_b LOAD segments are byte-identical to the 5314 tool
  assets; `keymaster` and `tz` diffs are only in non-loaded certificate tails.

## Live, read-only

1. `preflight_488.py`
   - root mode: cleanroot `/data/local/tmp/su`
   - RPMB dump 2,097,152 bytes; OVR0 magic/len OK; flags `0x1c`
   - keymaster bridge: `cm_base=0x2f801000`, `srv=0x687a9000`, health true
2. `test_rop_read_488.py`
   - stage-0 pivot hit on probe #1: `km_base=0x2f25c000`, `P0=0x687a9170`,
     `P1=0x687ab970`
   - read-only OVR ROP response: sr=0 st=0; `code_acbc=True`, `code_ad54=True`,
     state d0/d1/fn checks true
   - `ROP BTMK == EL1 RPMB: True`; both flags `0x1c`; keymaster health true
3. `preflight_syspatch_488.py`
   - system device: `/dev/block/dm-3`
   - full SHA-256 matches syspatch stock
   - block states: 76631=before, 76772=before, 76954=before, 85006=before
   - `vbmeta_b` and `vbmeta_system_b` AVB flags = 0

No write ROP, blockdev --setrw, dd write, fastboot flash, or reboot was issued
by these checks.

After the stage-0/read-ROP test the keymaster command-manager state is left
pivoted; starting a new cc_passthrough session in the same boot gave
`begin fail ... status=0xffffffe1`. This is expected transient in-RAM state,
not a flash write: the headset was rebooted, root came back automatically
(cleanroot), and a fresh read-only preflight showed the build still
`52433670048800520`, slot `_b`, `ro.boot.flash.locked=1`,
`verifiedbootstate=green`, and OVR0 flags **still 0x1c**.

The final commit must therefore run **stage-0 + both write chains in one
session immediately after a fresh reboot**, exactly as upstream `main.py` does.
Do not run another read-only ROP test just before the final stage without
rebooting in between.

## Fastboot / fastbootd checks (no flashing)

The first `adb reboot bootloader` and `rb_bl bootloader` attempts did not
enumerate a USB fastboot interface before the unit returned to Android.
`adb reboot fastboot` did enumerate **fastbootd** after ~13 s:

```text
fastboot devices -> <SERIAL>  fastboot
is-userspace: yes
unlocked: no
current-slot: b
partition-type:boot_b: raw
partition-size:boot_b: 0x6000000
partition-size:vbmeta_b: 0x10000
```

Both the SDK `fastboot.exe` and the upstream bundled `fastboot.exe` were
tested in fastbootd.  Later, a repeated `rb_bl bootloader` attempt did
enumerate real bootloader fastboot:

```text
is-userspace: no
unlocked: no
current-slot: b
```

and `fastboot reboot` returned to Android with cleanroot.  Because bootloader
enumeration was flaky, the port now tries bootloader fastboot first and falls
back to fastbootd (`reboot_to_flash_mode()`).  `test_fastboot_fallback_488.py`
passed the round trip; on that run bootloader mode became available within
25 s, so it used bootloader mode (fastbootd was verified separately).

No flashing was performed in these checks.  The real `flash vbmeta_*` /
`flash boot_b` commands still need to execute after the unlock write.

## No-op OVR0 write ROP (real write primitive, no flag change)

Executed `test_ovr_noop_write_488.py` after a fresh boot:

```text
EL1 RPMB OVR0 flags before=0x1c
stage-0 pivot confirmed on probe #1: km_base=0x29b36000
  P0=0x36b1d170 P1=0x36b1f970 cm_base=0x2ba01000 srv=0x36b1d000
pre-write read cross-check OK
write ROP: sr=0x0 st=0x0 w0_wr=0x0 w0_rb=0x0 health=True flags_post=0x1c
ROP readback == original BTMK slice: True; EL1 slice unchanged: True
after reboot: build 488, flash.locked=1, green, flags 0x1c, cleanroot back
```

This was a real RPMB authenticated write of the **identical** OVR0 sector
(0x200 bytes), specifically to validate the write chain without changing
unlock state. It proves the keymaster write primitive and readback work on
this 488. The RPMB write counter may have advanced; flag byte 8 is still
`0x1c`, and the device is still locked/green. The unlock-changing writes
`0x1c -> 0x1d -> 0x1f` were NOT performed.

## No-op system block write (same bytes, read-only restored)

Executed `test_system_noop_write_488.py`; battery level 100%.

```text
device=/dev/block/dm-3 slot=b
pre full sha256=3d75522aa41ad67033ea8c72338eb50a9eeb93cd69f96f6604977be27b8b8d6b
blocks match before=True
snapshotted the four original blocks on-device
blockdev --setrw; 4x dd bs=4096 count=1 conv=notrunc; sync -> rc=0
post full sha256=3d75522a... (same=True); blocks match before=True
blockdev --setro -> getro=1
GETPROP after: flash.locked=1, verifiedbootstate=green, OVR0 flags=0x1c
```

This was a semi-risky test of the exact block write path the real syspatch
uses, but every byte written was identical to the bytes already there.  The
full system hash and all four patch blocks were unchanged.  No system,
boot, vbmeta or RPMB flags were modified.

The test also exposed that `/data/local/tmp` can return to mode 0771 after a
boot, so cleanroot's rootd cannot create `q3_out/q3_rc` files there.  The port's
`ensure_root()` now runs `chmod 777 /data/local/tmp` before staging results.

## Not yet tested (irreversible)

- OVR0 writes `0x1c -> 0x1d -> 0x1f`;
- patching live `/system` blocks;
- flashing patched boot + vbmeta and rebooting;
- final unlocked-state verification (`ro.boot.flash.locked=0`,
  `verifiedbootstate=orange`, permissive, decrypted storage).

These require an explicit final go-ahead because a failure can hard-brick this
retail Quest 3; no verified EDL/firehose recovery is established.

## Upstream bug found during live test

`get_leak()` in upstream v1.0.0 omitted `S_after` from the nested `q_leak`
dictionary, while `make_stage0_inb_with_body()` reads `q_leak['S_after']`.
The offline self-test passed because it supplied its own `q_leak` including
`S_after`; the live stage-0 failed for every candidate before sending any ROP.
This port puts `S_after` into `q_leak`.
