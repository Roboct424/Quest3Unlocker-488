#!/usr/bin/env python3
"""Build Quest3Unlocker 488 assets from stock build 52433670048800520 images.

Targets the upstream v1.0.2 (q3-syspatch-v2 / build-keyed) engine.

The 488 keymaster_b/tz_b loadable segments are byte-identical to the 5314
images used by the original tool.  Therefore the keymaster ROP chains are
unchanged.  We rebuild only the build-specific data:

  * /system four-block boot-fix delta (patched init + build.prop flags)
  * patched boot image (ramdisk prop.default + enforcing=0 cmdline)
  * stock vbmeta images (padded to the full partition size)
  * manifest.json (hashes and sizes)

Inputs are expected beside this script in ./stock488 by default:
  system.img init build.prop boot.img vbmeta.img vbmeta_system.img
"""
import argparse
import base64
import hashlib
import json
import os
import struct
import zlib

import lz4.block


BUILD_ID = "52433670048800520"


# 284-byte FBE keyring stub copied from the original 5314 syspatch (unchanged
# code) and placed in the zero padding after .plt at 0x281d10 in init 488.
_HERE = os.path.dirname(os.path.abspath(__file__))
FBE_STUB = open(os.path.join(_HERE, "fbe_stub_488.bin"), "rb").read()
assert len(FBE_STUB) == 0x11c


def sha(b):
    return hashlib.sha256(b).hexdigest()


def sha_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for c in iter(lambda: f.read(8 << 20), b""):
            h.update(c)
    return h.hexdigest()


def cpio_offsets(raw):
    off = 0
    out = {}
    while off + 110 <= len(raw):
        vals = [int(raw[off + 6 + i * 8:off + 14 + i * 8], 16) for i in range(13)]
        fsize, namesize = vals[6], vals[11]
        name = raw[off + 110:off + 110 + namesize - 1].decode("utf-8", "replace")
        data_off = (off + 110 + namesize + 3) & ~3
        out[name] = (data_off, fsize)
        off = (data_off + fsize + 3) & ~3
        if name == "TRAILER!!!":
            break
    return out


def legacy_dec(d):
    assert d[:4] == b"\x02\x21\x4c\x18"
    p, out = 4, bytearray()
    while p < len(d):
        n = struct.unpack_from("<I", d, p)[0]
        p += 4
        if n == 0:
            break
        out += lz4.block.decompress(d[p:p + n], uncompressed_size=8 << 20)
        p += n
    return bytes(out)


