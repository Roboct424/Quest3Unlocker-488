#!/usr/bin/env python3
"""Unified test / unlock client for the Quest 3 488 port.

Run ``python client.py --help`` for the staged command list.
The final ``unlock`` command is irreversible.  client.py requires an explicit
interactive phrase and then delegates to src/main.py, which asks YES itself.
"""
import argparse
import importlib.util
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
UNLOCK_PHRASE = "I UNDERSTAND UNLOCK IS IRREVERSIBLE"

STAGES = {
    "check": (
        ["src/main.py", "--check", "--no-pause"],
        "offline self-test; no device access",
        "safe",
    ),
    "status": (
        ["preflight_488.py"],
        "read-only device/build/root + EL1 RPMB dump + keymaster leak",
        "safe (read-only)",
    ),
    "syspatch": (
        ["preflight_syspatch_488.py"],
        "read-only whole-system SHA-256 and four syspatch block baseline",
        "safe (read-only)",
    ),
    "rop-read": (
        ["test_rop_read_488.py"],
        "stage-0 pivot + read-only OVR0 ROP",
        "read-only ROP; REBOOT headset afterwards",
    ),
    "noop-rpmb": (
        ["test_ovr_noop_write_488.py"],
        "real RPMB write of identical OVR0 bytes; flags stay 0x1c; auto-reboot",
        "semi-risky; no unlock flag change",
    ),
    "noop-system": (
        ["test_system_noop_write_488.py"],
        "writes original 4 KiB system blocks back; full hash unchanged; ro restored",
        "semi-risky; no content change",
    ),
    "fastboot": (
        ["test_fastboot_fallback_488.py"],
        "bootloader/fastbootd round-trip; read-only getvars; no flashing",
        "temporary reboot",
    ),
    "unlock": (
        ["src/main.py"],
        "FINAL: OVR0 0x1c->0x1d->0x1f, syspatch, flash boot/vbmeta, reboot",
        "IRREVERSIBLE - typed phrase + main YES required; can hard-brick",
    ),
}


def print_stages():
    print("Quest3Unlocker-488 client - staged commands (run from repo root)")
    print("=" * 78)
    for i, (name, (_, desc, risk)) in enumerate(STAGES.items(), 1):
        print("%d. %-12s %s" % (i, name, desc))
        print("%-19s risk: %s" % ("", risk))
    print()
    print("Examples:")
    print("  py -3.14 client.py check")
    print("  py -3.14 client.py status")
    print()
    print("`unlock` is intentionally not shown as an example. It is irreversible; read")
    print("README.md, STATUS.md and docs/RECOVERY.md before considering it.")


def missing_deps():
    return [name for name in ("unicorn", "lief") if importlib.util.find_spec(name) is None]


def confirm_unlock_interactive():
    """Client-level gate before delegating to src/main.py."""
    print()
    print("!" * 78)
    print("WARNING: unlock is IRREVERSIBLE. It writes RPMB flags, patches /system,")
    print("flashes boot/vbmeta and reboots. A failure can hard-brick the headset.")
    print("This has NOT been executed end-to-end on 488.")
    print("!" * 78)
    if not sys.stdin or not sys.stdin.isatty():
        print("[client] REFUSED: unlock requires an interactive terminal (no piped input, no --yes bypass).")
        return False
    try:
        typed = input('Type exactly "%s" to continue: ' % UNLOCK_PHRASE)
    except (EOFError, KeyboardInterrupt):
        print("\n[client] Unlock cancelled.")
        return False
    if typed.strip() != UNLOCK_PHRASE:
        print("[client] Phrase did not match. Nothing was run.")
        return False
    return True


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="client.py",
        description="Quest3Unlocker 488 staged test / unlock client",
        epilog="Commands: " + ", ".join(STAGES),
    )
    ap.add_argument("command", nargs="?", help="stage to run: " + ", ".join(STAGES))
    ap.add_argument("extra", nargs=argparse.REMAINDER,
                    help="additional args passed through to the stage script")
    args = ap.parse_args(argv)

    if not args.command or args.command in ("help", "-h", "--help"):
        print_stages()
        return 0
    if args.command not in STAGES:
        ap.error("unknown command %r (use: %s)" % (args.command, ", ".join(STAGES)))

    extra_has_help = any(x in ("-h", "--help") for x in args.extra)
    if args.command == "unlock" and not extra_has_help:
        if "--yes" in args.extra:
            print("[client] REFUSED: --yes is deliberately not accepted through client.py.")
            print("[client] The interactive phrase gate cannot be bypassed here.")
            return 2
        if not confirm_unlock_interactive():
            return 2

    if args.command != "unlock":
        miss = missing_deps()
        if miss:
            print("Missing Python modules: %s" % ", ".join(miss))
            print("Install with: py -3.14 -m pip install -r requirements.txt")
            return 3

    script_spec, desc, risk = STAGES[args.command]
    if isinstance(script_spec, list):
        script_rel, base_args = script_spec[0], script_spec[1:]
    else:
        script_rel, base_args = script_spec, []
    script = ROOT / script_rel
    print("[client] %s: %s" % (args.command, desc))
    print("[client] risk: %s" % risk)
    if args.command == "unlock":
        print("[client] WARNING: this path is irreversible. src/main.py will now ask its own YES.")
    elif args.command == "rop-read":
        print("[client] NOTE: the keymaster state stays pivoted; reboot the headset after this stage.")

    env = os.environ.copy()
    # Keeps run_process() temp files in the repo work dir on Windows test boxes
    # where the default TEMP directory has restrictive ACLs.
    proc_dir = ROOT / "work" / "proc"
    proc_dir.mkdir(parents=True, exist_ok=True)
    env.setdefault("Q3_PROC_TMP", str(proc_dir))
    env.setdefault("Q3_APP_DATA", str(ROOT / "work" / "appdata"))
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")

    cmd = [sys.executable, str(script)] + list(base_args) + list(args.extra)
    print("[client] running: %s" % " ".join(cmd))
    rc = subprocess.call(cmd, cwd=str(ROOT), env=env)
    print("[client] %s exited with code %d" % (args.command, rc))
    if args.command == "rop-read":
        print("[client] Remember to reboot the headset before starting another keymaster session.")
    return rc


if __name__ == "__main__":
    sys.exit(main())
