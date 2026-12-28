"""Device operations for Quest3Unlocker.

Covers adb/fastboot plumbing, cleanroot/su detection, RPMB dump parsing,
the on-device 4-block /system patch, boot/vbmeta flashing and final checks.
"""
import base64
import hashlib
import json
import os
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import time
import zlib

import rop_unlock

PORT = 39527
ACCEPTED_BUILDS = ('52433670048800520',)
MODEL_NAME = 'Quest 3'


class UnlockError(RuntimeError):
    pass


def resource_root():
    if getattr(sys, 'frozen', False) and hasattr(sys, '_MEIPASS'):
        return sys._MEIPASS
    return os.path.dirname(os.path.abspath(__file__))


def app_data_dir():
    override = os.environ.get('Q3_APP_DATA')
    if override:
        os.makedirs(override, exist_ok=True)
        return override
    base = os.environ.get('LOCALAPPDATA') or os.path.expanduser('~')
    d = os.path.join(base, 'Quest3Unlocker')
    os.makedirs(d, exist_ok=True)
    return d


def file_sha256(path):
    h = hashlib.sha256()
    with open(path, 'rb') as f:
        while True:
            c = f.read(8 << 20)
            if not c:
                break
            h.update(c)
    return h.hexdigest()


def run_process(cmd, timeout=30.0, stdin_bytes=None):
    """Run a command capturing stdout/stderr via temp files.

    Using real files instead of pipes prevents Windows pipe-EOF hangs when a
    grandchild process (e.g. the adb server) inherits the handles.
    """
    # Optional fixed work dir.  On Windows/pwsh test runs an ACL-restricted
    # mkdtemp directory can reject creation of its child files; a pre-created
    # workspace directory avoids that.
    fixed_tmp = os.environ.get('Q3_PROC_TMP')
    if fixed_tmp:
        os.makedirs(fixed_tmp, exist_ok=True)
        tmpdir = fixed_tmp
    else:
        tmpdir = tempfile.mkdtemp(prefix='q3proc_')
    p_in = os.path.join(tmpdir, 'in.bin')
    p_out = os.path.join(tmpdir, 'out.txt')
    p_err = os.path.join(tmpdir, 'err.txt')
    try:
        if stdin_bytes is None:
            in_f = open(os.devnull, 'rb')
        else:
            with open(p_in, 'wb') as f:
                f.write(stdin_bytes)
            in_f = open(p_in, 'rb')
        with open(p_out, 'wb') as out_f, open(p_err, 'wb') as err_f:
            try:
                proc = subprocess.Popen(cmd, stdin=in_f, stdout=out_f, stderr=err_f)
            except OSError as e:
                return -998, '', 'could not start %s: %s' % (cmd[0], e)
            try:
                rc = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                proc.kill()
                try:
                    proc.wait(timeout=5)
                except Exception:
                    pass
                rc = -999
        in_f.close()
        out = open(p_out, 'rb').read().decode('utf-8', 'replace')
        err = open(p_err, 'rb').read().decode('utf-8', 'replace')
        if rc == -999 and 'TIMEOUT' not in err:
            err = (err + '\nTIMEOUT after %.0fs' % timeout).strip()
        return rc, out, err
    finally:
        try:
            in_f.close()
        except Exception:
            pass
        if not fixed_tmp:
            shutil.rmtree(tmpdir, ignore_errors=True)


