pragma Singleton

import QtQuick
import Quickshell
import Quickshell.Io

Singleton {
  id: root

  readonly property string cli:
    Qt.resolvedUrl("bin/omarchy-rebuild").toString().replace(/^file:\/\//, "")

  readonly property string iconWrench: "\uf0ad"

  property string fontFamily: ""
  property bool loaded: false
  property bool scanning: false
  property int extraCount: 0
  property string channel: ""
  property string theme: ""
  property string scannedAt: ""
  property string schedule: ""
  property bool timerEnabled: false
  property bool timerBusy: false
  property var items: []
  property var commands: []
  property string copiedState: ""
  property string exportState: ""
  property string exportError: ""

  readonly property var extras: {
    var out = []
    for (var i = 0; i < items.length; i++) {
      var kind = String(items[i].kind || "")
      if (kind === "install" || kind === "package" || kind === "plugin")
        out.push(items[i])
    }
    return out
  }

  function plain(value) {
    return String(value === undefined || value === null ? "" : value).replace(/[<>]/g, "")
  }

  function applyStatus(text) {
    var payload
    try {
      payload = JSON.parse(text)
    } catch (e) {
      root.loaded = true
      root.scanning = false
      return
    }
    root.extraCount = Number(payload.extra_count || 0)
    root.channel = payload.channel ? String(payload.channel) : ""
    root.theme = payload.theme ? String(payload.theme) : ""
    root.scannedAt = payload.scanned_at ? String(payload.scanned_at) : ""
    root.schedule = payload.schedule_display
                    ? String(payload.schedule_display)
                    : (payload.schedule ? String(payload.schedule) : "")
    root.timerEnabled = payload.timer_enabled === true
    root.items = payload.items || []
    root.commands = payload.commands || []
    root.loaded = true
    root.scanning = false
  }

  function refreshStatus() {
    statusProc.running = true
  }

  function scan() {
    root.scanning = true
    scanProc.running = true
  }

  function copyScript() {
    root.copiedState = "busy"
    copyProc.running = true
  }

  function exportNas() {
    root.exportState = "busy"
    root.exportError = ""
    exportProc.running = true
  }

  function openFolder() {
    openProc.running = true
  }

  function enableDailyScan() {
    if (root.timerBusy)
      return
    root.timerBusy = true
    installProc.running = true
  }

  function disableDailyScan() {
    if (root.timerBusy)
      return
    root.timerBusy = true
    uninstallProc.running = true
  }

  Process {
    id: statusProc
    command: [root.cli, "status", "--json"]
    stdout: StdioCollector {
      onStreamFinished: root.applyStatus(text)
    }
  }

  Process {
    id: scanProc
    command: [root.cli, "scan", "--json"]
    stdout: StdioCollector {
      onStreamFinished: root.applyStatus(text)
    }
  }

  Process {
    id: copyProc
    command: [root.cli, "copy"]
    stdout: StdioCollector {
      onStreamFinished: {
        root.copiedState = "copied"
        copiedClear.restart()
      }
    }
  }

  Process {
    id: exportProc
    command: [root.cli, "export"]
    stdout: StdioCollector {
      onStreamFinished: {
        var path = String(text).trim()
        if (path.indexOf("/") === 0) {
          root.exportState = "copied"
          root.exportError = ""
        } else {
          root.exportState = "failed"
          root.exportError = path
        }
        exportClear.restart()
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        if (root.exportState === "busy" && String(text).trim() !== "") {
          root.exportState = "failed"
          root.exportError = String(text).trim()
          exportClear.restart()
        }
      }
    }
  }

  Process {
    id: openProc
    command: [root.cli, "open"]
  }

  Process {
    id: installProc
    command: [root.cli, "install"]
    stdout: StdioCollector {
      onStreamFinished: {
        root.timerBusy = false
        root.refreshStatus()
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        if (root.timerBusy) {
          root.timerBusy = false
          root.refreshStatus()
        }
      }
    }
  }

  Process {
    id: uninstallProc
    command: [root.cli, "uninstall"]
    stdout: StdioCollector {
      onStreamFinished: {
        root.timerBusy = false
        root.refreshStatus()
      }
    }
    stderr: StdioCollector {
      onStreamFinished: {
        if (root.timerBusy) {
          root.timerBusy = false
          root.refreshStatus()
        }
      }
    }
  }

  Timer {
    interval: 60000
    running: true
    repeat: true
    triggeredOnStart: true
    onTriggered: {
      if (!root.scanning)
        root.refreshStatus()
    }
  }

  Timer {
    id: copiedClear
    interval: 2500
    onTriggered: root.copiedState = ""
  }

  Timer {
    id: exportClear
    interval: 3500
    onTriggered: {
      root.exportState = ""
      root.exportError = ""
    }
  }
}
