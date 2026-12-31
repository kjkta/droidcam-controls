import QtQuick
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "StatusModel.js" as Model

BarWidget {
  id: root
  moduleName: "io.github.kjkta.droidcam"
  // Adapt to horizontal and vertical (left/right edge) bars; PopupCard also
  // positions itself from bar.position and bar.barSize.
  implicitWidth: vertical ? barSize : button.implicitWidth
  implicitHeight: vertical ? button.implicitHeight : barSize

  readonly property string ctlPath: Model.urlToPath(Qt.resolvedUrl("bin/droidcam-ctl"))

  // Settings surfaced via manifest.json barWidget.schema (synced to droidcam-ctl).
  readonly property string cfgMode: String(setting("mode", "adb"))
  readonly property string cfgHost: String(setting("host", ""))
  readonly property int cfgPort: Math.max(1, Math.min(65535, Number(setting("port", 4747)) || 4747))
  readonly property string cfgSerial: String(setting("serial", ""))
  readonly property string cfgResolution: String(setting("resolution", "1920x1080"))
  readonly property bool cfgAudio: Boolean(setting("audio", false))
  readonly property bool cfgHflip: Boolean(setting("hflip", false))
  readonly property bool cfgVflip: Boolean(setting("vflip", false))
  readonly property string cfgVideoDevice: String(setting("videoDevice", "/dev/video0"))
  readonly property string cfgServiceName: String(setting("serviceName", "droidcam.service"))
  readonly property bool cfgAutoRecover: Boolean(setting("autoRecover", true))
  readonly property string cfgSignature: JSON.stringify({
    mode: cfgMode,
    host: cfgHost,
    port: cfgPort,
    serial: cfgSerial,
    resolution: cfgResolution,
    audio: cfgAudio,
    hflip: cfgHflip,
    vflip: cfgVflip,
    videoDevice: cfgVideoDevice,
    serviceName: cfgServiceName,
    autoRecover: cfgAutoRecover
  })

  // Primary status state (also settable via `omarchy agent look plugin --set`).
  property bool popupOpen: false
  property bool autoRefresh: true
  property string overall: "off"
  property string serviceActiveState: "inactive"
  property string serviceSubState: "dead"
  property int mainPid: 0
  property bool adbAvailable: true
  property string adbState: "daemon_stopped"
  property string listenPeer: ""
  property bool lsusbSeen: false
  property string phoneModel: ""
  property bool tunnelForwarded: false
  property bool feedActive: false
  property bool feedMeasuring: false
  property bool controlsReady: false
  property real bytesPerSec: 0
  property bool videoDeviceOpen: false
  property bool videoExists: true
  property string videoDevice: "/dev/video0"
  property string videoFormat: ""
  property var videoConsumers: []
  property string lastError: ""
  property string cmdFeedback: ""
  property bool busy: false
  property bool pendingStartAdb: false

  // Live phone camera state (populated from status JSON `camera` and local flip state).
  property bool cameraApiAvailable: false
  property bool proLocked: false
  property real zoomValue: -1
  property real zoomMin: 1
  property real zoomMax: 1
  property bool torchAvailable: false
  property bool torchOn: false
  property bool aeLock: false
  property bool wbLock: false
  property bool wbLockAvailable: false
  property int wbMode: -1
  property bool wbAvailable: false
  property bool micAvailable: false
  property bool audioMute: false
  property int activeCamera: 0
  property string cameraName: ""
  property int cameraCount: 0
  property int batteryLevel: -1
  property bool batteryCharging: false
  property bool localHflip: false
  property bool localVflip: false

  property string _lastSyncedCfg: ""
  property string _statusBuf: ""
  property string _cmdErrBuf: ""
  property var _cmdQueue: []
  property string _lastCmdName: ""

  readonly property bool serviceOn: Model.isServiceBusy(serviceActiveState) || overall === "live" || overall === "starting" || overall === "no_feed"
  readonly property bool shouldPoll: autoRefresh && (popupOpen || Model.isServiceBusy(serviceActiveState))
  readonly property bool liveControlsEnabled: feedActive && controlsReady
  readonly property bool httpControlsEnabled: feedActive && cameraApiAvailable && !proLocked

  readonly property string zoomLabel: {
    if (zoomValue < 0) return ""
    var rounded = Math.round(zoomValue * 100) / 100
    return String(rounded) + "×"
  }

  readonly property string batterySuffix: {
    if (batteryLevel < 0 || !feedActive) return ""
    return " · " + String(batteryLevel) + "%" + (batteryCharging ? " ⚡" : "")
  }

  readonly property color stateColor: {
    if (overall === "live") return Commons.Color.accent
    if (overall === "error") return bar ? bar.urgent : Commons.Color.urgent
    if (overall === "starting" || overall === "no_feed") return Commons.Color.warning
    return bar ? bar.barForeground : Commons.Color.foreground
  }

  readonly property string liveStatusText: {
    if (cfgMode === "ip") return strings.t("status.liveIp")
    if (cfgMode === "listen") return strings.t("status.liveListen")
    if (cfgMode === "ios") return strings.t("status.liveIos")
    return strings.t("status.live")
  }

  readonly property string statusLabel: {
    switch (overall) {
      case "live": return liveStatusText
      case "starting": return strings.t("status.starting")
      case "no_feed": return strings.t("status.no_feed")
      case "error": return strings.t("status.error")
      default: return strings.t("status.off")
    }
  }

  readonly property string rateLabel: Model.formatRate(bytesPerSec, Commons.I18n.formatNumber)

  readonly property string phoneLabel: {
    if (cfgMode === "ip") {
      return cfgHost
        ? strings.t("target.ip").arg(Model.sanitizePlainText(cfgHost, 48)).arg(String(cfgPort))
        : strings.t("target.ipMissing")
    }
    if (cfgMode === "listen") {
      if (listenPeer) {
        return strings.t("target.listenPeer").arg(Model.sanitizePlainText(listenPeer, 48)).arg(String(cfgPort))
      }
      return strings.t("target.listen").arg(String(cfgPort))
    }
    if (cfgMode === "ios") return strings.t("target.ios").arg(String(cfgPort))

    if (!adbAvailable || adbState === "missing") return strings.t("phone.adbMissing")
    if (adbState === "device") {
      if (phoneModel) return strings.t("phone.connected").arg(Model.sanitizePlainText(phoneModel, 48))
      return strings.t("phone.connectedGeneric")
    }
    if (adbState === "unauthorized") return strings.t("phone.unauthorized")
    if (adbState === "offline") return strings.t("phone.offline")
    if (adbState === "daemon_stopped" && lsusbSeen) return strings.t("phone.daemonStopped")
    if (adbState === "error") return strings.t("phone.error")
    if (lsusbSeen) return strings.t("phone.waitingAdb")
    return strings.t("phone.unplugged")
  }

  readonly property string feedLabel: {
    if (feedActive) return strings.t("feed.live").arg(rateLabel)
    if (feedMeasuring && serviceOn) return strings.t("feed.measuring")
    if (serviceOn) return strings.t("feed.stalled")
    return strings.t("feed.stopped")
  }

  readonly property string deviceLabel: {
    var dev = Model.sanitizePlainText(videoDevice || cfgVideoDevice || "/dev/video0", 32)
    if (!videoExists) return strings.t("device.missing").arg(dev)
    var list = Array.isArray(videoConsumers) ? videoConsumers : []
    if (list.length > 0) {
      var names = list.map(function(n) { return Model.sanitizePlainText(n, 24) }).join(", ")
      if (list.length === 1) return strings.tn("device.inUse", 1).arg(names)
      return strings.tn("device.inUse", list.length).arg(Commons.I18n.formatNumber(list.length)).arg(names)
    }
    return serviceOn ? strings.t("device.ready").arg(dev) : strings.t("device.idle").arg(dev)
  }

  readonly property string bannerText: {
    if (cmdFeedback) return Model.sanitizePlainText(cmdFeedback, 160)
    if (!feedActive) return Model.sanitizePlainText(lastError, 160)
    return ""
  }

  readonly property string tooltipTextValue: {
    if (overall === "live") return Model.sanitizePlainText(strings.t("tooltip.liveRate").arg(liveStatusText).arg(rateLabel), 120)
    if (overall === "error" && bannerText) return Model.sanitizePlainText(strings.t("tooltip.error").arg(bannerText), 140)
    return Model.sanitizePlainText(strings.t("tooltip.state").arg(statusLabel), 120)
  }

  Translations {
    id: strings
    directory: Qt.resolvedUrl("i18n")
  }

  function close() {
    popupOpen = false
  }

  function syncConfig() {
    if (!autoRefresh) return
    if (cfgSignature === _lastSyncedCfg) return
    if (cfgProc.running) return
    _lastSyncedCfg = cfgSignature
    cfgProc.command = ["python3", root.ctlPath, "configure", cfgSignature]
    cfgProc.running = true
  }

  function applyStatus(data) {
    if (!data) return
    var svc = data.service || {}
    var usb = data.usb || {}
    var feed = data.feed || {}
    var vid = data.video || {}

    root.overall = Model.sanitizePlainText(data.overall || "off", 24)
    root.serviceActiveState = Model.sanitizePlainText(svc.activeState || "unknown", 24)
    root.serviceSubState = Model.sanitizePlainText(svc.subState || "unknown", 24)
    root.mainPid = Math.max(0, Number(svc.mainPid) || 0)

    root.adbAvailable = usb.adbAvailable !== false
    root.adbState = Model.sanitizePlainText(usb.adbState || "none", 24)
    root.lsusbSeen = Boolean(usb.lsusbSeen)
    root.phoneModel = Model.sanitizePlainText(usb.model || "", 48)
    root.listenPeer = Model.sanitizePlainText(usb.listenPeer || "", 48)
    root.tunnelForwarded = Boolean(usb.tunnelForwarded)

    root.feedActive = Boolean(feed.active)
    root.feedMeasuring = Boolean(feed.measuring)
    root.controlsReady = Boolean(feed.controlsReady)
    root.bytesPerSec = Math.max(0, Number(feed.bytesPerSec) || 0)
    root.videoDeviceOpen = Boolean(feed.videoDeviceOpen)

    root.videoExists = vid.exists !== false
    root.videoDevice = Model.sanitizePlainText(vid.device || cfgVideoDevice || "/dev/video0", 32)
    root.videoFormat = Model.sanitizePlainText(vid.format || "", 48)
    root.videoConsumers = Array.isArray(vid.consumers) ? vid.consumers.slice(0, 6) : []

    var cam = data.camera || {}
    root.cameraApiAvailable = Boolean(cam.apiAvailable)
    root.proLocked = Boolean(cam.proLocked)
    root.zoomValue = Number(cam.zoomValue !== undefined ? cam.zoomValue : -1)
    if (!isFinite(root.zoomValue)) root.zoomValue = -1
    root.zoomMin = Number(cam.zoomMin) || 1
    root.zoomMax = Number(cam.zoomMax) || 1
    root.torchAvailable = Boolean(cam.torchAvailable)
    root.torchOn = Boolean(cam.ledOn)
    root.aeLock = Boolean(cam.aeLock)
    root.wbLock = Boolean(cam.wbLock)
    root.wbLockAvailable = Boolean(cam.wbLockAvailable)
    root.wbMode = Math.round(Number(cam.wbMode !== undefined ? cam.wbMode : -1))
    if (!isFinite(root.wbMode)) root.wbMode = -1
    root.wbAvailable = Boolean(cam.wbAvailable)
    root.micAvailable = Boolean(cam.micAvailable)
    root.audioMute = Boolean(cam.audioMute)
    root.activeCamera = Math.max(0, Math.round(Number(cam.activeCamera) || 0))
    root.cameraName = Model.sanitizePlainText(cam.cameraName || "", 32)
    root.cameraCount = Math.max(0, Math.round(Number(cam.cameraCount) || 0))
    root.batteryLevel = Math.round(Number(cam.battery !== undefined ? cam.battery : -1))
    if (!isFinite(root.batteryLevel) || root.batteryLevel < 0 || root.batteryLevel > 100) root.batteryLevel = -1
    root.batteryCharging = Boolean(cam.batteryCharging)
    root.localHflip = Boolean(feed.hflip)
    root.localVflip = Boolean(feed.vflip)

    root.lastError = Model.sanitizePlainText(data.lastError || "", 160)
  }

  function refresh(startAdb) {
    if (!root.autoRefresh) return
    if (statusProc.running) {
      if (startAdb) root.pendingStartAdb = true
      return
    }
    root._statusBuf = ""
    statusProc.command = startAdb
      ? ["python3", root.ctlPath, "status", "--start-adb"]
      : ["python3", root.ctlPath, "status"]
    statusProc.running = true
  }

  function runAction(action) {
    if (action === "preview") {
      previewProc.running = false
      previewProc.command = ["python3", root.ctlPath, "preview"]
      previewProc.running = true
      return
    }
    if (actionProc.running) return
    root.busy = true
    root.cmdFeedback = ""
    if (action === "start" || action === "restart") {
      root.overall = "starting"
      // Ensure latest widget settings are persisted right before start/restart
      root._lastSyncedCfg = cfgSignature
      actionProc.command = ["python3", root.ctlPath, action]
      syncThenAction.pendingAction = action
      cfgProc.command = ["python3", root.ctlPath, "configure", cfgSignature]
      cfgProc.running = true
      return
    } else if (action === "stop") {
      root.overall = "off"
      root.listenPeer = ""
      root.feedActive = false
      root.controlsReady = false
      root.cameraApiAvailable = false
      root.localHflip = cfgHflip
      root.localVflip = cfgVflip
      root.bytesPerSec = 0
    }
    actionProc.command = ["python3", root.ctlPath, action]
    actionProc.running = true
  }

  function commandState() {
    return {
      feedActive: root.feedActive,
      controlsReady: root.controlsReady,
      cameraApiAvailable: root.cameraApiAvailable,
      proLocked: root.proLocked,
      torchAvailable: root.torchAvailable,
      wbAvailable: root.wbAvailable,
      wbLockAvailable: root.wbLockAvailable,
      micAvailable: root.micAvailable,
      zoomValue: root.zoomValue,
      cameraCount: root.cameraCount
    }
  }

  function canSend(name) {
    return Model.canSendCommand(name, commandState())
  }

  function sendCameraCmd(name) {
    if (!Model.canSendCommand(name, commandState())) return
    var q = root._cmdQueue.slice()
    if (q.length >= 12) return
    q.push(String(name))
    root._cmdQueue = q
    pumpCmdQueue()
  }

  function pumpCmdQueue() {
    if (cmdProc.running || root._cmdQueue.length === 0) return
    var q = root._cmdQueue.slice()
    var next = q.shift()
    root._cmdQueue = q
    root._lastCmdName = next
    root._cmdErrBuf = ""
    root.cmdFeedback = ""
    cmdProc.command = ["python3", root.ctlPath, "cmd", next]
    cmdProc.running = true
  }

  function toggleService() {
    runAction(root.serviceOn ? "stop" : "start")
  }

  Component.onCompleted: {
    startupTimer.restart()
  }

  onCfgSignatureChanged: {
    if (startupTimer.running) return
    syncConfig()
  }

  onPopupOpenChanged: {
    if (popupOpen) {
      syncConfig()
      refresh(true)
    }
  }

  Item {
    id: syncThenAction
    property string pendingAction: ""
  }

  Process {
    id: cfgProc
    onExited: function() {
      if (syncThenAction.pendingAction) {
        var next = syncThenAction.pendingAction
        syncThenAction.pendingAction = ""
        actionProc.command = ["python3", root.ctlPath, next]
        actionProc.running = true
      } else if (root.cfgSignature !== root._lastSyncedCfg) {
        root.syncConfig()
      }
    }
  }

  Process {
    id: statusProc
    stdout: SplitParser {
      onRead: function(line) {
        root._statusBuf += line + "\n"
      }
    }
    onExited: function(exitCode) {
      if (root.autoRefresh && exitCode === 0) {
        var parsed = Model.parseStatusJson(root._statusBuf)
        if (parsed) root.applyStatus(parsed)
      }
      root._statusBuf = ""
      if (root.pendingStartAdb) {
        root.pendingStartAdb = false
        root.refresh(true)
      }
    }
  }

  Process {
    id: actionProc
    onExited: function() {
      root.busy = false
      followUpTimer.restart()
    }
  }

  Process {
    id: cmdProc
    stderr: SplitParser {
      onRead: function(line) {
        root._cmdErrBuf += line + " "
      }
    }
    onExited: function(exitCode) {
      if (exitCode !== 0 && root._cmdErrBuf.trim() !== "") {
        root.cmdFeedback = Model.sanitizePlainText(root._cmdErrBuf.replace(/^Error:\s*/i, ""), 160)
        feedbackClearTimer.restart()
      }
      root._cmdErrBuf = ""
      cmdDrainTimer.restart()
    }
  }

  Process {
    id: previewProc
  }

  Timer {
    id: startupTimer
    interval: 100
    repeat: false
    onTriggered: {
      if (!root.autoRefresh) return
      root.syncConfig()
      root.refresh(false)
    }
  }

  Timer {
    id: followUpTimer
    interval: 450
    repeat: false
    onTriggered: root.refresh(true)
  }

  Timer {
    id: feedbackClearTimer
    interval: 4500
    repeat: false
    onTriggered: root.cmdFeedback = ""
  }

  Timer {
    id: cmdDrainTimer
    interval: 40
    repeat: false
    onTriggered: {
      root.pumpCmdQueue()
      if (!cmdProc.running && root._cmdQueue.length === 0) {
        cmdRefreshTimer.restart()
        if (root._lastCmdName === "switch_camera") switchRefreshTimer.restart()
      }
    }
  }

  Timer {
    id: cmdRefreshTimer
    interval: 350
    repeat: false
    onTriggered: root.refresh(false)
  }

  Timer {
    id: switchRefreshTimer
    interval: 1500
    repeat: false
    onTriggered: root.refresh(false)
  }

  Timer {
    id: pollTimer
    interval: (root.overall === "starting" || root.feedMeasuring) ? 1000 : 2000
    repeat: true
    running: root.shouldPoll
    onTriggered: root.refresh(false)
  }

  WidgetButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    text: Model.overallGlyph(root.overall)
    foreground: root.stateColor
    dimmed: root.overall === "off"
    tooltipText: root.tooltipTextValue
    onPressed: function(mouseButton) {
      if (mouseButton === Qt.RightButton) root.toggleService()
      else if (mouseButton === Qt.MiddleButton) root.runAction("restart")
      else root.popupOpen = !root.popupOpen
    }
  }

  PopupCard {
    id: popup
    anchorItem: root
    bar: root.bar
    owner: root
    open: root.popupOpen
    contentWidth: popup.fittedContentWidth(Style.space(324))
    contentHeight: popup.fittedContentHeight(column.implicitHeight)

    Column {
      id: column
      width: parent.width
      spacing: Style.space(10)

      // Header with title, live status, and power toggle
      Item {
        width: parent.width
        height: Math.max(titleCol.implicitHeight, powerSwitch.implicitHeight)

        Column {
          id: titleCol
          anchors.left: parent.left
          anchors.right: powerSwitch.left
          anchors.rightMargin: Style.space(10)
          anchors.verticalCenter: parent.verticalCenter
          spacing: Style.space(2)

          PlainText {
            width: parent.width
            text: strings.t("title")
            font.pixelSize: Style.font.subtitle
            font.bold: true
          }

          Row {
            spacing: Style.space(6)

            Rectangle {
              width: Style.space(8)
              height: Style.space(8)
              radius: width / 2
              anchors.verticalCenter: parent.verticalCenter
              color: root.overall === "live"
                ? Commons.Color.accent
                : (root.overall === "error"
                  ? Commons.Color.urgent
                  : (root.overall === "starting" || root.overall === "no_feed"
                    ? Commons.Color.warning
                    : Commons.Color.muted))

              Behavior on color { ColorAnimation { duration: Style.duration(160) } }
            }

            PlainText {
              text: root.statusLabel
              font.pixelSize: Style.font.bodySmall
              color: root.overall === "off"
                ? Qt.darker(Commons.Color.popups.text, 1.35)
                : root.stateColor
            }
          }
        }

        ToggleSwitch {
          id: powerSwitch
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          checked: root.serviceOn
          busy: root.busy
          foreground: Commons.Color.popups.text
          accent: Commons.Color.accent
          onToggled: root.toggleService()
        }
      }

      PanelSeparator {
        foreground: Commons.Color.popups.text
      }

      // Pipeline status rows
      Column {
        width: parent.width
        spacing: Style.space(7)

        StatusRow {
          width: parent.width
          label: root.cfgMode === "adb" ? strings.t("row.phone") : strings.t("row.target")
          value: root.phoneLabel + root.batterySuffix
          tone: {
            if (root.cfgMode === "ip") return root.cfgHost ? (root.feedActive ? "good" : "muted") : "bad"
            if (root.cfgMode !== "adb") return root.feedActive ? "good" : "muted"
            if (root.adbState === "device") return "good"
            if (root.adbState === "unauthorized" || root.adbState === "offline" || !root.adbAvailable) return "bad"
            return root.lsusbSeen ? "warn" : "muted"
          }
        }

        StatusRow {
          width: parent.width
          visible: root.cfgMode === "adb"
          label: strings.t("row.tunnel")
          value: root.tunnelForwarded
            ? strings.t("tunnel.active").arg(String(root.cfgPort))
            : strings.t("tunnel.inactive")
          tone: root.tunnelForwarded ? "good" : (root.serviceOn ? "warn" : "muted")
        }

        StatusRow {
          width: parent.width
          label: strings.t("row.feed")
          value: root.feedLabel
          tone: root.feedActive ? "good" : (root.serviceOn ? "warn" : "muted")
        }

        StatusRow {
          width: parent.width
          label: strings.t("row.device")
          value: root.deviceLabel
          tone: !root.videoExists ? "bad" : (root.serviceOn ? "good" : "muted")
        }
      }

      PanelSeparator {
        foreground: Commons.Color.popups.text
      }

      // Live camera controls: HTTP API on DroidCam OBS, stdin FIFO on classic/local flips
      Column {
        width: parent.width
        spacing: Style.space(6)

        Item {
          width: parent.width
          height: Math.max(ctrlHeader.implicitHeight, ctrlHint.implicitHeight)

          PlainText {
            id: ctrlHeader
            anchors.left: parent.left
            anchors.verticalCenter: parent.verticalCenter
            text: strings.t("row.controls")
            font.pixelSize: Style.font.caption
            color: Qt.darker(Commons.Color.popups.text, 1.35)
          }

          PlainText {
            id: ctrlHint
            readonly property bool isWarn: (root.cameraApiAvailable && root.proLocked)
              || (root.feedActive && !root.controlsReady && !root.httpControlsEnabled)
            visible: text !== ""
            anchors.right: parent.right
            anchors.left: ctrlHeader.right
            anchors.leftMargin: Style.space(8)
            anchors.verticalCenter: parent.verticalCenter
            horizontalAlignment: Text.AlignRight
            text: {
              if (root.cameraApiAvailable && root.proLocked) return strings.t("controls.proLockedHint")
              if (root.feedActive && !root.controlsReady && !root.httpControlsEnabled) return strings.t("controls.restartHint")
              if (root.cameraApiAvailable && root.zoomValue >= 0) return root.zoomLabel
              return ""
            }
            font.pixelSize: Style.font.caption
            color: isWarn ? Commons.Color.warning : Commons.Color.accent
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(6)

          ControlButton {
            width: Math.floor((parent.width - parent.spacing * 2) / 3)
            text: strings.t("controls.zoomOut")
            enabled: root.canSend("zoom_out")
            onClicked: if (enabled) root.sendCameraCmd("zoom_out")
          }

          ControlButton {
            width: Math.floor((parent.width - parent.spacing * 2) / 3)
            text: strings.t("controls.zoomIn")
            enabled: root.canSend("zoom_in")
            onClicked: if (enabled) root.sendCameraCmd("zoom_in")
          }

          ControlButton {
            width: parent.width - Math.floor((parent.width - parent.spacing * 2) / 3) * 2 - parent.spacing * 2
            text: strings.t("controls.autofocus")
            enabled: root.canSend("autofocus")
            onClicked: if (enabled) root.sendCameraCmd("autofocus")
          }
        }

        Row {
          width: parent.width
          spacing: Style.space(6)

          ControlButton {
            width: Math.floor((parent.width - parent.spacing * 2) / 3)
            text: strings.t("controls.flash")
            active: root.cameraApiAvailable && root.torchOn
            enabled: root.canSend("flash")
            tooltipText: (root.cameraApiAvailable && !root.torchAvailable)
              ? strings.t("controls.flashNoTorchTooltip")
              : strings.t("controls.flashTooltip")
            onClicked: if (enabled) root.sendCameraCmd("flash")
          }

          ControlButton {
            width: Math.floor((parent.width - parent.spacing * 2) / 3)
            text: strings.t("controls.hflip")
            active: root.localHflip
            enabled: root.canSend("hflip")
            onClicked: if (enabled) root.sendCameraCmd("hflip")
          }

          ControlButton {
            width: parent.width - Math.floor((parent.width - parent.spacing * 2) / 3) * 2 - parent.spacing * 2
            text: strings.t("controls.vflip")
            active: root.localVflip
            enabled: root.canSend("vflip")
            onClicked: if (enabled) root.sendCameraCmd("vflip")
          }
        }

        // DroidCam OBS HTTP remote controls (shown when the phone exposes its HTTP API)
        Column {
          width: parent.width
          spacing: Style.space(6)
          visible: root.cameraApiAvailable

          Row {
            width: parent.width
            spacing: Style.space(6)

            ControlButton {
              width: Math.floor((parent.width - parent.spacing * 2) / 3)
              text: strings.t("controls.switchCamera")
              enabled: root.canSend("switch_camera")
              onClicked: if (enabled) root.sendCameraCmd("switch_camera")
            }

            ControlButton {
              width: Math.floor((parent.width - parent.spacing * 2) / 3)
              text: strings.t("controls.exposureLock")
              active: root.httpControlsEnabled && root.aeLock
              enabled: root.canSend("exposure_lock")
              onClicked: if (enabled) root.sendCameraCmd("exposure_lock")
            }

            ControlButton {
              width: parent.width - Math.floor((parent.width - parent.spacing * 2) / 3) * 2 - parent.spacing * 2
              text: strings.t("controls.wbLock")
              active: root.httpControlsEnabled && root.wbLock
              enabled: root.canSend("wb_lock")
              onClicked: if (enabled) root.sendCameraCmd("wb_lock")
            }
          }

          Row {
            width: parent.width
            spacing: Style.space(6)

            ControlButton {
              width: Math.floor((parent.width - parent.spacing) / 2)
              text: strings.t("controls.zoomReset")
              enabled: root.canSend("zoom_reset")
              onClicked: if (enabled) root.sendCameraCmd("zoom_reset")
            }

            ControlButton {
              width: parent.width - Math.floor((parent.width - parent.spacing) / 2) - parent.spacing
              text: strings.t("controls.mic")
              active: root.httpControlsEnabled && root.audioMute
              enabled: root.canSend("mic_mute")
              tooltipText: strings.t("controls.micTooltip")
              onClicked: if (enabled) root.sendCameraCmd("mic_mute")
            }
          }

          PlainText {
            width: parent.width
            text: strings.t("controls.wb")
            font.pixelSize: Style.font.caption
            color: Qt.darker(Commons.Color.popups.text, 1.35)
          }

          Row {
            width: parent.width
            spacing: Style.space(4)
            readonly property real chipW: Math.floor((width - spacing * 3) / 4)

            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.auto")
              active: root.httpControlsEnabled && root.wbMode === 0
              enabled: root.canSend("wb_auto")
              onClicked: if (enabled) root.sendCameraCmd("wb_auto")
            }
            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.daylight")
              active: root.httpControlsEnabled && root.wbMode === 5
              enabled: root.canSend("wb_daylight")
              onClicked: if (enabled) root.sendCameraCmd("wb_daylight")
            }
            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.cloudy")
              active: root.httpControlsEnabled && root.wbMode === 6
              enabled: root.canSend("wb_cloudy")
              onClicked: if (enabled) root.sendCameraCmd("wb_cloudy")
            }
            ControlButton {
              width: parent.width - parent.chipW * 3 - parent.spacing * 3
              fontSize: Style.font.caption
              text: strings.t("wb.shade")
              active: root.httpControlsEnabled && root.wbMode === 7
              enabled: root.canSend("wb_shade")
              onClicked: if (enabled) root.sendCameraCmd("wb_shade")
            }
          }

          Row {
            width: parent.width
            spacing: Style.space(4)
            readonly property real chipW: Math.floor((width - spacing * 3) / 4)

            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.incandescent")
              active: root.httpControlsEnabled && root.wbMode === 1
              enabled: root.canSend("wb_incandescent")
              onClicked: if (enabled) root.sendCameraCmd("wb_incandescent")
            }
            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.warmFluorescent")
              active: root.httpControlsEnabled && root.wbMode === 2
              enabled: root.canSend("wb_warm_fluorescent")
              onClicked: if (enabled) root.sendCameraCmd("wb_warm_fluorescent")
            }
            ControlButton {
              width: parent.chipW
              fontSize: Style.font.caption
              text: strings.t("wb.fluorescent")
              active: root.httpControlsEnabled && root.wbMode === 4
              enabled: root.canSend("wb_fluorescent")
              onClicked: if (enabled) root.sendCameraCmd("wb_fluorescent")
            }
            ControlButton {
              width: parent.width - parent.chipW * 3 - parent.spacing * 3
              fontSize: Style.font.caption
              text: strings.t("wb.twilight")
              active: root.httpControlsEnabled && root.wbMode === 3
              enabled: root.canSend("wb_twilight")
              onClicked: if (enabled) root.sendCameraCmd("wb_twilight")
            }
          }
        }

        PlainText {
          width: parent.width
          visible: root.feedActive && !root.cameraApiAvailable
          text: strings.t("controls.httpOnlyHint")
          font.pixelSize: Style.font.caption
          color: Qt.darker(Commons.Color.popups.text, 1.35)
          wrapMode: Text.Wrap
        }
      }

      // Optional error / command feedback banner
      Rectangle {
        width: parent.width
        visible: root.bannerText !== ""
        implicitHeight: errorText.implicitHeight + Style.space(12)
        height: implicitHeight
        radius: Math.max(0, Style.cornerRadius)
        color: Qt.rgba(Commons.Color.urgent.r, Commons.Color.urgent.g, Commons.Color.urgent.b, 0.14)
        border.width: 1
        border.color: Qt.rgba(Commons.Color.urgent.r, Commons.Color.urgent.g, Commons.Color.urgent.b, 0.45)

        PlainText {
          id: errorText
          anchors.left: parent.left
          anchors.right: parent.right
          anchors.verticalCenter: parent.verticalCenter
          anchors.margins: Style.space(8)
          text: root.bannerText
          color: Commons.Color.urgent
          font.pixelSize: Style.font.bodySmall
          wrapMode: Text.Wrap
          elide: Text.ElideNone
        }
      }

      PanelSeparator {
        foreground: Commons.Color.popups.text
      }

      // Quick actions
      Row {
        width: parent.width
        spacing: Style.space(6)

        Button {
          width: Math.floor((parent.width - parent.spacing * 2) / 3)
          bordered: true
          foreground: Commons.Color.popups.text
          accent: Commons.Color.accent
          text: strings.t("action.restart")
          enabled: !root.busy
          opacity: enabled ? 1.0 : 0.45
          onClicked: if (enabled) root.runAction("restart")
        }

        Button {
          width: Math.floor((parent.width - parent.spacing * 2) / 3)
          bordered: true
          foreground: Commons.Color.popups.text
          accent: Commons.Color.accent
          text: strings.t("action.refresh")
          onClicked: root.refresh(true)
        }

        Button {
          width: parent.width - Math.floor((parent.width - parent.spacing * 2) / 3) * 2 - parent.spacing * 2
          bordered: true
          foreground: Commons.Color.popups.text
          accent: Commons.Color.accent
          text: strings.t("action.preview")
          enabled: root.videoExists && root.feedActive
          opacity: enabled ? 1.0 : 0.45
          onClicked: if (enabled) root.runAction("preview")
        }
      }

      PlainText {
        width: parent.width
        text: strings.t("hint.click")
        font.pixelSize: Style.font.caption
        color: Qt.darker(Commons.Color.popups.text, 1.45)
        horizontalAlignment: Text.AlignHCenter
        wrapMode: Text.Wrap
      }
    }
  }

  component ControlButton: Button {
    bordered: true
    foreground: Commons.Color.popups.text
    accent: Commons.Color.accent
    fontSize: Style.font.bodySmall
    verticalPadding: Math.max(4, Style.spacing.controlPaddingY - 2)
    opacity: enabled ? 1.0 : 0.45
  }

  component StatusRow: Item {
    property string label: ""
    property string value: ""
    property string tone: "muted"

    implicitHeight: Math.max(rowLabel.implicitHeight, rowValue.implicitHeight)

    readonly property color toneColor: {
      if (tone === "good") return Commons.Color.accent
      if (tone === "bad") return Commons.Color.urgent
      if (tone === "warn") return Commons.Color.warning
      return Qt.darker(Commons.Color.popups.text, 1.35)
    }

    PlainText {
      id: rowLabel
      anchors.left: parent.left
      anchors.verticalCenter: parent.verticalCenter
      text: parent.label
      font.pixelSize: Style.font.bodySmall
      color: Qt.darker(Commons.Color.popups.text, 1.35)
    }

    PlainText {
      id: rowValue
      anchors.right: parent.right
      anchors.left: rowLabel.right
      anchors.leftMargin: Style.space(10)
      anchors.verticalCenter: parent.verticalCenter
      horizontalAlignment: Text.AlignRight
      text: parent.value
      font.pixelSize: Style.font.bodySmall
      color: parent.toneColor
    }
  }
}
