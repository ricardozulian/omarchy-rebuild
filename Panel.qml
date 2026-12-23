import QtQuick
import QtQuick.Controls
import qs.Commons
import qs.Commons as Commons
import qs.Ui

Panel {
  id: root

  moduleName: "ricardo.rebuild"
  ipcTarget: "ricardo.rebuild"

  Commons.Translations { id: strings; directory: Qt.resolvedUrl("i18n") }

  readonly property color foreground: Commons.Color.popups.text
  readonly property color accent: Commons.Color.accent
  readonly property color dim: Qt.darker(foreground, 1.55)
  readonly property color dimmer: Qt.darker(foreground, 2.2)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  readonly property int barContentWidth: Style.bar.iconFont
  readonly property int barSlot: barContentWidth + Style.space(10)
  readonly property real openPanelIndicatorWidth: barContentWidth
  readonly property real openPanelIndicatorHeight: barContentWidth
  implicitWidth: bar && bar.vertical ? (bar ? bar.barSize : Style.bar.sizeHorizontal) : barSlot
  implicitHeight: bar && bar.vertical ? barSlot : (bar ? bar.barSize : Style.bar.sizeHorizontal)

  readonly property string tooltip: {
    if (RebuildStore.scanning && !RebuildStore.loaded)
      return strings.t("tooltip.scanning")
    if (RebuildStore.extraCount <= 0)
      return strings.t("tooltip.empty")
    return strings.t("tooltip.ready").arg(Commons.I18n.formatNumber(RebuildStore.extraCount))
  }

  onOpenedChanged: {
    if (opened)
      RebuildStore.scan()
  }

  BarIconButton {
    id: button
    anchors.fill: parent
    bar: root.bar
    slotSize: root.barSlot
    tooltipText: RebuildStore.plain(root.tooltip)
    hasVisualContent: true

    Item {
      anchors.fill: parent
      Text {
        anchors.centerIn: parent
        text: RebuildStore.iconWrench
        textFormat: Text.PlainText
        font.family: root.fontFamily
        font.pixelSize: Style.bar.iconFont
        renderType: Text.NativeRendering
        color: RebuildStore.extraCount > 0 ? barForeground : Qt.darker(barForeground, 1.9)
      }
    }

    onPressed: function(buttonCode) {
      if (buttonCode === Qt.RightButton) RebuildStore.scan()
      else root.toggle()
    }
  }

  KeyboardPanel {
    id: panel
    anchorItem: button
    owner: root
    bar: root.bar
    open: root.opened
    focusTarget: keyCatcher

    readonly property int desiredWidth: Style.space(360)
    contentWidth: Math.min(desiredWidth,
                           panel.availableCardWidth > 0 ? panel.availableCardWidth : desiredWidth)
    contentHeight: panel.fittedContentHeight(mainColumn.implicitHeight, Style.space(520))

    PanelKeyCatcher {
      id: keyCatcher
      anchors.fill: parent
      onCloseRequested: root.close()
      onTabRequested: function(direction) { root.switchPanel(direction) }
    }

    Flickable {
      id: mainScroll
      anchors.fill: parent
      contentWidth: width
      contentHeight: mainColumn.implicitHeight
      clip: true
      boundsBehavior: Flickable.StopAtBounds
      flickableDirection: Flickable.VerticalFlick
      interactive: contentHeight > height
      ScrollBar.vertical: ScrollBar { policy: ScrollBar.AsNeeded }

      Column {
        id: mainColumn
        width: mainScroll.width
        spacing: 0

        Text {
          width: parent.width
          bottomPadding: Style.space(4)
          text: strings.t("panel.title")
          textFormat: Text.PlainText
          color: root.dim
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Text {
          width: parent.width
          bottomPadding: Style.space(8)
          text: RebuildStore.extraCount > 0
                ? strings.tn("panel.caption", RebuildStore.extraCount).arg(
                    Commons.I18n.formatNumber(RebuildStore.extraCount))
                : strings.t("panel.empty")
          textFormat: Text.PlainText
          wrapMode: Text.WordWrap
          color: root.dimmer
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Text {
          width: parent.width
          visible: RebuildStore.channel !== ""
          bottomPadding: visible ? Style.space(4) : 0
          text: strings.t("panel.channel").arg(RebuildStore.channel)
          textFormat: Text.PlainText
          color: root.dimmer
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Text {
          width: parent.width
          visible: RebuildStore.timerEnabled && RebuildStore.schedule !== ""
          bottomPadding: visible ? Style.space(8) : 0
          text: strings.t("panel.schedule").arg(RebuildStore.schedule)
          textFormat: Text.PlainText
          color: root.dimmer
          font.family: root.fontFamily
          font.pixelSize: Style.font.caption
        }

        Column {
          width: parent.width
          spacing: Style.space(6)
          bottomPadding: Style.space(8)
          visible: RebuildStore.extras.length > 0

          Repeater {
            model: RebuildStore.extras

            Column {
              width: parent.width
              spacing: Style.space(1)

              Text {
                width: parent.width
                text: String(modelData.label || "")
                textFormat: Text.PlainText
                elide: Text.ElideRight
                color: root.foreground
                font.family: root.fontFamily
                font.pixelSize: Style.font.body
              }

              Text {
                width: parent.width
                visible: String(modelData.detail || "") !== ""
                text: String(modelData.detail || "")
                textFormat: Text.PlainText
                wrapMode: Text.WordWrap
                color: root.dimmer
                font.family: root.fontFamily
                font.pixelSize: Style.font.caption
              }
            }
          }
        }

        PanelSeparator { width: parent.width; foreground: root.foreground }

        MenuRow {
          width: parent.width
          label: RebuildStore.copiedState === "copied"
                 ? strings.t("action.copied") : strings.t("action.copy")
          foreground: root.foreground
          fontFamily: root.fontFamily
          onClicked: RebuildStore.copyScript()
        }

        MenuRow {
          width: parent.width
          label: RebuildStore.exportState === "copied"
                 ? strings.t("action.exported")
                 : (RebuildStore.exportState === "failed"
                    ? strings.t("action.exportFailed")
                    : strings.t("action.export"))
          foreground: RebuildStore.exportState === "failed" ? Commons.Color.urgent : root.foreground
          fontFamily: root.fontFamily
          onClicked: RebuildStore.exportNas()
        }

        MenuRow {
          width: parent.width
          label: strings.t("action.refresh")
          foreground: root.foreground
          fontFamily: root.fontFamily
          onClicked: RebuildStore.scan()
        }

        MenuRow {
          width: parent.width
          label: RebuildStore.timerEnabled
                 ? strings.t("action.disableDailyScan")
                 : strings.t("action.enableDailyScan")
          foreground: root.foreground
          fontFamily: root.fontFamily
          onClicked: {
            if (RebuildStore.timerEnabled)
              RebuildStore.disableDailyScan()
            else
              RebuildStore.enableDailyScan()
          }
        }

        MenuRow {
          width: parent.width
          label: strings.t("action.open")
          foreground: root.foreground
          fontFamily: root.fontFamily
          onClicked: RebuildStore.openFolder()
        }
      }
    }
  }
}
