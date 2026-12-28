#!/usr/bin/env python3
"""Read-only / low-impact preflight for the Quest3Unlocker 488 port.

Does not write RPMB flags, system blocks, boot or vbmeta.  It only:
  * validates the connected device/build/slot,
  * finds an existing cleanroot su,
  * dumps RPMB via the EL1/sg helper and prints OVR0 flags,
  * starts the keymaster bridge and reads the op1 leak / health.
"""
import argparse
import os
import sys
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import rop_unlock
import unlock_core


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--skip-rpmb', action='store_true')
    ap.add_argument('--skip-leak', action='store_true')
    ap.add_argument('--wait', type=int, default=30)
    a = ap.parse_args()
    log = print

    dev = unlock_core.QuestDevice(log)
    serial = dev.wait_for_device(timeout=a.wait)
    log('[*] adb device: %s' % serial)
    props = {k: dev.getprop(k) for k in (
        'ro.product.model', 'ro.product.device', 'ro.build.version.incremental',
        'ro.build.display.id', 'ro.boot.slot_suffix', 'ro.boot.flash.locked',
        'ro.boot.vbmeta.device_state', 'ro.boot.verifiedbootstate',
        'sys.boot_completed')}
    for k, v in props.items():
        log('    %s=%r' % (k, v))
    if props['ro.product.model'] != 'Quest 3':
        raise SystemExit('not a Quest 3 model')
    if props['ro.build.version.incremental'] not in unlock_core.ACCEPTED_BUILDS:
        raise SystemExit('build is not in ACCEPTED_BUILDS=%r' % (unlock_core.ACCEPTED_BUILDS,))
    if props['sys.boot_completed'] != '1':
        raise SystemExit('boot not completed')

    log('[*] detecting root...')
    dev.ensure_root()
    log('[+] root mode=%r su_path=%r' % (dev.root_mode, dev.su_path))

    if not a.skip_rpmb:
        log('[*] reading RPMB OVR0 through the EL1/sg helper (READ ONLY)...')
        try:
            rpmb = dev.el1_rpmb_dump()
            log('[+] RPMB dump size=%d' % len(rpmb))
            log('[+] OVR0 flags=%#x (parse_ovr0=%#x)' %
                (int.from_bytes(rpmb[0x1808:0x180c], 'little'), dev.parse_ovr0(rpmb)))
            log('    sector0 magic=%r len=%#x' %
                (rpmb[0x1800:0x1804], int.from_bytes(rpmb[0x1804:0x1808], 'little')))
        except Exception:
            log('[!] RPMB read failed:')
            traceback.print_exc()

    if not a.skip_leak:
        log('[*] starting cc_passthrough keymaster bridge (no ROP, no writes)...')
        rop_unlock.init_tw(os.path.join(dev.res, 'tw'))
        tcp = None
        try:
            tcp = dev.start_cc_passthrough(unlock_core.PORT)
            log('[+] health=%r' % rop_unlock.health(tcp))
            lb = tcp.op1_leak()
            info = rop_unlock.get_leak(tcp)
            log('[+] get_leak OK: cm_base=%#x srv=%#x S_after=%#x' %
                (info['cm_base'], info['srv'], info['S_after']))
            log('    leak raw=%s' % lb.hex()[:256])
        except Exception:
            log('[!] keymaster leak/preflight failed:')
            traceback.print_exc()
        finally:
            if tcp is not None:
                tcp.close()
            try:
                dev.stop_cc_passthrough()
            except Exception:
                pass
    log('[*] preflight done (no RPMB/system/boot/vbmeta writes were performed)')


if __name__ == '__main__':
    main()
