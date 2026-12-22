import QtQuick
import Quickshell
import Quickshell.Io

// No UI: draws missing icons at start and whenever the app list changes.
Item {
  id: root
  readonly property string script: String(Qt.resolvedUrl("iconify.py")).replace(/^file:\/\//, "")

  Process {
    id: draw
    command: ["/usr/bin/python3", root.script]
    stdout: StdioCollector { onStreamFinished: if (text.trim()) console.log("iconify:", text.trim()) }
    stderr: StdioCollector { onStreamFinished: if (text.trim()) console.warn("iconify:", text.trim()) }
  }
  // Also watch the launcher folders directly, system ones included, so an
  // install or update is seen even when the app list itself looks unchanged.
  Process {
    running: true
    command: ["sh", String(Qt.resolvedUrl("watch.sh")).replace(/^file:\/\//, "")]
    stdout: SplitParser { onRead: settle.restart() }
  }

  // Installs touch many entries at once, so wait for them to settle.
  Timer { id: settle; interval: 5000; running: true; onTriggered: draw.running ? restart() : draw.running = true }
  Connections {
    target: DesktopEntries
    function onApplicationsChanged() { settle.restart() }
  }
}
