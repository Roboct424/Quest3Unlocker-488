# Recovery and stock restore

**This v1.0.2 rebase is untested on a headset.** Nothing in this document is
a tested recovery procedure for this revision.

## Data loss warning (v1.0.2 engine)

Upstream v1.0.2's first-time `locked -> unlocked` path now wipes `metadata`,
`userdata` and `vision` in fastboot so Android can create fresh unlocked
KeyMint keys. All apps and user data on the headset are lost. Already-unlocked
headsets are not wiped by that transition. The previous v1.0.0 FBE-preserving
approach is not part of this rebase.

## Safe checks

`safe_tests.py` is read-only with respect to RPMB, `/system`, boot/vbmeta,
user data and reboot state. It may start the temporary keymaster leak bridge
and write helper files to `/data/local/tmp`. It never runs stage-0, write ROP,
syspatch write, erase/wipe, flash or reboot. It has not been run yet.

## If something goes wrong after the irreversible stage

1. **Android boots, user data problem.** Do not factory-reset from recovery on
   a patched headset. Restore stock 488 images via fastboot/fastbootd instead.
2. **Wrong boot/vbmeta but fastboot works.** Upstream v1.0.2 has
   `--resume-fastboot`, `--wipe` and `--build` for bootloader fastboot. These
   resume options are untested on 488 in this rebase.
3. **Neither Android nor fastboot starts.** There is no verified recovery.
   A stock OTA or partition backup cannot help without a working
   bootloader/EDL/firehose path. This is the hard-brick case.

## Stock restore limits

- A stock 488 OTA and a host-side partition backup of the development unit
  were made before any unlock attempt, but they are **not included in this
  repository**. Back up your own unit and keep a 488 OTA offline.
- Stock 488 Android can in principle be re-flashed via fastboot/fastbootd
  after unlocking. This was not executed/tested for this v1.0.2 rebase.
- Bootloader unlock flags live in RPMB OVR0 (`0x1d`/`0x1f`). Flashing stock
  firmware does not clear them; `verifiedbootstate` remains orange.
- Upstream warns: **never relock the bootloader after using this tool** and
  **do not factory-reset from recovery on a patched headset**. Writing RPMB
  flags back to `0x1c` or relocking is not implemented/tested here and can
  brick the device.
- Never flash `xbl*`, `abl*`, `imagefv*`, `tz*` or `hyp*`. The port never
  touches them.
- A normal factory reset erases `/data`; it is not a way to restore `boot`,
  `vbmeta`, `/system`, or RPMB unlock state.
