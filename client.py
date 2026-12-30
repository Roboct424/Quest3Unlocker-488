#!/usr/bin/env python3
"""Guard-gated FINAL UNLOCK launcher for the UNTESTED Quest3Unlocker-488 rebase.

This is not a test script and not a one-click tool. For safe, read-only
checks use the separate ``safe_tests.py``.

Usage:
    python client.py unlock

Before waking src/main.py this script requires an interactive terminal and
the exact phrase below.  It refuses piped input and rejects --yes.  The
upstream engine (src/main.py) then asks its own YES.  This revised v1.0.2
port has NOT been tested on a headset; first-time unlock in upstream v1.0.2
wipes metadata, userdata and vision.
"""
import argparse
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parent
UNLOCK_PHRASE = "I UNDERSTAND UNLOCK IS IRREVERSIBLE"


def show_help():
    print("Quest3Unlocker-488 - UNTESTED v1.0.2 rebase")
    print("No device tests have been completed on this revision.")
    print()
    print("For safe offline/read-only checks (recommended first):")
    print("    python safe_tests.py")
    print()
    print("Irreversible unlock only (not one-click):")
    print("    python client.py unlock")
    print("       -> interactive phrase required; src/main.py then asks YES")
    print()
    print("First-time unlock WIPES metadata/userdata/vision (all apps and user data).")
    print("Read README.md, docs/RECOVERY.md and run safe_tests.py first.")


def confirm_unlock_interactive():
    print()
    print("!" * 78)
    print("UNTESTED REVISION: no device tests have been completed on this v1.0.2-based port.")
    print("WARNING: unlock is IRREVERSIBLE. It writes RPMB flags, patches /system,")
    print("flashes boot/vbmeta, reboots, and on a first-time unlock WIPES metadata,")
    print("userdata and vision (all apps and user data). Failures can hard-brick.")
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
        description="Guard-gated final unlock launcher; safe checks are in safe_tests.py",
    )
    ap.add_argument("command", nargs="?", choices=("unlock", "help"),
                    help="unlock (irreversible) or help")
    args, extra = ap.parse_known_args(argv)

    if not args.command or args.command == "help":
        show_help()
        return 0
    if extra:
        print("[client] REFUSED: extra arguments are not accepted by the guard-gated launcher.")
        print("[client] In particular --yes cannot bypass the interactive phrase gate.")
        return 2
    if not confirm_unlock_interactive():
        return 2

    env = os.environ.copy()
    env.setdefault("Q3_PROC_TMP", str(ROOT / "work" / "proc"))
    env.setdefault("Q3_APP_DATA", str(ROOT / "work" / "appdata"))
    env.setdefault("PYTHONDONTWRITEBYTECODE", "1")
    Path(env["Q3_PROC_TMP"]).mkdir(parents=True, exist_ok=True)
    Path(env["Q3_APP_DATA"]).mkdir(parents=True, exist_ok=True)

    print("[client] Confirmed. Delegating to src/main.py, which asks its own YES.")
    return subprocess.call([sys.executable, str(ROOT / "src" / "main.py")],
                           cwd=str(ROOT), env=env)


if __name__ == "__main__":
    sys.exit(main())
