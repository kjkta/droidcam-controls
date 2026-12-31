.pragma library

function sanitizePlainText(value, maxLen) {
  var limit = maxLen && maxLen > 0 ? maxLen : 180
  var s = String(value === undefined || value === null ? "" : value)
  s = s.replace(/[\u0000-\u001f\u007f]+/g, " ")
  s = s.replace(/[<>]/g, "")
  s = s.replace(/\s+/g, " ").trim()
  if (s.length > limit) return s.slice(0, limit - 1) + "…"
  return s
}

function urlToPath(fileUrl) {
  var s = String(fileUrl || "")
  if (s.indexOf("file://") === 0) s = s.slice(7)
  try {
    return decodeURIComponent(s)
  } catch (e) {
    return s
  }
}

function formatRate(bytesPerSec, formatNumberFn) {
  var bps = Math.max(0, Number(bytesPerSec) || 0)
  var fmt = typeof formatNumberFn === "function"
    ? formatNumberFn
    : function(v, d) { return Number(v).toFixed(d || 0) }
  if (bps >= 1048576) return fmt(bps / 1048576, 1) + " MB/s"
  if (bps >= 1024) return fmt(bps / 1024, 0) + " KB/s"
  return fmt(bps, 0) + " B/s"
}

function parseStatusJson(rawText) {
  if (!rawText || !String(rawText).trim()) return null
  try {
    var parsed = JSON.parse(String(rawText))
    if (!parsed || typeof parsed !== "object") return null
    return parsed
  } catch (e) {
    return null
  }
}

function isServiceBusy(activeState) {
  return activeState === "active" || activeState === "activating" || activeState === "reloading"
}

function overallGlyph(overall) {
  switch (overall) {
    case "live": return "\u{F05A0}"      // md-webcam
    case "starting":
    case "no_feed": return "\u{F0BDC}"   // md-video_outline
    case "error": return "\u{F0BDB}"     // md-video_off_outline
    default: return "\u{F0568}"          // md-video_off
  }
}

// WB mode indices match both DroidCam OBS (/v1/camera/wb_mode/N) and classic wb_values.
var WB_MODES = [
  "auto",
  "incandescent",
  "warm-fluorescent",
  "twilight",
  "fluorescent",
  "daylight",
  "cloudy-daylight",
  "shade"
]

var WB_PRESET_COMMANDS = {
  wb_auto: 0,
  wb_incandescent: 1,
  wb_warm_fluorescent: 2,
  wb_twilight: 3,
  wb_fluorescent: 4,
  wb_daylight: 5,
  wb_cloudy: 6,
  wb_shade: 7
}

var UI_COMMANDS = {
  zoom_in: true,
  zoom_out: true,
  autofocus: true,
  flash: true,
  hflip: true,
  vflip: true,
  zoom_reset: true,
  switch_camera: true,
  exposure_lock: true,
  wb_lock: true,
  mic_mute: true,
  wb_auto: true,
  wb_incandescent: true,
  wb_warm_fluorescent: true,
  wb_twilight: true,
  wb_fluorescent: true,
  wb_daylight: true,
  wb_cloudy: true,
  wb_shade: true
}

function hasOwn(obj, key) {
  return Object.prototype.hasOwnProperty.call(obj, String(key))
}

function isValidLiveCommand(name) {
  return hasOwn(UI_COMMANDS, name)
}

function wbCommandForMode(mode) {
  var idx = Number(mode)
  if (!isFinite(idx) || Math.floor(idx) !== idx || idx < 0 || idx >= WB_MODES.length) return ""
  for (var cmd in WB_PRESET_COMMANDS) {
    if (hasOwn(WB_PRESET_COMMANDS, cmd) && WB_PRESET_COMMANDS[cmd] === idx) return cmd
  }
  return ""
}

function wbPresetMode(name) {
  return hasOwn(WB_PRESET_COMMANDS, name) ? WB_PRESET_COMMANDS[name] : -1
}

// Gate both button `enabled` and click dispatch (qs.Ui Button ignores `enabled` in MouseArea).
function canSendCommand(name, state) {
  if (!isValidLiveCommand(name)) return false
  var s = state || {}
  var feedActive = Boolean(s.feedActive)
  var controlsReady = Boolean(s.controlsReady)
  var apiAvailable = Boolean(s.cameraApiAvailable)
  var proLocked = Boolean(s.proLocked)
  var localFifoOk = feedActive && controlsReady
  var httpOk = feedActive && apiAvailable && !proLocked

  // Mirror/Flip are software flips local to droidcam-cli -> always stdin FIFO.
  if (name === "hflip" || name === "vflip") return localFifoOk

  if (name === "switch_camera") {
    if (!httpOk) return false
    return Number(s.cameraCount) !== 1
  }
  if (name === "exposure_lock") return httpOk
  if (name === "wb_lock") return httpOk && s.wbLockAvailable !== false
  if (name === "mic_mute") return httpOk && Boolean(s.micAvailable)
  if (name === "zoom_reset") return httpOk && Number(s.zoomValue) >= 0
  if (hasOwn(WB_PRESET_COMMANDS, name)) return httpOk && s.wbAvailable !== false

  // zoom_in / zoom_out / autofocus / flash: HTTP on DroidCam OBS, FIFO on classic DroidCam.
  if (apiAvailable) {
    if (proLocked || !feedActive) return false
    if (name === "flash" && s.torchAvailable === false) return false
    return true
  }
  return localFifoOk
}
