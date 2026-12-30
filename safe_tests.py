#!/usr/bin/env python3
"""SAFE-ONLY checks for the UNTESTED Quest3Unlocker-488 v1.0.2 rebase.

This script is intentionally separate from the unlock.  It performs only:

  1. offline self-test of the bundled assets/ROP builders (no device);
  2. read-only device preflight: build/root, EL1 RPMB dump, keymaster leak;
  3. read-only OTA/slot preflight, full /system hash + block baseline,
     and local vbmeta manifest verification.

It NEVER calls do_stage0, perform_ovr_write, apply_syspatch, flash_boot_fix,
erase, wipe, or reboot.  It only reads ROM/RPMB and starts the temporary
keymaster leak bridge.  Like the unlock, safe_tests.py has NOT been run
against this updated v1.0.2-based 488 revision yet.

Requires the same prerequisites as the unlock: Quest 3 build
52433670048800520 with an existing cleanroot/su root.
"""
import os
import sys
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / "src"
if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

# Keep logs/work files in the repo for this test tree, and avoid sandboxed
# Windows TEMP ACLs that break run_process() temp files.
os.environ.setdefault("Q3_APP_DATA", str(ROOT / "work" / "appdata"))
os.environ.setdefault("Q3_PROC_TMP", str(ROOT / "work" / "proc"))
os.environ.setdefault("PYTHONDONTWRITEBYTECODE", "1")


def stage_offline():
    print("\n=== stage 1/3: offline self-test (no device) ===")
    import selftest
    selftest.run_check(print)


def stage_device():
    print("\n=== stage 2/3: read-only device / RPMB / keymaster leak ===")
    import unlock_core
    import rop_unlock

    dev = unlock_core.QuestDevice(print)
    serial = dev.wait_for_device(timeout=30)
    print("[*] adb device: %s" % serial)
    props = {k: dev.getprop(k) for k in (
        "ro.product.model", "ro.product.device", "ro.build.version.incremental",
        "ro.build.display.id", "ro.boot.slot_suffix", "ro.boot.flash.locked",
        "ro.boot.vbmeta.device_state", "ro.boot.verifiedbootstate",
        "sys.boot_completed")}
    for k, v in props.items():
        print("    %s=%r" % (k, v))
    if props["ro.product.model"] != unlock_core.MODEL_NAME:
        raise SystemExit("not a Meta Quest 3")
    if props["ro.build.version.incremental"] not in unlock_core.ACCEPTED_BUILDS:
        raise SystemExit("unsupported build: %r (expected %r)" % (
            props["ro.build.version.incremental"], unlock_core.ACCEPTED_BUILDS))
    if props["ro.product.device"] != unlock_core.DEVICE_CODENAME:
        raise SystemExit("unexpected device codename: %r" % props["ro.product.device"])
    if props["sys.boot_completed"] != "1":
        raise SystemExit("Android is not fully booted")

    dev.ensure_root(build=props["ro.build.version.incremental"])
    print("[*] root mode=%r su=%r" % (dev.root_mode, dev.su_path))

    rpmb = dev.el1_rpmb_dump()
    flags = dev.parse_ovr0(rpmb)
    print("[+] RPMB dump size=%d; OVR0 flags=%#x" % (len(rpmb), flags))
    print("    sector0 magic=%r len=%#x" % (
        rpmb[0x1800:0x1804], int.from_bytes(rpmb[0x1804:0x1808], "little")))

    rop_unlock.init_tw(os.path.join(dev.res, "tw"))
    tcp = None
    try:
        tcp = dev.start_cc_passthrough(unlock_core.PORT)
        health = rop_unlock.health(tcp)
        print("[+] keymaster health=%r" % health)
        if not health:
            raise SystemExit("keymaster health check failed")
        info = rop_unlock.get_leak(tcp)
        print("[+] keymaster leak: cm_base=%#x srv=%#x S_after=%#x" % (
            info["cm_base"], info["srv"], info["S_after"]))
    finally:
        if tcp is not None:
            try:
                tcp.close()
            except Exception:
                pass
        try:
            dev.stop_cc_passthrough()
        except Exception:
            pass

    print("\n=== stage 3/3: read-only OTA/slot + /system baseline ===")
    slot = props["ro.boot.slot_suffix"].lstrip("_")
    dev.check_ota_and_slots(slot)
    plan = dev.preflight_syspatch(slot, props["ro.build.version.incremental"])
    print("[*] syspatch preflight status=%r" % plan.get("status"))
    dev.verify_vbmeta_images(props["ro.build.version.incremental"])
    print("[+] safe checks finished; no RPMB flags, system blocks, boot, vbmeta,")
    print("    user data or reboot state were changed by this script.")


def main():
    print("Quest3Unlocker-488 SAFE-ONLY checks (v1.0.2 rebase, UNTESTED build)")
    print("=" * 72)
    print("This script does not unlock, patch, flash, wipe or reboot.")
    try:
        stage_offline()
        stage_device()
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        print("\nSAFE CHECKS FAILED - do not run the unlock because of this result alone.")
        return 1
    print("\nSAFE CHECKS FINISHED.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
