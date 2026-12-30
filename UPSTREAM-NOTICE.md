# Upstream notice

This repository is an unofficial fork/port of
[GoshaByte/Quest3Unlocker](https://github.com/GoshaByte/Quest3Unlocker) for
Meta Quest 3 build `52433670048800520`.

The current main branch is based on the **Quest3Unlocker v1.0.2 Quest 3 engine**
(the engine shipped inside upstream v2.0.1 and built from the hardened
[meewene/Quest3Unlocker](https://github.com/meewene/Quest3Unlocker) fork).
Upstream has **no license file**; its README states original code and assets
are © GoshaByte, with third-party components under their own licenses. This
fork does **not** relicense upstream code/assets. The MIT license in `LICENSE`
applies only to this port's original additions, tests and documentation.

The port is developed as a GitHub fork. Upstream code and assets are present
for study, reproducibility and personal use. If you redistribute a standalone
bundle, verify that you have the rights to redistribute all upstream and
third-party files first. No upstream endorsement is implied.

Added or changed by this port:

- 488 build gate and build-keyed syspatch/boot/vbmeta/keymaster/TZ data;
- 488 shape of the upstream v1.0.2 recovery-init (adbd permissive) patch in the
  patched boot image; `build_488_assets.py` and `fbe_stub_488.bin`;
- 488 cleanroot/su integration, `/data/local/tmp` staging and helper cleanup;
- `safe_tests.py`, `client.py` guard and documentation.

The upstream Tiramisu/SukiSU root payloads are **not bundled** in this fork;
it expects an already-rooted headset, and no root exploit is included.

The old `v0.1.0-preflight` tag is based on upstream v1.0.0 and has its own
history/evidence. It is not a validation of the current untested v1.0.2
rebase.

Meta, Meta Quest, Horizon OS and related marks belong to Meta Platforms, Inc.
This project is not affiliated with or endorsed by Meta or GoshaByte.