class QuestDevice:
    def __init__(self, log, resources=None):
        self.log = log
        self.res = resources or resource_root()
        self.bin_dir = os.path.join(self.res, 'assets', 'bin')
        self.adb_exe = os.path.join(self.bin_dir, 'adb.exe')
        self.fastboot_exe = os.path.join(self.bin_dir, 'fastboot.exe')
        self.serial = None
        self.root_mode = None      # 'shell' | 'su'
        self.su_path = 'su'
        self.fastboot_mode = None  # 'bootloader' | 'fastbootd'
        self.work_dir = os.path.join(app_data_dir(), 'work')
        os.makedirs(self.work_dir, exist_ok=True)

    # ------------------------------------------------------------------ adb
    def _run_adb(self, args, timeout=30, stdin_bytes=None):
        cmd = [self.adb_exe]
        if self.serial:
            cmd += ['-s', self.serial]
        cmd += list(args)
        return run_process(cmd, timeout=timeout, stdin_bytes=stdin_bytes)

    def list_adb(self):
        rc, out, err = run_process([self.adb_exe, 'devices'], timeout=15)
        entries = []
        for line in out.splitlines():
            line = line.strip()
            if not line or line.startswith('List of devices') or line.startswith('*'):
                continue
            parts = line.split()
            if len(parts) >= 2:
                entries.append((parts[0], parts[1]))
        return entries

    def shell_text(self, cmd, timeout=20):
        rc, out, err = self._run_adb(['shell', cmd], timeout=timeout)
        return rc, (out + err).strip()

    def getprop(self, name, timeout=10):
        rc, out, err = self._run_adb(['shell', 'getprop', name], timeout=timeout)
        return out.strip()

    def push(self, local, remote, timeout=90):
        rc, out, err = self._run_adb(['push', local, remote], timeout=timeout)
        txt = (out + err).strip()
        if rc != 0 or 'error' in txt.lower():
            raise UnlockError('adb push %s -> %s failed: %s' % (os.path.basename(local), remote, txt[-300:]))
        return txt

    def pull(self, remote, local, timeout=90):
        rc, out, err = self._run_adb(['pull', remote, local], timeout=timeout)
        return rc, out, err

    def wait_for_device(self, timeout=90):
        """Wait until an authorized adb device is present; pick the first one."""
        t0 = time.time()
        last_note = 0.0
        saw_unauth = False
        while time.time() - t0 < timeout:
            entries = self.list_adb()
            ready = [s for s, st in entries if st == 'device']
            if ready:
                self.serial = ready[0]
                return self.serial
            unauth = [s for s, st in entries if st == 'unauthorized']
            if unauth and not saw_unauth:
                saw_unauth = True
                self.log('[!] Headset is connected but USB debugging is not authorized.')
                self.log('    Put on the headset and tap "Allow" on the "Allow USB debugging?" prompt.')
            now = time.time() - t0
            if now - last_note >= 15:
                last_note = now
                if not entries and not saw_unauth:
                    self.log('[*] Waiting for a Quest 3 in USB debugging mode... (%.0fs)' % now)
                elif entries:
                    self.log('[*] Waiting for authorized adb device (states: %s)...' % ', '.join('%s:%s' % e for e in entries))
            time.sleep(2)
        raise UnlockError(
            'No authorized adb device found. Connect the Quest 3 via USB, put on the '
            'headset and accept the "Allow USB debugging" prompt, then run again.')

    # ----------------------------------------------------------------- fastboot
    def fastboot_serial_present(self):
        rc, out, err = run_process([self.fastboot_exe, 'devices'], timeout=15)
        for line in out.splitlines():
            parts = line.split()
            if parts and parts[0] == self.serial and len(parts) >= 2 and parts[1] == 'fastboot':
                return True
        return False

    def fb(self, args, timeout=60):
        cmd = [self.fastboot_exe, '-s', self.serial] + list(args)
        return run_process(cmd, timeout=timeout)

    def wait_fastboot(self, timeout=90):
        t0 = time.time()
        while time.time() - t0 < timeout:
            if self.fastboot_serial_present():
                time.sleep(0.5)
                return True
            time.sleep(1)
        return False

    # --------------------------------------------------------------- root
    def detect_root(self):
        self.root_mode = None
        rc, out, err = self._run_adb(['shell', 'id'], timeout=8)
        if 'uid=0' in out:
            self.root_mode = 'shell'
            return True
        for cand in ('/system/bin/su', 'su', '/data/local/tmp/su'):
            rc, out, err = self._run_adb(['shell', '%s -c id 2>&1' % cand], timeout=8)
            if 'uid=0' in out:
                # cleanroot's su client has no interactive/stdin mode: it needs
                # ``-c CMD``.  Keep it separate from a normal su.
                self.root_mode = 'cleanroot' if cand == '/data/local/tmp/su' else 'su'
                self.su_path = cand
                return True
        return False

    def run_root_script(self, script, timeout=60):
        """Feed a script to a root shell on stdin (root adbd or `adb shell su`)."""
        if not self.root_mode:
            raise UnlockError('root not established')
        payload = (script.rstrip('\n') + '\necho __Q3_EXIT__=$?\nexit\n').encode('utf-8')
        if self.root_mode == 'shell':
            return self._run_adb(['shell'], timeout=timeout, stdin_bytes=payload)
        if self.root_mode == 'su':
            return self._run_adb(['shell', self.su_path], timeout=timeout, stdin_bytes=payload)

        # cleanroot 488: /data/local/tmp/su accepts only ``-c CMD`` and has a
        # bounded rootd timeout (max 300s).  Stage the script as a file so the
        # same multi-line scripts used by the 5314 tool still work.
        local = os.path.join(self.work_dir, 'q3_root_%s.sh' % os.urandom(5).hex())
        remote = '/data/local/tmp/q3_root_%s.sh' % os.urandom(5).hex()
        with open(local, 'wb') as f:
            f.write(payload)
        try:
            self.push(local, remote, timeout=30)
            seconds = max(5, min(300, int(timeout)))
            cmd = "%s --timeout %d -c 'sh %s'" % (self.su_path, seconds, remote)
            return self._run_adb(['shell', cmd], timeout=timeout + 15)
        finally:
            try:
                self.shell_text('rm -f %s' % remote, timeout=10)
            except Exception:
                pass
            try:
                os.remove(local)
            except OSError:
                pass

    def root_capture(self, cmd, timeout=90):
        """Run a snippet as root; return (exit_code, stdout_text).

        Result files carry a per-call nonce so a failed root shell can never be
        mistaken for output from an earlier command.
        """
        nonce = os.urandom(6).hex()
        out_remote = '/data/local/tmp/q3_out_%s.txt' % nonce
        rc_remote = '/data/local/tmp/q3_rc_%s.txt' % nonce
        script = ('(\n' + cmd + '\n) > %s 2>&1\n'
                  'echo $? > %s\n'
                  'chmod 666 %s %s 2>/dev/null\n'
                  % (out_remote, rc_remote, out_remote, rc_remote))
        s_rc, s_out, s_err = self.run_root_script(script, timeout=timeout)
        rc2, out, err = self._run_adb(
            ['shell', 'cat %s 2>/dev/null; echo; echo __Q3_RC__; cat %s 2>/dev/null; '
                       'rm -f %s %s' % (out_remote, rc_remote, out_remote, rc_remote)],
            timeout=30)
        out = out.replace('\r\n', '\n').replace('\r', '\n')
        body, sep, tail = out.rpartition('__Q3_RC__')
        if not sep:
            raise UnlockError('root command produced no result (adb rc=%s out=%r err=%r)'
                              % (s_rc, out[-400:], s_err[-400:]))
        code = -1
        for line in reversed(tail.splitlines()):
            line = line.strip()
            if line and line.lstrip('-').isdigit():
                code = int(line)
                break
        return code, body.strip('\n')

    def push_device_tools(self):
        dev_dir = os.path.join(self.res, 'assets', 'device')
        for name, remote in (('rb_bl', '/data/local/tmp/rb_bl'),
                             ('rpmb_dump', '/data/local/tmp/rpmb_dump'),
                             ('cc_passthrough', '/data/local/tmp/cc_passthrough')):
            self.push(os.path.join(dev_dir, name), remote, timeout=90)
        self.shell_text('chmod 755 /data/local/tmp/rb_bl /data/local/tmp/rpmb_dump /data/local/tmp/cc_passthrough', timeout=15)

    def ensure_root(self, timeout=150):
        if self.detect_root():
            self.log('[+] Root already available (%s).'
                     % ('persistent root adb shell' if self.root_mode == 'shell' else 'su'))
            if self.root_mode == 'cleanroot':
                # On 488 the directory may be 0771 after a boot; adb's shell
                # user owns it, while rootd cannot create q3_out/q3_rc files
                # there.  Put it back to 0777 so root_capture can stage output.
                self.shell_text('chmod 777 /data/local/tmp', timeout=10)
            self.push_device_tools()
            return
        raise UnlockError(
            'No existing root found. This 488 port is deliberately for an already-rooted '
            '52433670048800520 headset and expects cleanroot (/data/local/tmp/su) or su. '
            'No root exploit is bundled with this 488 port. Root the headset first '
            '(cleanroot root_on_boot / cleanroot app), then retry.')

    # --------------------------------------------------------------- RPMB
    def el1_rpmb_dump(self):
        """Dump the first 8 MiB of RPMB via the EL1 helper (2 MiB file pulled)."""
        local = os.path.join(self.work_dir, 'rpmb_dump.bin')
        if os.path.exists(local):
            os.remove(local)
        code, out = self.root_capture(
            'echo 0 > /proc/sys/kernel/kptr_restrict\n'
            'rm -f /data/local/tmp/rpmb_dump.bin\n'
            'chmod 755 /data/local/tmp/rpmb_dump\n'
            '/data/local/tmp/rpmb_dump 8192\n'
            'ls -l /data/local/tmp/rpmb_dump.bin', timeout=90)
        rc, o, e = self.pull('/data/local/tmp/rpmb_dump.bin', local, timeout=60)
        if not os.path.exists(local):
            raise UnlockError('rpmb_dump produced no file (rc=%s out=%r err=%r)'
                              % (code, out[-300:], (o + e)[-300:]))
        with open(local, 'rb') as f:
            b = f.read()
        if len(b) != 2097152:
            raise UnlockError('bad RPMB dump size %d (expected 2097152); helper output: %r'
                              % (len(b), out[-300:]))
        return b

    @staticmethod
    def parse_ovr0(rpmb):
        magic = rpmb[0x1800:0x1804]
        length = struct.unpack_from('<I', rpmb, 0x1804)[0]
        flags = struct.unpack_from('<I', rpmb, 0x1808)[0]
        if magic != b'OVR0' or length != 0xA28:
            raise UnlockError('unexpected RPMB OVR0 sector header: magic=%r len=%#x' % (magic, length))
        return flags

    def start_cc_passthrough(self, port=PORT, timeout=60):
        self._run_adb(['forward', 'tcp:%d' % port, 'tcp:%d' % port], timeout=15)
        script = ('chmod 755 /data/local/tmp/cc_passthrough\n'
                  'for p in $(pidof cc_passthrough); do kill -9 $p 2>/dev/null; done\n'
                  'sleep 0.5\n'
                  'setsid /data/local/tmp/cc_passthrough %d > /data/local/tmp/cc_pt_stdout.log 2>&1 < /dev/null &\n' % port)
        self.run_root_script(script, timeout=20)
        t0 = time.time()
        last = None
        while time.time() - t0 < timeout:
            tcp = None
            try:
                tcp = rop_unlock.TcpIkm(port=port)
                lb = tcp.op1_leak()
                q = struct.unpack('<32Q', lb)
                cm_base = q[15] - 0x30c14
                self.log('[+] Keymaster bridge ready: cm_base=%#x srv=%#x' % (cm_base, q[19]))
                return tcp
            except Exception as e:
                last = e
                if tcp is not None:
                    tcp.close()
                time.sleep(1.0)
        code, logtxt = self.root_capture('cat /data/local/tmp/cc_pt_stdout.log 2>/dev/null | tail -20')
        raise UnlockError('cc_passthrough bridge did not come up (%s). Helper log: %r'
                          % (last, logtxt[-400:]))

    def stop_cc_passthrough(self):
        try:
            # The helper drops from root to system (uid 1000); Toybox pkill
            # under cleanroot did not reap it here.  pidof + kill -9 from
            # rootd works and avoids a stale listener on port 39527.
            self.root_capture('for p in $(pidof cc_passthrough); do kill -9 $p 2>/dev/null; done; true', timeout=15)
        except Exception:
            pass
        try:
            self._run_adb(['forward', '--remove', 'tcp:%d' % PORT], timeout=10)
        except Exception:
            pass

    # ------------------------------------------------------------ syspatch
    def _dm_table(self):
        code, out = self.root_capture(
            'for d in /sys/block/dm-*; do\n'
            '  n=$(cat $d/dm/name 2>/dev/null)\n'
            '  s=$(cat $d/size 2>/dev/null)\n'
            '  sl=$(ls $d/slaves 2>/dev/null | tr "\\n" ",")\n'
            '  echo "Q3DM $(basename $d)|$n|$s|$sl"\n'
            'done')
        if code != 0:
            raise UnlockError('could not enumerate device-mapper devices (rc=%s out=%r)' % (code, out[-300:]))
        dm = {}
        for line in out.splitlines():
            line = line.strip()
            if not line.startswith('Q3DM '):
                continue
            parts = line[5:].split('|')
            if len(parts) != 4:
                continue
            name, size, slaves = parts[1], parts[2], parts[3]
            try:
                size_b = int(size) * 512
            except ValueError:
                size_b = -1
            dm[parts[0]] = {'name': name, 'size': size_b,
                            'slaves': [s for s in slaves.split(',') if s]}
        return dm

    def find_system_device(self, slot, image_size):
        """Locate the writable dm-linear device holding system_<slot>.

        On an unlocked headset (vbmeta flags=3) the top-level ``system_<slot>``
        is the plain linear mapping. On a stock locked headset a dm-verity
        device may sit on top of it (either named ``system_<slot>`` itself or
        ``system_<slot>-verity``), so prefer the device named ``system_<slot>``
        that has no dm slave, otherwise walk down the slave chain to the linear
        mapping of the same size.
        """
        dm = self._dm_table()

        def is_dm(name):
            return name in dm

        def is_linear_candidate(d):
            i = dm[d]
            return i['size'] == image_size and not any(is_dm(s) for s in i['slaves'])

        want = 'system_%s' % slot
        exact = [d for d, i in dm.items() if i['name'] == want]
        cands = exact + [d for d, i in dm.items()
                         if i['name'].startswith(want) and 'cow' not in i['name'] and d not in exact]
        pick = None
        for d in cands:
            if is_linear_candidate(d):
                pick = d
                break
        if pick is None:
            for d in cands:
                stack = list(dm[d]['slaves'])
                seen = set()
                while stack and pick is None:
                    s = stack.pop(0)
                    if s in seen:
                        continue
                    seen.add(s)
                    if s in dm and 'cow' not in dm[s]['name']:
                        if is_linear_candidate(s):
                            pick = s
                            break
                        stack.extend(dm[s]['slaves'])
                if pick:
                    break
        if pick is None and cands:
            pick = cands[0]
        if pick is None:
            names = ', '.join('%s=%s' % (d, i['name']) for d, i in sorted(dm.items()))
            raise UnlockError('could not find the system_%s block device (dm devices: %s)' % (slot, names))
        info = dm[pick]
        if info['size'] != image_size:
            raise UnlockError('system_%s device %s has unexpected size %d (expected %d)'
                              % (slot, pick, info['size'], image_size))
        return '/dev/block/' + pick

    def apply_syspatch(self, slot):
        """Apply the 4-block /system patch directly to the live dm device."""
        with open(os.path.join(self.res, 'assets', 'syspatch.json')) as f:
            data = json.load(f)
        sp = data['slots'][slot]
        bs = data['block_size']
        image_size = data['image_size']
        blocks = sp['blocks']
        dev = self.find_system_device(slot, image_size)
        self.log('[*] System device for slot %s: %s' % (slot, dev))

        def read_block_hashes():
            res = []
            for b in blocks:
                c, o = self.root_capture('dd if=%s bs=%d skip=%d count=1 2>/dev/null | sha256sum'
                                         % (dev, bs, b['block']), timeout=30)
                mm = re.search(r'\b([0-9a-f]{64})\b', o.lower())
                if c != 0 or not mm:
                    raise UnlockError('failed to read system block %d (rc=%s out=%r)'
                                      % (b['block'], c, o[-200:]))
                res.append(mm.group(1))
            return res

        def full_hash(prefix=''):
            c, o = self.root_capture(prefix + 'sha256sum %s' % dev, timeout=300)
            mm = re.search(r'\b([0-9a-f]{64})\b', o.lower())
            if c != 0 or not mm:
                raise UnlockError('could not read system partition %s (rc=%s out=%r)' % (dev, c, o[-300:]))
            return mm.group(1)

        # --- read-only phase: decide whether the patch is needed at all ---
        pre_hash = full_hash()
        cur = read_block_hashes()
        states = []
        for b, h in zip(blocks, cur):
            if h == b['before_sha256']:
                states.append('before')
            elif h == b['after_sha256']:
                states.append('after')
            else:
                raise UnlockError('system block %d has unexpected contents (%s...) - not the 488 '
                                  'stock layout. Refusing to patch.' % (b['block'], h[:16]))

        if pre_hash == sp['final_sha256']:
            if any(s != 'after' for s in states):
                raise UnlockError('system full hash matches final but patch blocks differ')
            self.log('[=] /system (slot %s) is already patched (SHA-256 %s... = final).' % (slot, pre_hash[:16]))
            return 'already'
        if all(s == 'after' for s in states):
            self.log('[=] /system (slot %s): all 4 boot-fix blocks already contain the patched bytes '
                     '(whole-image SHA-256 %s... differs from the reference final %s...; other unrelated '
                     'system modifications are present). Skipping the system patch.'
                     % (slot, pre_hash[:16], sp['final_sha256'][:16]))
            return 'already'
        if pre_hash != sp['stock_sha256']:
            raise UnlockError(
                'system_%s on the headset does not match the expected 488 stock image '
                '(sha256 %s...; expected stock %s... or patched %s...). Refusing to patch.'
                % (slot, pre_hash[:16], sp['stock_sha256'][:16], sp['final_sha256'][:16]))
        if any(s != 'before' for s in states):
            raise UnlockError('system full hash is stock but patch blocks are inconsistent - refusing to write')
        self.log('    Stock system SHA-256 matches expected (%s...); applying %d block(s)...'
                 % (pre_hash[:16], len(blocks)))
        need = list(blocks)

        blob = b''.join(base64.b64decode(b['after_b64']) for b in need)
        local = os.path.join(self.work_dir, 'q3_syspatch_blocks.bin')
        with open(local, 'wb') as f:
            f.write(blob)
        remote = '/data/local/tmp/q3_syspatch_blocks.bin'
        self.push(local, remote, timeout=30)

        cmds = ['blockdev --setrw %s' % dev,
                'ro=$(blockdev --getro %s); [ "$ro" = "0" ] || { echo "device still read-only"; exit 3; }' % dev]
        for i, b in enumerate(need):
            cmds.append('dd if=%s of=%s bs=%d skip=%d seek=%d count=1 conv=notrunc 2>&1'
                        % (remote, dev, bs, i, b['block']))
        cmds.append('sync')
        code, out = self.root_capture('set -e\n' + '\n'.join(cmds), timeout=60)
        if code != 0:
            raise UnlockError('writing system patch blocks failed (rc=%s out=%r)' % (code, out[-400:]))
        self.log('    wrote %d block(s) to %s; verifying readback...' % (len(need), dev))

        cur2 = read_block_hashes()
        for b, h in zip(blocks, cur2):
            if h != b['after_sha256']:
                raise UnlockError('system block %d readback mismatch after write (%s... != %s...)'
                                  % (b['block'], h[:16], b['after_sha256'][:16]))
        post_hash = full_hash('sync\n')
        self.root_capture('rm -f /data/local/tmp/q3_syspatch_blocks.bin', timeout=15)
        if post_hash != sp['final_sha256']:
            raise UnlockError('system full SHA-256 after patch is %s..., expected %s...'
                              % (post_hash[:16], sp['final_sha256'][:16]))
        self.log('[+] /system (slot %s) patched and verified: SHA-256 %s... = final.' % (slot, post_hash[:16]))
        return 'patched'

    # ------------------------------------------------------------ flashing
    def misc_is_zero(self):
        code, out = self.root_capture('dd if=/dev/block/by-name/misc bs=1024 count=1 2>/dev/null | sha256sum')
        m = re.search(r'\b([0-9a-f]{64})\b', out.lower())
        return bool(m) and m.group(1) == hashlib.sha256(b'\x00' * 1024).hexdigest()

    def prepare_boot_image(self, slot):
        with open(os.path.join(self.res, 'assets', 'images', 'manifest.json')) as f:
            man = json.load(f)
        ent = man['boot'][slot]
        src = os.path.join(self.res, 'assets', 'images', ent['zlib'])
        out_dir = os.path.join(self.work_dir, 'images')
        os.makedirs(out_dir, exist_ok=True)
        out = os.path.join(out_dir, 'boot_%s_p2.img' % slot)
        if os.path.exists(out) and os.path.getsize(out) == ent['size'] and file_sha256(out) == ent['sha256']:
            self.log('[=] Using cached patched boot image for slot %s.' % slot)
            return out
        self.log('[*] Extracting patched boot image for slot %s (35 MB -> 96 MB)...' % slot)
        h = hashlib.sha256()
        total = 0
        d = zlib.decompressobj()
        part = out + '.part'
        with open(src, 'rb') as fi, open(part, 'wb') as fo:
            while True:
                c = fi.read(1 << 20)
                if not c:
                    break
                dec = d.decompress(c)
                if dec:
                    fo.write(dec)
                    h.update(dec)
                    total += len(dec)
            dec = d.flush()
            if dec:
                fo.write(dec)
                h.update(dec)
                total += len(dec)
        if total != ent['size'] or h.hexdigest() != ent['sha256']:
            try:
                os.remove(part)
            except OSError:
                pass
            raise UnlockError('bundled boot image for slot %s failed its integrity check' % slot)
        os.replace(part, out)
        return out

    def _wait_android_boot_for_fallback(self, timeout=120):
        """Wait for Android after an unsuccessful bootloader-mode attempt."""
        t0 = time.time()
        while time.time() - t0 < timeout:
            rc, out, err = self._run_adb(['shell', 'getprop', 'sys.boot_completed'], timeout=8)
            if out.strip() == '1':
                return True
            time.sleep(3)
        return False

    def reboot_to_fastbootd(self, timeout=60):
        self.log('[*] Rebooting to userspace fastbootd via adb ...')
        self._run_adb(['reboot', 'fastboot'], timeout=20)
        if not self.wait_fastboot(timeout):
            raise UnlockError('headset did not enter userspace fastbootd within %ds' % timeout)
        self.fastboot_mode = 'fastbootd'
        self.log('[+] Headset is in fastbootd (serial %s).' % self.serial)

    def reboot_to_flash_mode(self, timeout=90):
        """Prefer bootloader fastboot, but fall back to userspace fastbootd.

        On the tested 488 unit, rb_bl bootloader (and adb reboot bootloader)
        sets the correct boot reason but fastboot is not enumerated on the USB
        host before the unit returns to Android.  fastbootd IS enumerated and
        exposes raw boot_b/vbmeta_b with the upstream fastboot binary, so use
        it as a fallback instead of failing the whole unlock flow.
        """
        self.log('[*] Rebooting to bootloader via rb_bl (safe SYS_reboot path)...')
        self.run_root_script('/data/local/tmp/rb_bl bootloader', timeout=15)
        boot_timeout = min(25, timeout)
        if self.wait_fastboot(boot_timeout):
            self.fastboot_mode = 'bootloader'
            self.log('[+] Headset is in bootloader fastboot mode (serial %s).' % self.serial)
            return
        self.log('[!] bootloader fastboot did not enumerate within %ds.' % boot_timeout)
        self.log('[*] Waiting for Android to return, then trying fastbootd fallback...')
        if not self._wait_android_boot_for_fallback(120):
            raise UnlockError('bootloader fastboot is unavailable and Android did not return for fastbootd fallback')
        self.reboot_to_fastbootd(timeout)

    # Kept as an alias for callers of the original upstream method.
    def reboot_to_bootloader(self, timeout=90):
        return self.reboot_to_flash_mode(timeout)

    def _fb_checked(self, res, label, require_okay=True):
        rc, out, err = res
        txt = (out + err).strip()
        ok = (rc == 0 and 'FAILED' not in txt and 'error:' not in txt.lower()
              and (not require_okay or 'OKAY' in txt))
        self.log('    [fastboot] %s -> %s' % (label, 'OK' if ok else 'FAILED'))
        if not ok:
            raise UnlockError('fastboot %s failed (rc=%s): %s' % (label, rc, txt[-500:]))
        return txt

    def flash_boot_fix(self, slot, misc_zero):
        rc, out, err = self.fb(['getvar', 'unlocked'], timeout=20)
        txt = out + err
        if 'unlocked: yes' not in txt:
            raise UnlockError('fastboot reports bootloader NOT unlocked (%r); refusing to flash.'
                              % txt.strip()[-200:])
        self.log('    [fastboot] unlocked: yes')
        rc, out, err = self.fb(['getvar', 'current-slot'], timeout=20)
        txt = out + err
        if ('current-slot: %s' % slot) not in txt:
            raise UnlockError('fastboot active slot mismatch (expected %s): %r' % (slot, txt.strip()[-160:]))
        self.log('    [fastboot] current-slot: %s' % slot)

        if not misc_zero:
            self._fb_checked(self.fb(['erase', 'misc'], timeout=30), 'erase misc')
        else:
            self.log('    misc BCB is already zero - skipping misc erase.')

        images_dir = os.path.join(self.res, 'assets', 'images')
        with open(os.path.join(images_dir, 'manifest.json')) as f:
            man = json.load(f)
        vb = man['vbmeta'][slot]
        boot_img = self.prepare_boot_image(slot)
        if self.fastboot_mode == 'fastbootd':
            # The standard --disable-verity/--disable-verification fastboot
            # options are bootloader-oriented.  For the userspace fastbootd
            # fallback, make the AVB flags part of the images themselves
            # (HASHING_DISABLED|VERIFICATION_DISABLED = 3) and flash them as
            # ordinary raw images.  boot_fix_already_applied() accepts these
            # flags on the next run.
            vbd = os.path.join(self.work_dir, 'vbmeta_disabled')
            os.makedirs(vbd, exist_ok=True)
            def _disabled(src_file, dst_name):
                data = bytearray(open(src_file, 'rb').read())
                flags = int.from_bytes(data[120:124], 'big') | 3
                data[120:124] = flags.to_bytes(4, 'big')
                dst = os.path.join(vbd, dst_name)
                open(dst, 'wb').write(data)
                return dst
            main_vb = _disabled(os.path.join(images_dir, vb['vbmeta']['file']), 'vbmeta_%s.img' % slot)
            sys_vb = _disabled(os.path.join(images_dir, vb['vbmeta_system']['file']), 'vbmeta_system_%s.img' % slot)
            self._fb_checked(self.fb(['flash', 'vbmeta_%s' % slot, main_vb], timeout=60),
                             'fastbootd flash vbmeta_%s (flags=3)' % slot)
            self._fb_checked(self.fb(['flash', 'vbmeta_system_%s' % slot, sys_vb], timeout=60),
                             'fastbootd flash vbmeta_system_%s (flags=3)' % slot)
        else:
            self._fb_checked(self.fb(['--disable-verity', '--disable-verification',
                                      'flash', 'vbmeta_%s' % slot,
                                      os.path.join(images_dir, vb['vbmeta']['file'])], timeout=60),
                             'flash vbmeta_%s (disable-verity/verification)' % slot)
            self._fb_checked(self.fb(['--disable-verity', '--disable-verification',
                                      'flash', 'vbmeta_system_%s' % slot,
                                      os.path.join(images_dir, vb['vbmeta_system']['file'])], timeout=60),
                             'flash vbmeta_system_%s (disable-verity/verification)' % slot)
        self._fb_checked(self.fb(['flash', 'boot_%s' % slot, boot_img], timeout=240),
                         'flash boot_%s' % slot)
        self.log('[*] Flashing complete; rebooting to Android...')
        try:
            self.fb(['reboot'], timeout=30)
        except Exception:
            pass

    # ------------------------------------------------------------- checks
    def boot_fix_already_applied(self, slot, syspatch_status):
        """True when the headset already runs the fully patched state (re-run)."""
        if syspatch_status != 'already':
            self.log('    [check] system patch not yet in final state -> boot/vbmeta flash needed')
            return False
        locked = self.getprop('ro.boot.flash.locked')
        vbcolor = self.getprop('ro.boot.verifiedbootstate')
        cur_slot = self.getprop('ro.boot.slot_suffix')
        if locked != '0' or vbcolor != 'orange' or cur_slot != '_%s' % slot:
            self.log('    [check] boot state differs (flash.locked=%r verifiedbootstate=%r slot=%r) '
                     '-> boot/vbmeta flash needed' % (locked, vbcolor, cur_slot))
            return False
        with open(os.path.join(self.res, 'assets', 'images', 'manifest.json')) as f:
            man = json.load(f)
        want_boot = man['boot'][slot]['sha256']
        code, out = self.root_capture('sha256sum /dev/block/by-name/boot_%s' % slot, timeout=120)
        m = re.search(r'\b([0-9a-f]{64})\b', out.lower())
        if code != 0 or not m or m.group(1) != want_boot:
            self.log('    [check] boot_%s is not the bundled patched boot image -> boot/vbmeta flash needed' % slot)
            return False
        # Top-level vbmeta must disable verity + verification (bits 0 and 1).
        # vbmeta_system may be stock (flags 0, as in the proven slot-A layout) or
        # also carry the disable flags (proven slot-B layout).
        rules = (('vbmeta_%s' % slot, lambda f: (f & 3) == 3),
                 ('vbmeta_system_%s' % slot, lambda f: f == 0 or (f & 3) == 3))
        for part, ok_flags in rules:
            code, out = self.root_capture(
                'dd if=/dev/block/by-name/%s bs=1 skip=120 count=4 2>/dev/null | od -An -tu1' % part)
            try:
                vals = [int(x) for x in out.split()]
            except ValueError:
                vals = []
            if code != 0 or len(vals) != 4:
                self.log('    [check] could not read %s AVB flags -> boot/vbmeta flash needed' % part)
                return False
            flags = (vals[0] << 24) | (vals[1] << 16) | (vals[2] << 8) | vals[3]
            if not ok_flags(flags):
                self.log('    [check] %s AVB flags=%#x not in the expected unlocked layout '
                         '-> boot/vbmeta flash needed' % (part, flags))
                return False
        return True

    def wait_for_android_boot(self, timeout=300):
        t0 = time.time()
        booted = False
        last_st = ''
        recovery_since = None
        while time.time() - t0 < timeout:
            el = time.time() - t0
            if self.fastboot_serial_present():
                raise UnlockError('headset rebooted back into fastboot instead of Android (%.0fs)' % el)
            st = None
            for s, state in self.list_adb():
                if s == self.serial:
                    st = state
                    break
            if st == 'recovery':
                if recovery_since is None:
                    recovery_since = time.time()
                    self.log('    [!] headset is in recovery mode (%.0fs); waiting briefly...' % el)
                elif time.time() - recovery_since > 15:
                    raise UnlockError('headset booted into recovery instead of Android - the boot fix '
                                      'was not accepted. Do not wipe data; re-run the tool or inspect the log.')
            else:
                recovery_since = None
            if st == 'device':
                rc, out, err = self._run_adb(['shell', 'getprop sys.boot_completed'], timeout=10)
                if out.strip() == '1':
                    booted = True
                    break
            elif st and st != last_st:
                self.log('    adb state: %s (%.0fs)' % (st, el))
            last_st = st or ''
            time.sleep(3)
        if not booted:
            st = None
            for s, state in self.list_adb():
                if s == self.serial:
                    st = state
            raise UnlockError('Android did not finish booting within %ds (adb state: %s).' % (timeout, st))
        self.log('[+] sys.boot_completed=1 after %.0fs; waiting 25s to confirm stability...'
                 % (time.time() - t0))
        time.sleep(25)

    def is_root_now(self):
        rc, out, err = self._run_adb(['shell', 'id'], timeout=15)
        if 'uid=0' in out:
            return True
        for cand in ('/system/bin/su', 'su'):
            rc, out, err = self._run_adb(['shell', '%s -c id 2>&1' % cand], timeout=15)
            if 'uid=0' in out:
                return True
        return False

    def verify_final_state(self, slot, wait_ce=True):
        root_ok = self.is_root_now()
        script = ('getprop sys.boot_completed; getprop ro.boot.slot_suffix; '
                  'getprop ro.build.version.incremental; getprop ro.boot.flash.locked; '
                  'getprop ro.boot.vbmeta.device_state; getprop ro.boot.verifiedbootstate; '
                  'getprop ro.secure; getprop ro.debuggable; getenforce; getprop ro.crypto.state; '
                  'getprop ro.crypto.type; getprop sys.user.0.ce_available; cat /proc/cmdline')
        rc, out, err = self._run_adb(['shell', script], timeout=20)
        lines = [x.strip() for x in out.replace('\r', '').splitlines()]
        while len(lines) < 13:
            lines.append('')
        vb_state = lines[4]
        checks = [
            ('root shell available (adb shell uid=0 or su)', root_ok),
            ('sys.boot_completed=1', lines[0] == '1'),
            ('active slot = _%s (got %s)' % (slot, lines[1]), lines[1] == '_%s' % slot),
            ('build supported (%s)' % lines[2], lines[2] in ACCEPTED_BUILDS),
            ('ro.boot.flash.locked=0', lines[3] == '0'),
            ('ro.boot.verifiedbootstate=orange', lines[5] == 'orange'),
            ('vbmeta device state unlocked (got %r)' % (vb_state or 'n/a'), vb_state in ('', 'unlocked')),
            ('ro.secure=0', lines[6] == '0'),
            ('ro.debuggable=1', lines[7] == '1'),
            ('SELinux permissive (got %s)' % lines[8], lines[8].lower() == 'permissive'),
            ('ro.crypto.state=encrypted (got %s)' % lines[9], lines[9] == 'encrypted'),
            ('kernel cmdline enforcing=0', 'enforcing=0' in lines[12]),
        ]
        ok = True
        for name, passed in checks:
            self.log('    [%s] %s' % ('OK' if passed else '!!', name))
            ok = ok and passed
        ce_ok = lines[11] == 'true'
        if not ce_ok and wait_ce:
            t0 = time.time()
            while time.time() - t0 < 45:
                time.sleep(3)
                rc, o2, _ = self._run_adb(['shell', 'getprop sys.user.0.ce_available'], timeout=10)
                if o2.strip() == 'true':
                    ce_ok = True
                    break
        if ce_ok:
            self.log('    [OK] sys.user.0.ce_available=true (user storage decrypted)')
        else:
            self.log('    [--] sys.user.0.ce_available is not true yet - unlock the headset screen and '
                     'confirm apps/storage work (informational only).')
        return ok, checks

    # ------------------------------------------------------------ cleanup
    def cleanup(self):
        if not self.root_mode:
            return
        script = (
            'for p in $(pidof cc_passthrough); do kill -9 $p 2>/dev/null; done\n'
            'rm -f /data/local/tmp/cc_pt_stdout.log '
            '/data/local/tmp/cc_passthrough /data/local/tmp/rb_bl /data/local/tmp/rpmb_dump '
            '/data/local/tmp/rpmb_dump.bin /data/local/tmp/q3_syspatch_blocks.bin '
            '/data/local/tmp/q3_out*.txt /data/local/tmp/q3_rc*.txt\n'
            # Do not delete /data/local/tmp/su: on 488 it is the cleanroot su
            # client and deleting it breaks root for the rest of the boot.
            'sync\n')
        try:
            self.run_root_script(script, timeout=30)
        except Exception:
            pass
