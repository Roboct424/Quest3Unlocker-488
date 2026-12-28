# Recovery and stock restore

## During the test ladder

- The read-only stages (`check`, `status`, `syspatch`) do not modify the headset.
- `rop-read` leaves the keymaster command-manager state pivoted until reboot.
  Reboot the headset before starting another `cc_passthrough` session.
- `noop-rpmb` writes identical OVR0 bytes; flags stay `0x1c`. The RPMB write
  counter may advance. The script reboots afterwards.
- `noop-system` writes the original 4 KiB system blocks back at the same
  offsets, checks the whole-system SHA-256 is unchanged, and restores
  read-only. It does not change system content.

## If something goes wrong after the irreversible stage

The headset can be in several different failure classes:

1. **Android boots, user data/FBE fails.** Do not run a recovery factory reset
   on the patched headset. Get an offline copy of the stock 488 OTA and restore
   stock boot/vbmeta/system via fastboot/fastbootd.
2. **`boot`/`vbmeta` mismatch, but fastboot/fastbootd works.** Re-flash the
   stock 488 `boot_b`, `vbmeta_b`, `vbmeta_system_b` (and stock system blocks
   or a full stock system image) for the active slot. On this port
   `rb_bl bootloader` and `adb reboot fastboot` were both tested as far as
   entering the mode and reading getvars; `reboot_to_flash_mode()` tries
   bootloader first and falls back to fastbootd.
3. **Neither Android nor fastboot starts.** At this point there is no verified
   recovery. A stock OTA, a partition backup or the keymaster exploit does not
   help without a working bootloader/EDL/firehose path. This is the hard-brick
   case.

A stock 488 OTA and a host-side partition backup of the tested unit were made
before any unlock, but **the backup is not included in this repository**. Back
up your own unit and keep the OTA offline before the final stage.

## Stock restore limits

- Stock 488 Android can be re-flashed from the OTA using fastboot or
  fastbootd after unlocking.
- The bootloader unlock flags live in RPMB OVR0 (`0x1d`/`0x1f`). Flashing
  stock firmware does not clear them; `verifiedbootstate` remains orange.
- Upstream explicitly warns: **never relock the bootloader after using this
  tool** and **do not factory-reset from recovery on a patched headset**.
  Relocking or writing RPMB flags back to `0x1c` is not implemented or tested
  here and can brick the device.
- Never flash `xbl*`, `abl*`, `imagefv*`, `tz*` or `hyp*`. The port never
  touches them.
- A normal factory reset erases `/data`; it is not a way to restore
  `boot`, `vbmeta`, `/system`, or the RPMB unlock state.
