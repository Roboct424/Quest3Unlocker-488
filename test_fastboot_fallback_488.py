#!/usr/bin/env python3
"""Boot-mode-only test for the 488 port (no flashing, no RPMB/system writes).

Exercises reboot_to_flash_mode(): tries rb_bl bootloader, waits, then uses
userspace fastbootd if bootloader fastboot is not enumerated.  Reads getvars,
reboots to Android, and waits for cleanroot.
"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import unlock_core


def main():
    log = print
    dev = unlock_core.QuestDevice(log)
    dev.wait_for_device(timeout=30)
    dev.ensure_root()
    log('[*] starting reboot_to_flash_mode test from Android...')
    dev.reboot_to_flash_mode(timeout=60)
    log('[+] fastboot_mode=%r' % dev.fastboot_mode)
    for v in ('is-userspace', 'unlocked', 'current-slot'):
        rc, out, err = dev.fb(['getvar', v], timeout=20)
        log('    getvar %s: %s' % (v, (out + err).replace('\r', '').strip().replace('\n', ' | ')))
    if dev.fastboot_mode == 'fastbootd':
        for v in ('partition-size:boot_b', 'partition-type:boot_b', 'partition-size:vbmeta_b'):
            rc, out, err = dev.fb(['getvar', v], timeout=20)
            log('    getvar %s: %s' % (v, (out + err).replace('\r', '').strip().replace('\n', ' | ')))
    log('[*] rebooting back to Android...')
    dev.fb(['reboot'], timeout=30)
    t0 = time.time()
    while time.time() - t0 < 240:
        time.sleep(3)
        rc, out, err = dev._run_adb(['shell', 'getprop', 'sys.boot_completed'], timeout=8)
        if out.strip() == '1':
            break
    else:
        raise SystemExit('Android did not boot after fastboot reboot')
    dev.root_mode = None
    t0 = time.time()
    while time.time() - t0 < 120:
        if dev.detect_root():
            break
        time.sleep(3)
    else:
        raise SystemExit('Android is up but cleanroot did not become available within 120s')
    log('[+] returned to Android and root: mode=%r' % dev.root_mode)
    log('[+] FASTBOOT FALLBACK ROUND-TRIP PASSED (no flash/write performed)')


if __name__ == '__main__':
    main()
