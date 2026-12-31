#!/usr/bin/env node
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const src = fs
  .readFileSync(path.join(__dirname, "../StatusModel.js"), "utf8")
  .replace(/^\.pragma library\s*/m, "");

const ctx = {};
vm.createContext(ctx);
vm.runInContext(src, ctx);

// Markup neutralization for shared tooltip sinks
const hostile = '<img src="https://example.invalid/tracker">\x1b\n<script>alert(1)</script>';
const safe = ctx.sanitizePlainText(hostile);
assert.ok(!safe.includes("<"), "must strip <");
assert.ok(!safe.includes(">"), "must strip >");
assert.ok(!/[\x00-\x1f\x7f]/.test(safe), "must strip control chars");

// File URL conversion (used to locate bundled bin/droidcam-ctl portably)
assert.equal(ctx.urlToPath("file:///home/user/.config/omarchy/plugins/io.github.kjkta.droidcam/bin/droidcam-ctl"), "/home/user/.config/omarchy/plugins/io.github.kjkta.droidcam/bin/droidcam-ctl");
assert.equal(ctx.urlToPath("file:///tmp/my%20plugin/bin/droidcam-ctl"), "/tmp/my plugin/bin/droidcam-ctl");

// Rate formatting
assert.equal(ctx.formatRate(0), "0 B/s");
assert.equal(ctx.formatRate(15360), "15 KB/s");
assert.equal(ctx.formatRate(2621440), "2.5 MB/s");

// JSON parsing robustness
assert.equal(ctx.parseStatusJson(""), null);
assert.equal(ctx.parseStatusJson("{not json"), null);
assert.equal(ctx.parseStatusJson('{"overall":"live"}').overall, "live");

// Glyphs
assert.equal(ctx.overallGlyph("live"), "\u{F05A0}");
assert.equal(ctx.overallGlyph("off"), "\u{F0568}");
assert.equal(ctx.overallGlyph("error"), "\u{F0BDB}");
assert.equal(ctx.overallGlyph("no_feed"), "\u{F0BDC}");

// Live camera command allowlist
const uiCommands = [
  "zoom_in", "zoom_out", "autofocus", "flash", "hflip", "vflip",
  "zoom_reset", "switch_camera", "exposure_lock", "wb_lock", "mic_mute",
  "wb_auto", "wb_incandescent", "wb_warm_fluorescent", "wb_twilight",
  "wb_fluorescent", "wb_daylight", "wb_cloudy", "wb_shade"
];
for (const cmd of uiCommands) {
  assert.equal(ctx.isValidLiveCommand(cmd), true, `expected ${cmd} to be allowed`);
}
for (const bad of ["rm -rf /", "toString", "__proto__", "", "wb_mode", "zoom_to", "focus_mode"]) {
  assert.equal(ctx.isValidLiveCommand(bad), false, `expected ${bad} to be rejected`);
}

// WB preset mapping round-trips 0..7
for (let mode = 0; mode < 8; mode++) {
  const cmd = ctx.wbCommandForMode(mode);
  assert.ok(ctx.isValidLiveCommand(cmd), `WB mode ${mode} maps to valid command ${cmd}`);
  assert.equal(ctx.wbPresetMode(cmd), mode);
}
assert.equal(ctx.wbCommandForMode(-1), "");
assert.equal(ctx.wbCommandForMode(8), "");
assert.equal(ctx.wbCommandForMode(1.5), "");
assert.equal(ctx.wbPresetMode("nope"), -1);

// canSendCommand gating across classic, DroidCam OBS, Pro lock, and capability states
const classic = { feedActive: true, controlsReady: true, cameraApiAvailable: false };
assert.equal(ctx.canSendCommand("zoom_in", classic), true);
assert.equal(ctx.canSendCommand("flash", classic), true);
assert.equal(ctx.canSendCommand("hflip", classic), true);
assert.equal(ctx.canSendCommand("switch_camera", classic), false);
assert.equal(ctx.canSendCommand("exposure_lock", classic), false);
assert.equal(ctx.canSendCommand("wb_auto", classic), false);
assert.equal(ctx.canSendCommand("zoom_in", { ...classic, controlsReady: false }), false);
assert.equal(ctx.canSendCommand("zoom_in", { ...classic, feedActive: false }), false);

const obs = {
  feedActive: true,
  controlsReady: true,
  cameraApiAvailable: true,
  proLocked: false,
  torchAvailable: true,
  wbAvailable: true,
  wbLockAvailable: true,
  micAvailable: false,
  zoomValue: 1.2,
  cameraCount: 2
};
assert.equal(ctx.canSendCommand("zoom_in", obs), true);
assert.equal(ctx.canSendCommand("flash", obs), true);
assert.equal(ctx.canSendCommand("switch_camera", obs), true);
assert.equal(ctx.canSendCommand("exposure_lock", obs), true);
assert.equal(ctx.canSendCommand("wb_lock", obs), true);
assert.equal(ctx.canSendCommand("wb_auto", obs), true);
assert.equal(ctx.canSendCommand("zoom_reset", obs), true);
assert.equal(ctx.canSendCommand("mic_mute", obs), false, "mic_mute disabled when phone reports audioMute < 0");
assert.equal(ctx.canSendCommand("zoom_in", { ...obs, controlsReady: false }), true, "HTTP zoom does not need FIFO");
assert.equal(ctx.canSendCommand("hflip", { ...obs, controlsReady: false }), false, "hflip still needs FIFO");
assert.equal(ctx.canSendCommand("flash", { ...obs, torchAvailable: false }), false, "no torch on front camera");
assert.equal(ctx.canSendCommand("switch_camera", { ...obs, cameraCount: 1 }), false);
assert.equal(ctx.canSendCommand("wb_lock", { ...obs, wbLockAvailable: false }), false);

const obsProLocked = { ...obs, proLocked: true };
for (const name of ["zoom_in", "zoom_out", "autofocus", "flash", "switch_camera", "wb_auto"]) {
  assert.equal(ctx.canSendCommand(name, obsProLocked), false, `${name} disabled under proLocked`);
}
assert.equal(ctx.canSendCommand("hflip", obsProLocked), true, "local hflip works even under proLocked");

console.log("StatusModel.js tests OK");
