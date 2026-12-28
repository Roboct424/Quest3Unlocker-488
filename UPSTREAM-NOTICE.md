# Upstream notice

This repository is an unofficial fork/port of
[GoshaByte/Quest3Unlocker](https://github.com/GoshaByte/Quest3Unlocker) v1.0.0
for Meta Quest 3 build `52433670048800520`.

Upstream's README states that its original code and assets are © GoshaByte and
that no separate license file is included. Upstream had no license file at the
time this notice was written. This fork does **not** relicense GoshaByte's
code or assets, and the MIT license in `LICENSE` applies only to this port's
original additions, tests and documentation.

The port was developed as a GitHub fork of the public upstream repository.
Upstream code and assets are present for study, reproducibility and personal
use. If you redistribute a standalone bundle, verify that you have the rights
to redistribute all upstream files and third-party binaries first. No upstream
endorsement is implied.

Specifically added or changed by this port:

- 488 build gate, syspatch/boot/vbmeta/keymaster/tz data and generator;
- 488 cleanroot/su integration, `/data/local/tmp` and helper-cleanup fixes;
- the missing `S_after` key in `q_leak` (runtime stage-0 bug fix);
- fastbootd fallback and pre-flagged vbmeta path;
- all `client.py`, test scripts, evidence and documentation added here.

The upstream 5314 Tiramisu/SukiSU root payloads are **not** bundled in this
fork; the port expects an already-rooted headset.

Meta, Meta Quest, Horizon OS and related marks belong to Meta Platforms, Inc.
This project is not affiliated with or endorsed by Meta or GoshaByte.
