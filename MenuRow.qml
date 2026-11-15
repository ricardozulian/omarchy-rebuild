import QtQuick
import qs.Commons
import qs.Commons as Commons

Item {
  id: root

  property string label: ""
  property color foreground: Commons.Color.popups.text
  property string fontFamily: Style.font.family
  property bool destructive: false
  property bool hasCursor: false

  signal clicked()

  readonly property bool hot: mouse.containsMouse || root.hasCursor

  implicitHeight: Style.space(26)
  height: implicitHeight

  Rectangle {
    anchors.fill: parent
    anchors.leftMargin: -Style.space(6)
    anchors.rightMargin: -Style.space(6)
    radius: Style.cornerRadius
    color: root.hot
           ? Qt.rgba(root.foreground.r, root.foreground.g, root.foreground.b, 0.08)
           : "transparent"
  }

  Text {
    anchors.left: parent.left
    anchors.right: parent.right
    anchors.verticalCenter: parent.verticalCenter
    text: root.label
    textFormat: Text.PlainText
    elide: Text.ElideRight
    color: root.destructive ? Commons.Color.urgent : root.foreground
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
  }

  MouseArea {
    id: mouse
    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    onClicked: root.clicked()
  }
}
