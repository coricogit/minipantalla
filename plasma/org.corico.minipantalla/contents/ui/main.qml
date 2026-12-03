import QtQuick
import QtQuick.Layouts
import QtQuick.Controls as QQC2
import org.kde.plasma.plasmoid
import org.kde.plasma.core as PlasmaCore
import org.kde.plasma.components as PlasmaComponents
import org.kde.plasma.extras as PlasmaExtras
import org.kde.plasma.plasma5support as P5Support
import org.kde.kirigami as Kirigami

import "../code/strings.js" as S

// Mini pantalla USB AX206 2.1" (2a55:9990) para Plasma 6. Igual que el panel de
// Omarchy: solo lista la carpeta y lanza `minipantalla poner/rotar`; el estado lo
// lee lcdstate.py sin abrir el USB.
PlasmoidItem {
  id: root

  readonly property string backend: String(Qt.resolvedUrl("../code/lcdstate.py")).replace(/^file:\/\//, "")
  readonly property string home: backend.replace(/\/\.local\/share\/.*$/, "")

  property bool connected: false
  property string folder: ""
  property var files: []
  property var ignored: []
  property string current: ""
  property int lcdRotation: 0
  // cover = recorta para llenar el círculo, contain = entero con bordes, stretch = estira a 480×480
  property string fit: "cover"
  readonly property var fits: ["cover", "contain", "stretch"]
  readonly property var fitIcons: ({ cover: "zoom-fit-best", contain: "zoom-original", stretch: "transform-scale" })
  property bool streaming: false
  property bool installed: true
  property string tool: ""

  property bool busy: false
  property string busyKind: ""
  property string busyFile: ""
  property string status: ""
  property bool statusError: false

  Plasmoid.icon: "video-display"
  // Color del punto de estado (igual que la bandeja de Windows)
  readonly property color stateColor: !connected ? Kirigami.Theme.negativeTextColor
    : streaming && current ? Kirigami.Theme.positiveTextColor : Kirigami.Theme.neutralTextColor
  Plasmoid.status: connected ? PlasmaCore.Types.ActiveStatus : PlasmaCore.Types.PassiveStatus
  toolTipMainText: S.t("title")
  toolTipSubText: !connected ? S.t("disconnected")
    : streaming ? (current ? S.t("saved").arg(baseName(current)) : S.t("streaming"))
    : S.t("stopped")

  // ---------- Ejecutar comandos ----------
  property var pending: ({})

  function shq(s) { return "'" + String(s).replace(/'/g, "'\\''") + "'" }

  function exec(cmd, callback) {
    pending[cmd] = callback
    runner.connectSource(cmd)
  }

  P5Support.DataSource {
    id: runner
    engine: "executable"
    connectedSources: []
    onNewData: function(source, data) {
      var cb = root.pending[source]
      delete root.pending[source]
      disconnectSource(source)
      if (cb) cb(data["exit code"], data.stdout || "", data.stderr || "")
    }
  }

  readonly property string stateCmd: "/usr/bin/python3 " + shq(backend) + " state"

  function refresh() {
    if (pending[stateCmd]) return
    exec(stateCmd, function(code, out) { readState(out) })
  }

  function readState(text) {
    try {
      var s = JSON.parse(text)
      connected = !!s.connected
      folder = s.folder || ""
      files = s.files || []
      ignored = s.ignored || []
      current = s.current || ""
      lcdRotation = s.rotation || 0
      if (!(busy && busyKind === "fit")) fit = fits.indexOf(s.fit) >= 0 ? s.fit : "cover"
      streaming = !!s.streaming
      installed = s.installed !== false
      tool = s.tool || ""
    } catch (e) {
      connected = false
    }
  }

  function baseName(path) { return String(path || "").split("/").pop() }

  function errorLine(text) {
    var lines = String(text || "").split(/[\r\n]/).filter(function(l) { return l.trim() !== "" })
    var last = lines.length ? lines[lines.length - 1].trim() : ""
    return last.replace(/^error:\s*/, "").slice(0, 180) || "?"
  }

  function runTool(kind, file, args) {
    if (busy || !installed) return
    busy = true
    busyKind = kind
    busyFile = file
    status = ""
    exec(shq(tool) + " " + args.map(shq).join(" "), function(code, out, err) {
      if (code === 0) {
        status = kind === "save" ? S.t("saved").arg(baseName(file))
          : kind === "rotate" ? S.t("rotated")
          : kind === "fit" ? S.t("fitted") : ""
        statusError = false
      } else {
        status = S.t("failed").arg(errorLine(err || out))
        statusError = true
      }
      busy = false
      busyKind = ""
      refresh()
    })
  }

  // Conserva el encaje elegido al cambiar de archivo (poner sin --fit volvería a "cover").
  function put(path) { if (connected) runTool("save", path, ["poner", path, "--fit", fit]) }
  // Vuelve a poner el archivo actual con otro encaje; el servicio lo cambia en vivo.
  function setFit(f) {
    if (busy || !connected || f === fit || fits.indexOf(f) < 0) return
    if (!current) { status = S.t("fitNoFile"); statusError = true; return }
    fit = f
    runTool("fit", current, ["poner", current, "--fit", f])
  }
  function rotate(r) { if (connected && r !== lcdRotation) runTool("rotate", "", ["rotar", String(r * 90)]) }
  function startService() { runTool("start", "", ["iniciar"]) }
  // Apagar = parar el servicio (la pantalla se apaga); encender = arrancarlo.
  function stopService() { runTool("stop", "", ["parar"]) }

  // Icono del panel con un punto de estado: verde transmitiendo, ámbar parada, rojo sin conectar.
  compactRepresentation: MouseArea {
    hoverEnabled: true
    onClicked: root.expanded = !root.expanded
    Kirigami.Icon {
      anchors.fill: parent
      source: Plasmoid.icon
      active: parent.containsMouse
      opacity: root.connected ? 1 : 0.6
    }
    Rectangle {
      width: Math.max(6, Math.round(parent.width * 0.32))
      height: width
      radius: width / 2
      anchors.right: parent.right
      anchors.bottom: parent.bottom
      color: root.stateColor
      border.width: 1
      border.color: Kirigami.Theme.backgroundColor
    }
  }

  Component.onCompleted: refresh()
  onExpandedChanged: if (root.expanded) {
    if (!busy) status = ""
    refresh()
  }

  // Cerrado: cada 15 s para el icono y el tooltip. Abierto: cada 4 s.
  Timer {
    interval: root.expanded ? 4000 : 15000
    running: !root.busy
    repeat: true
    onTriggered: root.refresh()
  }

  // ---------- Panel ----------
  fullRepresentation: PlasmaExtras.Representation {
    Layout.minimumWidth: Kirigami.Units.gridUnit * 20
    Layout.preferredWidth: Kirigami.Units.gridUnit * 24
    Layout.preferredHeight: Kirigami.Units.gridUnit * 34
    collapseMarginsHint: true

    header: PlasmaExtras.PlasmoidHeading {
      RowLayout {
        anchors.fill: parent
        spacing: Kirigami.Units.largeSpacing

        Kirigami.Icon {
          source: "video-display"
          Layout.preferredWidth: Kirigami.Units.iconSizes.medium
          Layout.preferredHeight: Kirigami.Units.iconSizes.medium
          opacity: root.connected ? 1 : 0.5
        }

        ColumnLayout {
          Layout.fillWidth: true
          spacing: 0
          Kirigami.Heading {
            level: 3
            text: S.t("title")
            Layout.fillWidth: true
            elide: Text.ElideRight
          }
          PlasmaComponents.Label {
            text: !root.connected ? S.t("disconnected")
              : !root.streaming ? S.t("stopped")
              : root.current ? S.t("saved").arg(root.baseName(root.current)) : S.t("nofile")
            color: root.stateColor
            font: Kirigami.Theme.smallFont
            Layout.fillWidth: true
            elide: Text.ElideRight
          }
        }

        PlasmaComponents.Button {
          visible: root.installed && (root.connected || root.streaming)
          text: root.streaming ? S.t("turnOff") : S.t("turnOn")
          icon.name: root.streaming ? "system-shutdown" : "media-playback-start"
          enabled: !root.busy
          onClicked: root.streaming ? root.stopService() : root.startService()
          PlasmaComponents.ToolTip { text: root.streaming ? S.t("turnOffTip") : S.t("turnOnTip") }
        }
      }
    }

    contentItem: ColumnLayout {
      spacing: Kirigami.Units.largeSpacing

      PlasmaComponents.Label {
        visible: !root.installed
        text: S.t("missingCli")
        color: Kirigami.Theme.negativeTextColor
        wrapMode: Text.Wrap
        Layout.fillWidth: true
        Layout.margins: Kirigami.Units.largeSpacing
      }

      // Progreso / resultado
      Kirigami.InlineMessage {
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
        Layout.topMargin: Kirigami.Units.smallSpacing
        visible: root.busy || root.status !== ""
        type: root.statusError ? Kirigami.MessageType.Error
          : root.busy ? Kirigami.MessageType.Information : Kirigami.MessageType.Positive
        text: root.busy
          ? (root.busyKind === "save" ? S.t("saving").arg(root.baseName(root.busyFile))
             : root.busyKind === "rotate" ? S.t("rotating")
             : root.busyKind === "fit" ? S.t("fitting") : "…")
          : root.status
      }

      Kirigami.Heading {
        level: 5
        text: S.t("media")
        Layout.leftMargin: Kirigami.Units.largeSpacing
        opacity: 0.8
      }

      PlasmaComponents.Label {
        visible: root.files.length === 0
        text: S.t("empty").arg(root.folder.replace(root.home, "~"))
        wrapMode: Text.Wrap
        opacity: 0.7
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
      }

      PlasmaComponents.Label {
        visible: root.ignored.length > 0
        text: S.t("ignored").arg(root.ignored.join(", "))
        color: Kirigami.Theme.neutralTextColor
        font: Kirigami.Theme.smallFont
        wrapMode: Text.Wrap
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
      }

      PlasmaComponents.ScrollView {
        id: scroll
        visible: root.files.length > 0
        Layout.fillWidth: true
        Layout.fillHeight: true
        QQC2.ScrollBar.horizontal.policy: QQC2.ScrollBar.AlwaysOff

        GridView {
          id: grid
          model: root.files
          clip: true
          readonly property int columns: 3
          cellWidth: Math.floor(width / columns)
          cellHeight: cellWidth + Kirigami.Units.gridUnit * 1.5
          leftMargin: Kirigami.Units.smallSpacing
          rightMargin: Kirigami.Units.smallSpacing

          delegate: Item {
            id: tile
            required property var modelData
            readonly property bool isCurrent: modelData.path === root.current
            readonly property bool isBusy: root.busy && root.busyFile === modelData.path
            width: grid.cellWidth
            height: grid.cellHeight
            opacity: root.busy && !isBusy ? 0.5 : 1

            Rectangle {
              anchors.fill: parent
              anchors.margins: Kirigami.Units.smallSpacing / 2
              radius: Kirigami.Units.cornerRadius
              color: mouse.containsMouse ? Qt.alpha(Kirigami.Theme.highlightColor, 0.2) : "transparent"
              border.width: tile.isCurrent ? 2 : 1
              border.color: tile.isCurrent ? Kirigami.Theme.highlightColor
                : Qt.alpha(Kirigami.Theme.textColor, 0.15)

              // Miniatura recortada en círculo, como la pantalla
              Item {
                id: thumb
                x: Kirigami.Units.smallSpacing
                y: Kirigami.Units.smallSpacing
                width: parent.width - 2 * Kirigami.Units.smallSpacing
                height: width

                Rectangle {
                  anchors.fill: parent
                  radius: width / 2
                  color: "#111111"
                  border.width: tile.isCurrent ? 3 : 0
                  border.color: Kirigami.Theme.highlightColor
                }

                // Solo para saber la proporción de la imagen (no se dibuja)
                Image {
                  id: probe
                  visible: false
                  source: tile.modelData.thumb ? "file://" + tile.modelData.thumb : ""
                  sourceSize.width: 192
                  asynchronous: true
                }

                Canvas {
                  id: circle
                  anchors.fill: parent
                  anchors.margins: 3
                  property string src: tile.modelData.thumb ? "file://" + tile.modelData.thumb : ""
                  onSrcChanged: { if (src) loadImage(src); requestPaint() }
                  Component.onCompleted: if (src) loadImage(src)
                  onImageLoaded: requestPaint()
                  Connections { target: probe; function onStatusChanged() { circle.requestPaint() } }
                  onPaint: {
                    var c = getContext("2d")
                    c.reset()
                    c.beginPath()
                    c.arc(width / 2, height / 2, width / 2, 0, 2 * Math.PI)
                    c.closePath()
                    c.clip()
                    c.fillStyle = "#222222"
                    c.fill()
                    if (src && isImageLoaded(src) && probe.implicitWidth > 0) {
                      var k = Math.max(width / probe.implicitWidth, height / probe.implicitHeight)
                      var dw = probe.implicitWidth * k, dh = probe.implicitHeight * k
                      c.drawImage(src, (width - dw) / 2, (height - dh) / 2, dw, dh)
                    }
                  }
                }

                // Video: ▶ encima de la miniatura (o el icono mientras se crea)
                Kirigami.Icon {
                  visible: !!tile.modelData.video && !tile.modelData.thumb
                  anchors.centerIn: parent
                  width: Kirigami.Units.iconSizes.large
                  height: width
                  source: "video-x-generic"
                }
                Kirigami.Icon {
                  visible: !!tile.modelData.video && !!tile.modelData.thumb
                  anchors.centerIn: parent
                  width: Kirigami.Units.iconSizes.medium
                  height: width
                  source: "media-playback-start"
                  color: "white"
                  isMask: true
                }

                PlasmaComponents.BusyIndicator {
                  visible: tile.isBusy
                  anchors.centerIn: parent
                }

                Rectangle {
                  visible: tile.isCurrent
                  anchors.horizontalCenter: parent.horizontalCenter
                  anchors.bottom: parent.bottom
                  anchors.bottomMargin: 6
                  width: currentLabel.implicitWidth + 8
                  height: currentLabel.implicitHeight + 2
                  radius: 3
                  color: Kirigami.Theme.highlightColor
                  PlasmaComponents.Label {
                    id: currentLabel
                    anchors.centerIn: parent
                    text: S.t("current")
                    color: Kirigami.Theme.highlightedTextColor
                    font.pixelSize: Kirigami.Theme.smallFont.pixelSize
                    font.bold: true
                  }
                }
              }

              PlasmaComponents.Label {
                anchors.top: thumb.bottom
                anchors.left: parent.left
                anchors.right: parent.right
                anchors.margins: Kirigami.Units.smallSpacing
                anchors.topMargin: 2
                text: tile.modelData.name || ""
                font: Kirigami.Theme.smallFont
                elide: Text.ElideMiddle
                horizontalAlignment: Text.AlignHCenter
              }

              MouseArea {
                id: mouse
                anchors.fill: parent
                hoverEnabled: true
                cursorShape: root.busy || !root.connected ? Qt.ArrowCursor : Qt.PointingHandCursor
                onClicked: root.put(tile.modelData.path)
              }

              PlasmaComponents.ToolTip { text: tile.modelData.name || ""; visible: mouse.containsMouse }
            }
          }
        }
      }

      Item { visible: root.files.length === 0; Layout.fillHeight: true }

      RowLayout {
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        PlasmaComponents.Button {
          text: S.t("openFolder")
          icon.name: "folder-open"
          onClicked: Qt.openUrlExternally("file://" + root.folder)
        }
        PlasmaComponents.Button {
          text: S.t("refresh")
          icon.name: "view-refresh"
          onClicked: root.refresh()
        }
      }

      Kirigami.Separator { Layout.fillWidth: true }

      Kirigami.Heading {
        level: 5
        text: S.t("rotation")
        Layout.leftMargin: Kirigami.Units.largeSpacing
        opacity: 0.8
      }

      RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        Repeater {
          model: [0, 1, 2, 3]
          PlasmaComponents.Button {
            required property int modelData
            Layout.fillWidth: true
            text: (modelData * 90) + "°"
            checkable: true
            checked: root.lcdRotation === modelData
            enabled: root.connected && root.installed && !root.busy
            onClicked: { checked = Qt.binding(function() { return root.lcdRotation === modelData }); root.rotate(modelData) }
          }
        }
      }

      Kirigami.Heading {
        level: 5
        text: S.t("fit")
        Layout.leftMargin: Kirigami.Units.largeSpacing
        opacity: 0.8
      }

      RowLayout {
        Layout.fillWidth: true
        Layout.leftMargin: Kirigami.Units.largeSpacing
        Layout.rightMargin: Kirigami.Units.largeSpacing
        Layout.bottomMargin: Kirigami.Units.largeSpacing
        spacing: Kirigami.Units.smallSpacing

        Repeater {
          model: root.fits
          PlasmaComponents.Button {
            required property string modelData
            Layout.fillWidth: true
            text: S.t("fit." + modelData)
            icon.name: root.fitIcons[modelData]
            checkable: true
            checked: root.fit === modelData
            enabled: root.connected && root.installed && !root.busy && root.current !== ""
            onClicked: { checked = Qt.binding(function() { return root.fit === modelData }); root.setFit(modelData) }
            PlasmaComponents.ToolTip { text: S.t("fitTip." + modelData) }
          }
        }
      }
    }
  }
}
