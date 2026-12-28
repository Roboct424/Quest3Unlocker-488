#!/usr/bin/env python3
"""Semi-risky but non-changing test: write the four original system blocks back.

Each block is first read from the live system_b dm device, then that identical
4 KiB block is written back to the same offset.  This exercises blockdev setrw,
dd seek/write, sync and readback exactly where the real syspatch will operate.
Afterwards the full stock SHA-256 must still match and the device is put back
to read-only.  No content changes.
"""
import json
import os
import re
import sys
import time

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
    s = sp['slots'][slot]
    bs = sp['block_size']
    blocks = [b['block'] for b in s['blocks']]
    device = dev.find_system_device(slot, sp['image_size'])
    log('[*] slot=%s system device=%s root=%r' % (slot, device, dev.root_mode))
    if not device:
        raise SystemExit('no system device')
    # Sanity: battery not critically low before any write.
    c, o = dev.root_capture('dumpsys battery | grep -E "level:|status:"', timeout=15)
    log('[*] battery: %s' % (o.strip().replace('\n', ' | ')))

    def full_hash():
        c, o = dev.root_capture('sha256sum %s' % device, timeout=300)
        m = re.search(r'\b([0-9a-f]{64})\b', o.lower())
        if c != 0 or not m:
            raise RuntimeError('failed full hash read')
        return m.group(1)

    def block_hashes():
        res = []
        for b in blocks:
            c, o = dev.root_capture('dd if=%s bs=%d skip=%d count=1 2>/dev/null | sha256sum' % (device, bs, b), timeout=30)
            m = re.search(r'\b([0-9a-f]{64})\b', o.lower())
            res.append(m.group(1) if m else None)
        return res

    pre = full_hash()
    hs = block_hashes()
    log('[*] pre full sha=%s; blocks match before: %s' %
        (pre, hs == [b['before_sha256'] for b in s['blocks']]))
    if pre != s['stock_sha256'] or hs != [b['before_sha256'] for b in s['blocks']]:
        raise SystemExit('system is not in exact stock baseline; refusing no-op write test')

    # Read each original block to a device temp file, verify its hash.
    for i, b in enumerate(blocks):
        c, o = dev.root_capture('dd if=%s bs=%d skip=%d count=1 of=/data/local/tmp/q3_sysnoop_%d.bin 2>&1 && sha256sum /data/local/tmp/q3_sysnoop_%d.bin'
                                % (device, bs, b, i, i), timeout=30)
        m = re.search(r'\b([0-9a-f]{64})\b', o.lower())
        if c != 0 or not m or m.group(1) != s['blocks'][i]['before_sha256']:
            raise SystemExit('failed to snapshot block %d (rc=%s out=%r)' % (b, c, o[-200:]))
    log('[+] snapshotted the four original blocks on-device')

    cmds = ['blockdev --setrw %s' % device,
            'ro=$(blockdev --getro %s); [ "$ro" = "0" ] || exit 3' % device]
    for i, b in enumerate(blocks):
        cmds.append('dd if=/data/local/tmp/q3_sysnoop_%d.bin of=%s bs=%d seek=%d count=1 conv=notrunc 2>&1' % (i, device, bs, b))
    cmds.append('sync')
    c, o = dev.root_capture('set -e\n' + '\n'.join(cmds), timeout=120)
    log('[*] identical-block write rc=%s: %s' % (c, o.strip()[-300:].replace('\n', ' | ')))
    if c != 0:
        dev.root_capture('blockdev --setro %s; true' % device, timeout=15)
        raise SystemExit('no-op system write command failed')
    time.sleep(1)
    post = full_hash()
    hs2 = block_hashes()
    log('[*] post full sha=%s (same=%s); blocks match before: %s' %
        (post, post == pre, hs2 == [b['before_sha256'] for b in s['blocks']]))
    # Put the device back read-only and verify the original content is intact.
    c, o = dev.root_capture('blockdev --setro %s; echo setro_rc=$?; blockdev --getro %s' % (device, device), timeout=15)
    log('[*] restored read-only: %s' % o.strip().replace('\n', ' | '))
    dev.root_capture('rm -f /data/local/tmp/q3_sysnoop_0.bin /data/local/tmp/q3_sysnoop_1.bin /data/local/tmp/q3_sysnoop_2.bin /data/local/tmp/q3_sysnoop_3.bin', timeout=15)
    if post != pre or hs2 != hs:
        raise SystemExit('SYSTEM CONTENT CHANGED - investigate before any further write')
    log('[+] SYSTEM NO-OP WRITE TEST PASSED: dd write path works; content hash unchanged; ro restored')


if __name__ == '__main__':
    main()
