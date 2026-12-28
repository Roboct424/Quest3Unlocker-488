#!/usr/bin/env python3
"""Read-only verification of the 488 syspatch against the live system device.

No blockdev --setrw, dd write, boot flash or vbmeta flash is performed.
"""
import hashlib
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
SRC = os.path.join(HERE, 'src')
if SRC not in sys.path:
    sys.path.insert(0, SRC)

import unlock_core


def main():
    log = print
    sp = json.load(open(os.path.join(SRC, 'assets', 'syspatch.json')))
    dev = unlock_core.QuestDevice(log)
    dev.wait_for_device(timeout=30)
    dev.ensure_root()
    slot = dev.getprop('ro.boot.slot_suffix').lstrip('_')
    log('[*] slot=%s root=%r' % (slot, dev.root_mode))
    s = sp['slots'][slot]
    device = dev.find_system_device(slot, sp['image_size'])
    log('[*] system device=%s' % device)
    if not device:
        raise SystemExit('no linear system device found')
    code, out = dev.root_capture('sha256sum %s' % device, timeout=300)
    m = re.search(r'\b([0-9a-f]{64})\b', out.lower())
    full = m.group(1) if m else None
    log('[*] live system sha256=%s' % full)
    log('[*] syspatch stock=%s final=%s' % (s['stock_sha256'], s['final_sha256']))
    log('    full sha matches stock: %s; matches final: %s' %
        (full == s['stock_sha256'], full == s['final_sha256']))
    ok = full == s['stock_sha256']
    for b in s['blocks']:
        code, o = dev.root_capture(
            'dd if=%s bs=%d skip=%d count=1 2>/dev/null | sha256sum'
            % (device, sp['block_size'], b['block']), timeout=30)
        mm = re.search(r'\b([0-9a-f]{64})\b', o.lower())
        h = mm.group(1) if mm else None
        state = ('before' if h == b['before_sha256'] else
                 'after' if h == b['after_sha256'] else 'UNEXPECTED')
        log('    block %d in-block diff offsets? hash=%s state=%s' %
            (b['block'], (h or '')[:16], state))
        ok = ok and state == 'before'
    if not ok:
        raise SystemExit('live system does not match the stock 488 syspatch baseline')
    # Show current AVB flags read-only (does not change them).
    for part in ('vbmeta_%s' % slot, 'vbmeta_system_%s' % slot):
        code, o = dev.root_capture(
            'dd if=/dev/block/by-name/%s bs=1 skip=120 count=4 2>/dev/null | od -An -tu1' % part,
            timeout=20)
        vals = [int(x) for x in o.split()] if code == 0 else []
        flags = ((vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8) | vals[3]) if len(vals) == 4 else None
        log('[*] %s AVB flags=%r' % (part, flags))
    log('[+] READ-ONLY SYSPATCH PREFLIGHT PASSED; nothing was written')


if __name__ == '__main__':
    main()