def legacy_comp(raw, level=12):
    out = bytearray(struct.pack("<I", 0x184C2102))
    for i in range(0, len(raw), 8 << 20):
        c = lz4.block.compress(raw[i:i + (8 << 20)], store_size=False,
                               mode="high_compression", compression=level)
        out += struct.pack("<I", len(c)) + c
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--stock-dir", default=os.path.join(os.path.dirname(__file__), "stock488"))
    ap.add_argument("--out", default=os.path.join(os.path.dirname(__file__), "src", "assets"))
    ap.add_argument("--build-dir", default=os.path.join(os.path.dirname(__file__), "build"))
    args = ap.parse_args()
    sd, out, bd = args.stock_dir, args.out, args.build_dir
    os.makedirs(os.path.join(out, "images"), exist_ok=True)
    os.makedirs(bd, exist_ok=True)

    system_path = os.path.join(sd, "system.img")
    init_path = os.path.join(sd, "init")
    bp_path = os.path.join(sd, "build.prop")
    system = open(system_path, "rb").read()
    init = open(init_path, "rb").read()
    bp = open(bp_path, "rb").read()

    # ---- init patch (exactly the 5314 changes, at the 488 addresses) -----
    init_p = bytearray(init)
    init_p[0x13EB60:0x13EB64] = bytes.fromhex("6c0c0514")  # b 0x281d10
    init_p[0x1CBDB8:0x1CBDBC] = bytes.fromhex("00008052")  # mov w0,#0 (setenforce)
    assert not any(init_p[0x281D10:0x281D10 + len(FBE_STUB)])
    init_p[0x281D10:0x281D10 + len(FBE_STUB)] = FBE_STUB
    init_p = bytes(init_p)

    # ---- build.prop patch ------------------------------------------------
    bp_p = bytearray(bp)
    for a, b in ((b"ro.secure=1", b"ro.secure=0"),
                 (b"ro.adb.secure=1", b"ro.adb.secure=0"),
                 (b"ro.debuggable=0", b"ro.debuggable=1"),
                 (b"ro.force.debuggable=0", b"ro.force.debuggable=1")):
        assert bp_p.count(a) == 1
        bp_p[bp_p.find(a) + len(a) - 1] = b[-1]
    bp_p = bytes(bp_p)
    bp_diff = [i for i, (a, b) in enumerate(zip(bp, bp_p)) if a != b]
    assert len(bp_diff) == 4

    init_block_base = system.find(init[:4096]) // 4096
    assert init_block_base >= 0 and system[init_block_base * 4096:init_block_base * 4096 + len(init)] == init
    bp_start = system.find(bp)
    assert bp_start >= 0 and system[bp_start:bp_start + len(bp)] == bp
    bp_blocks = sorted({(bp_start + i) // 4096 for i in bp_diff})
    assert len(bp_blocks) == 1

    blocks = []
    for init_off in (0x13E000, 0x1CB000, 0x281000):
        blk = init_block_base + init_off // 4096
        before = system[blk * 4096:(blk + 1) * 4096]
        after = init_p[init_off:init_off + 4096]
        assert before == init[init_off:init_off + 4096]
        assert before != after
        blocks.append((blk, before, after))
    blk = bp_blocks[0]
    before = system[blk * 4096:(blk + 1) * 4096]
    o = blk * 4096 - bp_start
    after = bp_p[o:o + 4096]
    assert before == bp[o:o + 4096] and before != after
    blocks.append((blk, before, after))
    blocks.sort(key=lambda x: x[0])
    assert [x[0] for x in blocks] == [76631, 76772, 76954, 85006]

    # ---- stock -> final system hash (stream, then verify by full SHA) ----
    final_path = os.path.join(bd, "system_final.img")
    pos = 0
    with open(final_path, "wb") as f:
        for blk, before, after in blocks:
            f.write(system[pos:blk * 4096])
            f.write(after)
            pos = (blk + 1) * 4096
        f.write(system[pos:])
    stock_sha, final_sha = sha(system), sha_file(final_path)
    slot = {
        "stock_sha256": stock_sha,
        "final_sha256": final_sha,
        "blocks": [{
            "block": blk, "offset": blk * 4096,
            "before_sha256": sha(before), "after_sha256": sha(after),
            "before_b64": base64.b64encode(before).decode(),
            "after_b64": base64.b64encode(after).decode(),
        } for blk, before, after in blocks],
    }
    sp = {"format": "q3-syspatch-v2", "block_size": 4096,
          "image_size": len(system), "builds": {BUILD_ID: slot}}
    with open(os.path.join(out, "syspatch.json"), "w") as f:
        json.dump(sp, f, indent=1)
    print("syspatch: image=%d stock=%s final=%s blocks=%s" %
          (len(system), stock_sha[:16], final_sha[:16], [x[0] for x in blocks]))

    # ---- patched boot image ---------------------------------------------
    boot = open(os.path.join(sd, "boot.img"), "rb").read()
    assert len(boot) == 100663296 and boot[:8] == b"ANDROID!"
    ks, rs, _, hs = struct.unpack_from("<IIII", boot, 8)
    assert struct.unpack_from("<I", boot, 40)[0] == 4
    roff = ((4096 + ks + 4095) // 4096) * 4096
    raw = legacy_dec(boot[roff:roff + rs])
    off, size = cpio_offsets(raw)["prop.default"]
    prop = bytes(raw[off:off + size])
    prop_p = bytearray(prop)
    for a, b in ((b"ro.secure=1", b"ro.secure=0"),
                 (b"ro.adb.secure=1", b"ro.adb.secure=0"),
                 (b"ro.debuggable=0", b"ro.debuggable=1"),
                 (b"ro.force.debuggable=0", b"ro.force.debuggable=1")):
        assert prop_p.count(a) == 1
        prop_p[prop_p.find(a) + len(a) - 1] = b[-1]
    # v1.0.2 also patches the recovery init in this same boot ramdisk so that
    # adbd keeps working from recovery (SELinux permissive).  For 5314 the
    # change is one instruction at init+0x152138; the equivalent 488 recovery
    # init instruction is at init+0x1520f8 (security_setenforce(1) -> (0)).
    co = cpio_offsets(raw)
    cinit_off, cinit_size = co["system/bin/init"]
    REC_INIT_PATCH = 0x1520f8
    assert raw[cinit_off + REC_INIT_PATCH:cinit_off + REC_INIT_PATCH + 4] == bytes.fromhex("20008052")
    raw_p = bytearray(raw)
    raw_p[off:off + size] = prop_p
    raw_p[cinit_off + REC_INIT_PATCH:cinit_off + REC_INIT_PATCH + 4] = bytes.fromhex("00008052")
    comp = legacy_comp(bytes(raw_p), 12)
    assert legacy_dec(comp) == bytes(raw_p)
    boot_p = bytearray(len(boot))
    boot_p[:roff] = boot[:roff]
    struct.pack_into("<I", boot_p, 12, len(comp))
    boot_p[44:44 + 1536] = b"\0" * 1536
    boot_p[44:44 + len(b"enforcing=0")] = b"enforcing=0"
    boot_p[roff:roff + len(comp)] = comp
    boot_final = os.path.join(bd, "boot_final.img")
    open(boot_final, "wb").write(boot_p)
    boot_sha = sha(boot_p)
    print("boot: stock=%s patched=%s sha=%s ramdisk=%d" %
          (os.path.basename(system_path), os.path.basename(boot_final), boot_sha, len(comp)))

    # ---- vbmeta (full 64K partitions, zeros after the AVB block) ---------
    vbs = {}
    for key in ("vbmeta", "vbmeta_system"):
        d = open(os.path.join(sd, key + ".img"), "rb").read()
        assert d[:4] == b"AVB0" and int.from_bytes(d[120:124], "big") == 0 and len(d) <= 65536
        full = d + b"\0" * (65536 - len(d))
        name = "%s_%s_stock.img" % (key, BUILD_ID)
        open(os.path.join(out, "images", name), "wb").write(full)
        vbs[key] = {"sha256": sha(full), "flags": 0}
        print(key, len(d), sha(full)[:16])

    # ---- images manifest --------------------------------------------------
    zpath = os.path.join(out, "images", "boot_%s_p2.img.zlib" % BUILD_ID)
    zdata = zlib.compress(boot_p, 9)
    assert zlib.decompress(zdata) == boot_p
    open(zpath, "wb").write(zdata)
    man = {"boot": {}, "vbmeta": {}}
    man["boot"][BUILD_ID] = {"zlib": "boot_%s_p2.img.zlib" % BUILD_ID, "size": len(boot_p),
                             "sha256": boot_sha, "zlib_size": len(zdata)}
    man["vbmeta"][BUILD_ID] = {k: {"file": "%s_%s_stock.img" % (k, BUILD_ID),
                                  "sha256": v["sha256"], "flags": v["flags"]}
                              for k, v in vbs.items()}
    with open(os.path.join(out, "images", "manifest.json"), "w") as f:
        json.dump(man, f, indent=1)
    print("wrote manifest, boot zlib", len(zdata))


if __name__ == "__main__":
    main()
