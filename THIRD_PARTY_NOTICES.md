# Third-party components

This 488 port inherits binary helpers and platform-tools from Quest3Unlocker and no
longer bundles the 5314 Tiramisu/SukiSU root payloads. Third-party components remain
under their own upstream licenses and are not covered by the port's license.

| Component | Where | Upstream / notes |
| --- | --- | --- |
| Android SDK Platform-Tools (`adb.exe`, `fastboot.exe`, `AdbWinApi.dll`, `AdbWinUsbApi.dll`) | `src/assets/bin/` | https://developer.android.com/tools/releases/platform-tools - Apache License 2.0 |
| Unicorn Engine (Python package) | runtime dependency (`requirements.txt`) | https://www.unicorn-engine.org - GPL-2.0 |
| LIEF (Python package) | runtime dependency (`requirements.txt`) | https://lief.re - Apache License 2.0 |
| PyInstaller (optional packaging) | build dependency (`requirements-build.txt`) | https://pyinstaller.org - GPL-2.0 with bootloader exception |
| Device helpers `rb_bl`, `rpmb_dump`, `cc_passthrough` | `src/assets/device/` | inherited from upstream Quest3Unlocker v1.0.0; no separate license stated by upstream |

If you redistribute binaries built from this tree, keep the upstream license notices for
the components listed above.
