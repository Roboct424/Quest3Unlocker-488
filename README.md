# Quest3Unlocker-488 — UNTESTED upstream v1.0.2 rebase

> ## UNTESTED REVISION — NO DEVICE TESTS COMPLETED
>
> This branch now uses the upstream **Quest3Unlocker v1.0.2 engine** (the
> Quest 3 engine shipped inside upstream v2.0.1) with Quest 3 build
> `52433670048800520` (488) data. **No device tests have been completed on
> this revision.** `safe_tests.py` has not been run yet either. Treat this as
> experimental code, not a validated unlocker.
>
> The earlier `v0.1.0-preflight` tag was based on upstream v1.0.0 and its
> evidence does **not** validate this v1.0.2 rebase. See that tag/release for
> the old, preflight-only snapshot.
>
> **First-time unlock in upstream v1.0.2 now WIPES metadata, userdata and
> vision.** All apps and user data on the headset will be erased. The old
> v1.0.0 FBE-preservation approach is gone.
>
> **This is not a one-click tool.** `client.py unlock` requires an interactive
> confirmation phrase and refuses `--yes`/piped input; `src/main.py` then asks
> its own `YES`. A failure can permanently brick the headset. The 488 data is
> still not supported by official upstream.
>
> Unofficial community fork of
> [GoshaByte/Quest3Unlocker](https://github.com/GoshaByte/Quest3Unlocker).
> Not affiliated with Meta or GoshaByte.

## What changed in this rebase

- Ported to upstream **v1.0.2** Quest 3 engine: build-keyed assets,
  `q3-syspatch-v2`, read-only preflight, hardened ROP checks/revert, resume
  state, recovery-adbd boot patch, and first-time wipe of
  `metadata`/`userdata`/`vision`.
- 488 keymaster/TZ bootchain, syspatch and images are keyed to build
  `52433670048800520`.
- `build_488_assets.py` regenerates the 488 assets:
  - 488 boot image now includes the v1.0.2 recovery-init setenforce patch at
    recovery init offset `0x1520f8` (in addition to the boot `prop.default`
    flags and cmdline `enforcing=0`);
  - `syspatch.json` uses `q3-syspatch-v2` with one build;
  - stock vbmeta images are padded to 64 KiB and build-keyed.
- Cleanroot `/data/local/tmp/su` support was re-applied for 488:
  - `su -c` detection and file-staged scripts (cleanroot has no stdin shell);
  - `/data/local/tmp` set to 0777 for rootd result files;
  - helper cleanup by `pidof`/`kill -9` because the bridge drops to uid 1000;
  - `/data/local/tmp/su` is not deleted by cleanup.
- The upstream 5314 Tiramisu/SukiSU payloads are **not bundled** in this fork;
  root must already exist (cleanroot). No root exploit is included.
- 488 `q_leak['S_after']` bug fixed earlier is already present in upstream
  v1.0.2; no extra patch is needed for it.
- The previous v0.1.0 fastbootd fallback and the old stage scripts/evidence
  were not merged into this v1.0.2 rebase.

## Safe tests

After installing the runtime dependencies, run the separate safe-only script:

```powershell
py -3.14 -m pip install -r requirements.txt
py -3.14 safe_tests.py
```

`safe_tests.py` performs only:

1. offline asset/self-test;
2. read-only device preflight: build/root, EL1 RPMB dump, keymaster leak;
3. read-only OTA/slot preflight, whole-`/system` SHA-256 and block baseline,
   local vbmeta manifest verification.

It **never** calls stage-0, write ROP, syspatch write, erase/wipe, flash or
reboot. It does start the temporary keymaster leak bridge and may write helper
files to `/data/local/tmp`; it stops the bridge afterwards.

It has **not been run** against this revision. Its failure is not evidence
that the unlock is safe or unsafe; report results with the full log.

## Requirements

- Windows x64 host (the upstream v1.0.2 engine also has Linux launcher/setup
  code, but the 488 rebase is untested there).
- Python 3.14 x64 with `unicorn==2.1.4`, `lief==1.0.0`
  (`requirements.txt`).
- Quest 3 (`eureka`), build `52433670048800520`, slot `_b` was the only slot
  observed on the development unit; source supports a/b but both are untested.
- Existing root: cleanroot `/data/local/tmp/su` or another `su`.
- An offline stock 488 OTA is strongly recommended before the final unlock.
  There is no verified EDL/firehose recovery.

Asset regeneration additionally needs `lz4` (`requirements-build.txt` lists
the optional build tools plus PyInstaller/lz4). `build.py` is the inherited
upstream PyInstaller wrapper for `src/main.py`; `client.py` and `safe_tests.py`
run from source.

## Unlock path still present

`src/main.py` is the upstream v1.0.2 unlock flow with 488 data. It can
write RPMB flags, patch `/system`, flash boot/vbmeta and **wipe user data** on
first unlock. `client.py unlock` is only an extra interactive guard before it:

```text
python client.py unlock
  -> type: I UNDERSTAND UNLOCK IS IRREVERSIBLE
  -> src/main.py asks: Type YES
```

It is intentionally not shown as a quick-start command. Do not run it on a
headset you cannot afford to lose, especially while this revision is untested.

## Files

| Path | Purpose |
| --- | --- |
| `safe_tests.py` | separate SAFE-ONLY offline/read-only test script (not run yet) |
| `client.py` | phrase-gated unlock launcher; no test commands |
| `src/main.py` | upstream v1.0.2 unlock CLI, build gate retargeted to 488 |
| `src/unlock_core.py` | v1.0.2 device engine + cleanroot 488 glue |
| `src/selftest.py` | offline 488 asset/ROP checks (not device tests) |
| `src/rop_unlock.py`, `src/tw/` | keymaster ROP engine; bootchain_488 |
| `src/assets/` | 488 syspatch/images + helper binaries; no Tiramisu |
| `build_488_assets.py` | regenerate 488 syspatch/boot/vbmeta assets from stock 488 inputs |
| `fbe_stub_488.bin` | 284-byte FBE boot-fix stub used by the generator |
| `docs/RECOVERY.md` | recovery/stock-restore limits |
| `LICENSE`, `UPSTREAM-NOTICE.md`, `THIRD_PARTY_NOTICES.md` | license scope and attribution |

## Upstream / credits / license

Upstream Quest3Unlocker v1.0.2 engine and assets are
© GoshaByte / meewene fork contributors; upstream has **no license file**, and
this fork does not relicense that code. Port additions (488 data, generator,
cleanroot integration, safe_tests/client, docs) are MIT-licensed; see
`LICENSE`, `UPSTREAM-NOTICE.md` and `THIRD_PARTY_NOTICES.md`.

Historic old engine snapshot with v1.0.0 preflight evidence:
[`v0.1.0-preflight`](https://github.com/Roboct424/Quest3Unlocker-488/releases/tag/v0.1.0-preflight).
It is not a validation of this revision.
