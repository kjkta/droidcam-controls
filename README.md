# DroidCam Controls for Omarchy

An Omarchy bar widget and hardened `droidcam.service` wrapper for running your phone as a webcam via **DroidCam** or **DroidCam OBS** — with live camera controls, real-time feed throughput verification, boot-safe ADB startup, and automatic stall recovery.

The repository root **is** the Omarchy plugin (`manifest.json` at root, bundled `bin/droidcam-ctl`, zero hardcoded paths), so it installs directly via `omarchy plugin add`.

## Features

### Supported

- **One-click control** — start, stop, and restart the DroidCam service from the popup card, or **right-click** to toggle and **middle-click** to restart directly from the bar.
- **Dual-protocol live camera controls** — works with **both DroidCam OBS and classic DroidCam**:
  - **Why two paths?** Classic `droidcam-cli` sends zoom/focus/flash as `CMD /v1/ctl?<code>` on the video socket, which **DroidCam OBS ignores**. DroidCam OBS exposes a separate HTTP remote API on port `4747` (on fresh TCP connections, so the video stream is never disturbed). The plugin probes `GET /v1/camera/info` and routes controls over HTTP on DroidCam OBS, falling back to the private stdin FIFO for classic DroidCam.
  - **All phone apps** (via `droidcam-cli` local software flips on stdin FIFO): **Mirror** (`M` — horizontal flip) and **Flip** (`V` — vertical flip), with active-state highlight.
  - **Classic DroidCam** (via stdin FIFO): **Zoom − / Zoom +**, **Focus** (autofocus trigger), **Flash** (LED torch).
  - **DroidCam OBS** (via HTTP remote API, buttons highlighted with live phone state):
    - **Zoom − / Zoom +** (steps by `0.2×`, clamped to the active camera's `zmMin`/`zmMax`), **Zoom 1×** reset, and current zoom factor display.
    - **Focus** (`PUT /v1/camera/autofocus`).
    - **Flash** (torch toggle; disabled with a tooltip on cameras without a flash such as front cameras, highlighted while lit).
    - **Switch cam** — cycles front/back/other lenses (`/v1/camera/active/<n>` from `/v1/camera/camera_list`).
    - **AE lock** (exposure lock, `aeLock` state), **WB lock** (white-balance lock, `wbLock` state), **Mic** mute toggle (enabled when the phone reports `audioMute` `0`/`1`).
    - **White balance presets** — all 8 modes: Auto, Daylight, Cloudy, Shade, Tungsten, Warm FL, Fluorescent, Twilight.
  - **HTTP controls in `listen` mode too** — when the phone connects to your PC (`listen` mode), the wrapper discovers the phone's IP from `droidcam-cli`'s established socket via `/proc` and drives the same DroidCam OBS HTTP API.
  - **Phone battery & model** — shown in the Phone/Target row on both classic (`GET /battery`) and DroidCam OBS (`/v1/phone/battery_info`, with charging indicator), cached for 45s.
  - **Pro / stream-state error handling** — HTTP `550` surfaces a clear "requires DroidCam OBS Pro" message (and disables remote buttons until a command succeeds); HTTP `555` reports that the phone stream is stopped. Rapid clicks are serialized (`flock` in the wrapper + an in-widget command queue) so double-clicks are never dropped or overwritten.
- **Live feed verification** — distinguishes "service is running" from "video frames are actually arriving" by measuring `droidcam-cli`'s `/proc/<MainPID>/io` throughput delta (`B/s`, `KB/s`, `MB/s`) without opening or interfering with `/dev/video0`.
- **Automatic stall recovery** — `droidcam-cli` often stays running at `0 B/s` after the phone app drops the stream (aggressive OEM battery management, app switch, flaky Wi-Fi). In `adb` and `ip` modes, the widget auto-restarts the user service after **45 s of sustained `0 B/s`** — only while the service is fully running and the phone is still connected and authorized — with a **5-minute cooldown** and a cap of **3 attempts per 30 minutes** so it never fights systemd's `StartLimitBurst`. Disable it with the **Auto-recover stalled feed** setting.
- **Distinct bar icon states**:
  - Dimmed crossed-out camera (`󰕨`) — Stopped
  - Accent webcam (`󰖠`) — Live feed confirmed coming through
  - Amber outline camera (`󰯜`) — Starting or active with `0 B/s` feed
  - Red crossed-out outline camera (`󰯛`) — Error / unauthorized / offline
- **Pipeline status checklist** in the popup:
  - **Phone / Target** — USB/ADB state (`device`, `unauthorized`, `offline`, `daemon_stopped`, unplugged) with model name — detected across Google, Samsung, Xiaomi/Redmi/POCO, OPPO/Realme, OnePlus, vivo, Huawei, Motorola, Sony, Nothing, ASUS, LG, and ZTE devices — or Wi-Fi/listen/iOS target info.
  - **USB tunnel** — whether `adb forward` has `tcp:<port>` mapped (in `adb` mode).
  - **Camera feed** — live throughput or stalled prompt.
  - **Virtual cam** — loopback device readiness and active consumer apps reading from it.
- **All `droidcam-cli` connection modes & flags** configurable via Omarchy's bar widget settings (`barWidget.schema` in `manifest.json`):
  - Connection mode: `adb` (Android USB), `ip` (Wi-Fi/LAN), `listen` (phone connects to this PC), `ios` (iPhone USB via `usbmuxd`)
  - Phone IP/host (`ip` mode) and port (default `4747`)
  - Optional Android device serial (`ANDROID_SERIAL`) for multi-device USB setups
  - Video resolution (`640x480`, `1280x720`, `1920x1080`; the free tier of the classic phone app may cap at 480p)
  - Audio passthrough (`-a`, requires `snd_aloop`)
  - Auto-recover stalled feed (on by default; `adb`/`ip` modes only)
  - Initial horizontal/vertical flip (`-hflip`, `-vflip`)
  - Custom v4l2loopback device path (`-dev=PATH`, default `/dev/video0`)
  - Custom systemd user unit name (default `droidcam.service`, created automatically on first start)
- **Journal error banner** — surfaces the latest relevant error (e.g., `Connection reset! Is the app running?`, `unauthorized`, `No devices detected`).
- **One-click live preview** — launches `mpv` (or `ffplay` fallback) on the virtual camera device while streaming.
- **Boot-safe service wrapper** (`droidcam-ctl run`) — fixes ADB `PATH` and cold-start enumeration race conditions on boot.
- **Omarchy-native UI & safety** — uses `qs.Ui` components (`PopupCard`, `ToggleSwitch`, `Button`), `Commons.Color`/`Style` tokens, `i18n/en.json`, `Text.PlainText` everywhere, markup stripping for tooltips, strict regex/range validation of all settings, horizontal **and vertical** bar layouts, private `0600` control FIFO, and zero background polling when stopped with the popup closed.

### Feature coverage & limitations

**Controls by connection mode:**

| Control | `adb` (Android USB) | `ip` (Wi-Fi) | `listen` | `ios` (iPhone USB) |
|---|---|---|---|---|
| Start / stop / restart / status / throughput | ✅ | ✅ | ✅ | ✅ |
| Mirror / vertical Flip (local decoder flips) | ✅ | ✅ | ✅ | ✅ |
| Classic FIFO: Zoom ±, Focus, Flash | ✅ | ✅ | ✅ | ✅ |
| DroidCam OBS HTTP: zoom/focus/torch/cam switch/locks/WB/mic | ✅ | ✅ | ✅ (peer IP auto-discovered) | ❌ no HTTP API on iOS |
| Phone battery & model | ✅ | ✅ | ✅ | battery via classic only |
| Auto-recover stalled feed | ✅ | ✅ | ❌ (manual restart only) | ❌ |

**Classic DroidCam vs. DroidCam OBS app support:**

| Feature | Classic DroidCam (`com.dev47apps.droidcam`) | DroidCam OBS (`com.dev47apps.obsdroidcam`) |
|---|---|---|
| Video into `/dev/video0` | ✅ via `droidcam-cli` | ✅ via `droidcam-cli` |
| Zoom − / + | ✅ FIFO (`CMD /v1/ctl?6/7`) | ✅ HTTP `/v3/camera/zoom/` (also Zoom 1× reset) |
| Autofocus trigger | ✅ FIFO | ✅ HTTP `/v1/camera/autofocus` |
| Torch / Flash | ✅ FIFO | ✅ HTTP `/v1/camera/torch_toggle` (guarded when camera has no LED) |
| Mirror / vertical Flip | ✅ local `droidcam-cli` decoder flip | ✅ local `droidcam-cli` decoder flip |
| Battery % | ✅ `GET /battery` (cached 45s) | ✅ `/v1/phone/battery_info` (cached 45s) |
| Camera switch (front/back) | ❌ not exposed by `droidcam-cli` | ✅ HTTP `/v1/camera/active/<n>` |
| Exposure lock (AE lock) / WB lock | ❌ not exposed by `droidcam-cli` | ✅ HTTP `el_toggle` / `wbl_toggle` |
| White balance presets | ❌ not exposed by `droidcam-cli` stdin | ✅ all 8 presets via `/v1/camera/wb_mode/<0-7>` |
| Mic mute toggle | ❌ | ✅ when phone reports `audioMute` `0`/`1` (button disabled otherwise) |
| Free-tier resolution | capped at 480p on the phone side | 720p+ |

**Not currently supported / out of scope:**

- **DroidCam OBS free tier remote controls locked by `550`** — on a non-Pro DroidCam OBS install the phone returns HTTP `550` for locked remote endpoints. Zoom/flash/focus remote HTTP commands need DroidCam OBS Pro (or use local Mirror/Flip). Classic DroidCam's stdin controls work without a Pro upgrade.
- **Manual ISO / shutter speed / manual focus distance / EV sliders** — DroidCam OBS's HTTP API has endpoints for these (`/v3/camera/iso/`, `/ss/`, `/mf/`, `/ev/`), but the popup does not expose sliders for them.
- **Changing resolution / audio / initial flips mid-stream** — `-size=`, `-a`, and `-hflip`/`-vflip` are `droidcam-cli` startup flags. Change them in widget settings and click **Restart** (the widget syncs settings before restarting).
- **`ios` mode remote camera controls** — the DroidCam iOS app has no HTTP remote API, so `ios` mode provides video plus local Mirror/Flip only.
- **Audio output device setup (`-a` + ALSA loopback)** — enabling `audio` passes `-a` to `droidcam-cli`, but routing that audio into apps (e.g., via `snd_aloop` or PipeWire/PulseAudio configuration) is a system-level setup. When `audio` is off, the phone reports `audioMute` `< 0` and the Mic mute button stays disabled.
- **Automatic kernel module setup** — `v4l2loopback` (and `snd_aloop` if audio is enabled) must be configured at the system level.
- **OBS Studio native plugin source integration** — this drives `droidcam-cli` into a `v4l2loopback` virtual webcam (usable in OBS Studio as a Video Capture Device), not OBS Studio's DroidCam OBS plugin source.

### Scripting live controls from the CLI

`bin/droidcam-ctl` can be called directly (handy for Hyprland keybindings):

```bash
CTL=~/.config/omarchy/plugins/io.github.kjkta.droidcam/bin/droidcam-ctl
$CTL status
$CTL cmd zoom_in            # also: zoom_out, zoom_reset, autofocus, flash, hflip, vflip
$CTL cmd switch_camera      # DroidCam OBS
$CTL cmd exposure_lock      # DroidCam OBS (AE lock toggle)
$CTL cmd wb_lock            # DroidCam OBS
$CTL cmd wb_daylight        # wb_auto, wb_incandescent, wb_warm_fluorescent, wb_twilight, wb_daylight, wb_cloudy, wb_shade
$CTL cmd wb_mode cloudy     # 0-7 or auto/incandescent/warm-fluorescent/twilight/fluorescent/daylight/cloudy/shade
$CTL cmd focus_mode macro   # 0-3 or normal/macro/continuous/infinity (DroidCam OBS)
$CTL cmd zoom_to 2.0        # exact zoom factor clamped to camera range (DroidCam OBS)
```

## Requirements & external dependencies

The plugin runs inside `omarchy-shell` and does **not** modify system files automatically. All commands below are run manually by you, the user.

### 1. Packages

On Arch / Omarchy:

- `droidcam` (provides `/usr/bin/droidcam-cli`)
- `v4l2loopback-dkms` plus matching kernel headers (e.g., `linux-headers`)
- `android-tools` **or** `android-sdk-platform-tools` (provides `adb`; note `android-sdk-platform-tools` installs to `/opt/android-sdk/platform-tools/adb`, which triggers the boot `PATH` issue explained below)
- `python3` (runs `bin/droidcam-ctl`; standard library only — no pip packages)
- Optional: `usbutils` (`lsusb`, improves USB detection when the ADB daemon is idle)
- Optional: `mpv` or `ffmpeg` (`ffplay`) for the **Preview** button
- Optional: `android-udev` if `adb devices` reports `no permissions`
- Optional: `usbmuxd` for `ios` USB mode, `snd_aloop` for audio (`-a`)

### 2. Virtual camera kernel module (`v4l2loopback`)

`/dev/video0` must exist at boot with `exclusive_caps=1` so Chromium, Firefox, Zoom, Meet, and OBS recognize it as a webcam.

`/etc/modules-load.d/v4l2loopback.conf`:

```text
v4l2loopback
```

`/etc/modprobe.d/v4l2loopback.conf`:

```text
options v4l2loopback exclusive_caps=1 card_label="Virtual Camera" devices=1 width=1920 height=1080
```

Load it immediately without rebooting (or reboot after saving):

```bash
sudo modprobe v4l2loopback
```

### 3. Phone setup (Android USB / ADB)

1. Enable **Developer options** and **USB debugging** on your phone.
2. Plug it in via USB and tap **Allow** on the USB debugging prompt (check **Always allow from this computer** so boot autostart works unattended).
3. Install and open **DroidCam** (`com.dev47apps.droidcam`) or **DroidCam OBS** (`com.dev47apps.obsdroidcam`) on the phone and start streaming before expecting frames to flow. (Note: DroidCam OBS ignores classic `CMD /v1/ctl` socket commands, which is why this plugin uses DroidCam OBS's HTTP API for zoom/focus/torch and keeps stdin FIFO for local flips and classic fallback.)

## Install

**From a git repository (e.g., the marketplace or this repo's GitHub URL):**

```bash
omarchy plugin add https://github.com/kjkta/droidcam-controls --enable
```

That's all. The systemd user unit is **created automatically the first time you start DroidCam** from the widget (or `droidcam-ctl start`): the wrapper writes `~/.config/systemd/user/<serviceName>` pointing at the installed `bin/droidcam-ctl` and runs `systemctl --user daemon-reload`. An existing unit that wasn't created by this plugin is never overwritten — you'll get a clear error instead, and can opt in explicitly with `install-service`.

To start automatically at login:

```bash
systemctl --user enable --now droidcam.service
```

Check status and logs:

```bash
systemctl --user status droidcam.service
journalctl --user -u droidcam.service -n 40 --no-pager
```

**From a local checkout** (for development):

```bash
omarchy plugin add /path/to/droidcam-controls --enable
```

## Uninstall / removal

1. Stop and disable the user service (skip `disable` if you never enabled it):

   ```bash
   systemctl --user disable --now droidcam.service
   ```

2. Remove the plugin from your bar and delete its checkout:

   ```bash
   omarchy plugin remove io.github.kjkta.droidcam --yes
   ```

3. Delete the systemd user unit created by the wrapper and reload systemd:

   ```bash
   rm ~/.config/systemd/user/droidcam.service
   systemctl --user daemon-reload
   systemctl --user reset-failed 2>/dev/null || true
   ```

4. Remove the plugin's own state (settings shared by all installs, per-service):

   ```bash
   rm -rf ~/.config/droidcam-controls
   rm -f "$XDG_RUNTIME_DIR"/droidcam-ctl-*.{io,fifo,phone,flips,lock,recovery.io,recovery.lock}.json 2>/dev/null
   rm -f "$XDG_RUNTIME_DIR"/droidcam-ctl-*.fifo "$XDG_RUNTIME_DIR"/droidcam-ctl-*.lock \
      "$XDG_RUNTIME_DIR"/droidcam-ctl-*.recovery.{json,lock} 2>/dev/null
   ```

   (Only the `config.json` there matters unless you reinstall; the `XDG_RUNTIME_DIR` files are transient.)

5. Optional — remove the `v4l2loopback` system configuration you created in *Requirements* above (delete the two files under `/etc/modules-load.d/` and `/etc/modprobe.d/` and reboot, or `sudo modprobe -r v4l2loopback` for the current session). Leave them if other apps use the virtual camera.

## Starting Automatically on Boot (and the ADB Pitfalls)

To start DroidCam automatically when you log in:

```bash
systemctl --user enable --now droidcam.service
```

### Why a plain `ExecStart=/usr/bin/droidcam-cli ... adb 4747` fails on boot

Pointing `droidcam.service` directly at `droidcam-cli` caused intermittent boot failures for three reasons seen in `journalctl --user -u droidcam.service`:

1. **`Error: Error loading devices: check if adb is installed.`**
   When `adb` comes from `android-sdk-platform-tools` (`/opt/android-sdk/platform-tools/adb`) instead of `android-tools` (`/usr/bin/adb`), the systemd user manager's initial `PATH` on boot does **not** include `/opt/android-sdk/platform-tools`. Later manual restarts work only after your desktop session imports `PATH` into systemd.
   - **Fix:** the generated unit sets `Environment="PATH=/opt/android-sdk/platform-tools:/usr/local/bin:/usr/bin:/bin"`, and `droidcam-ctl` also prepends `/opt/android-sdk/platform-tools` to `PATH`.

2. **`Error: No devices detected` right after starting the ADB daemon**
   On a cold boot, `droidcam-cli` starts the ADB server (`* daemon not running; starting now at tcp:5037`) and immediately queries devices before the phone finishes USB/ADB enumeration — so it exits with code 1 even though the phone is plugged in.
   - **Fix:** `droidcam-ctl run` starts `adb start-server`, polls `adb devices -l` for up to 20 seconds until a device reaches state `device`, reports clear messages for `unauthorized` or `offline`, and clears any stale `tcp:<port>` forward before launching `droidcam-cli`.

3. **No TTY / retry behavior under systemd**
   `droidcam-cli` disables live controls if passed `-nocontrols`, or reads stdin directly.
   - **Fix:** `droidcam-ctl run` creates a fresh private (`0600`) FIFO attached read-write to fd 0 and executes `droidcam-cli` via `os.execve` (so `MainPID` is `droidcam-cli` directly for clean `SIGTERM` shutdown, `/proc/<MainPID>/io` monitoring, and instant live controls with 0% idle CPU). The unit uses `Restart=on-failure`, `RestartSec=5s`, `StartLimitIntervalSec=120`, and `StartLimitBurst=6` so transient boot errors recover without looping forever when the phone is unplugged.

> **Note:** On boot, if the phone is plugged in and authorized *before the DroidCam app is opened*, `droidcam-cli` may log `Error: Connection reset! Is the app running?`. Open the DroidCam app on your phone and click **Restart** (or middle-click the bar icon). With **Auto-recover stalled feed** enabled, this also recovers by itself.

## Android brand quirks (troubleshooting)

DroidCam reliability problems are usually the phone killing the app or connection, not the plugin. The most common culprits, by vendor:

- **Xiaomi / Redmi / POCO (MIUI / HyperOS)** — the most aggressive battery killer. Grant the DroidCam app **No battery restrictions** (Settings → Apps → DroidCam → Battery saver → No restrictions), enable **Autostart**, and turn off **Memory extension** if streams die on app switch. MIUI also delays the ADB authorization dialog; tap **Allow** promptly.
- **Samsung (One UI)** — Settings → Battery → **Background usage limits** → add DroidCam to **Never sleeping apps**, and disable **Put unused apps to sleep**. Samsung cameras may cap some modes at 30 FPS, which lowers the bitrate the widget reports (the feed is still live).
- **OPPO / Realme / OnePlus (ColorOS)** — enable **Allow auto-start**, and in battery settings set DroidCam to **Allow background activity**; disable the Deep optimization/Smart background power saver passes for it.
- **vivo / iQOO (Funtouch/Origin)** — enable **High background power consumption** allowance for DroidCam and lock it in the recent-apps view so the swipe-clean doesn't kill it.
- **Google Pixel (stock-ish)** — usually fine; hold the recent-apps and disable **Pause app activity if unused** if DroidCam is infrequently used.
- **All vendors** — prefer USB (`adb` mode) for calls, keep the phone unlocked or grant the app "keep screen on while streaming", and check the **Camera feed** row in the popup: `0 B/s` with the app open means the phone-side stream stopped — restart DroidCam on the phone, then **Restart** here (or let auto-recovery do it).
- **`adb devices` shows `unauthorized`** — the phone is showing the "Allow USB debugging?" prompt: tap **Allow** (tick *Always allow from this computer*). The widget surfaces this state live in the Phone row and won't hammer the service with restarts while unauthorized.
- **Multiple phones connected** — set the **Android serial** setting so the wrapper pins `ANDROID_SERIAL` instead of grabbing whichever device enumerated first.

## Tests

```bash
python3 -m unittest discover -s tests -v
node tests/test_status_model.js
```

## License

MIT — see [LICENSE](LICENSE).
