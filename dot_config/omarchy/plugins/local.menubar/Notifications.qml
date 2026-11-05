import QtQuick
import Quickshell
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui

// Cloche de notifications : un bouton qui pilote le service natif d'Omarchy.
//
//   clic gauche  remet les dernieres notifications a l'ecran
//   clic droit   Ne pas deranger
//   clic milieu  retire tous les toasts
//
// Depuis la 4.5, `omarchy.notifications` gere seul les piles par expediteur,
// le « ne pas deranger » et l'historique (live/history/quiet.json sous
// ~/.local/state/omarchy/notifications/, 24 h ou 100 entrees). Il n'a pas de
// panneau d'historique : il sait rejouer les dernieres cartes, et c'est ce que
// fait le clic gauche. L'archive de trente jours que tenait l'ancien plugin de
// service local a disparu avec lui : il s'accrochait aux internes de la 4.0.
//
// Le proxy de service remis aux barres (`firstPartyServiceFor`) n'expose que
// `doNotDisturb` et `setDoNotDisturb` : le reste passe par l'IPC du service,
// `omarchy-shell notifications <methode>`. tests/omarchy-notifications-native.test.sh
// echoue si une mise a jour d'Omarchy retire l'une de ces portes.
BarWidget {
  id: root
  moduleName: "local.menubar.notifications"

  // --- Contrat de style ------------------------------------------------------

  readonly property int islandSize: bar && bar.islandSize !== undefined ? bar.islandSize : barSize
  readonly property int islandRadius: bar && bar.islandRadius !== undefined ? bar.islandRadius : Style.cornerRadius
  readonly property int revealDuration: bar && bar.revealDuration !== undefined ? bar.revealDuration : 180

  readonly property color accentColor: bar ? bar.accent : Commons.Color.urgent
  readonly property real accentFillOpacity: bar && bar.accentFillOpacity !== undefined ? bar.accentFillOpacity : 0.18
  // Debordement du halo, pour qu'il epouse les bords de l'ilot au lieu d'en
  // laisser voir un lisere tout autour.
  readonly property int haloInsetX: bar && bar.islandPaddingX !== undefined ? bar.islandPaddingX : 0
  readonly property int haloInsetY: bar && bar.islandPaddingY !== undefined ? bar.islandPaddingY : 0
  readonly property color foregroundColor: bar ? bar.foreground : Commons.Color.foreground
  readonly property color mutedColor: Qt.darker(foregroundColor, 1.4)
  readonly property string fontFamily: bar ? bar.fontFamily : Style.font.family

  // --- Service natif ---------------------------------------------------------

  readonly property var hostShell: bar && bar.shell ? bar.shell : null
  readonly property var service: hostShell && typeof hostShell.firstPartyServiceFor === "function"
    ? hostShell.firstPartyServiceFor("omarchy.notifications")
    : null

  readonly property bool dnd: service ? service.doNotDisturb === true : false

  function toggleDnd() {
    if (service) service.setDoNotDisturb(!dnd)
  }

  function showHistory() {
    if (root.bar) root.bar.run("omarchy-shell notifications showHistory")
  }

  function dismissAll() {
    if (root.bar) root.bar.run("omarchy-shell notifications dismissAll")
  }

  // --- IPC -------------------------------------------------------------------

  // Une barre par ecran, un seul gestionnaire : celui du premier ecran.
  readonly property bool primaryInstance: {
    var window = root.QsWindow ? root.QsWindow.window : null
    var screens = Quickshell.screens
    return !!window && screens.length > 0 && window.screen === screens[0]
  }

  IpcHandler {
    enabled: root.primaryInstance
    target: "menubar.notifications"

    function history(): void { root.showHistory() }
    function dnd(): void { root.toggleDnd() }
    function dismiss(): void { root.dismissAll() }
  }

  // --- Bouton de barre -------------------------------------------------------

  readonly property string tooltip: dnd
    ? "Ne pas déranger · clic droit pour réactiver"
    : "Notifications · clic : rejouer · droit : ne pas déranger · milieu : tout effacer"

  // La barre recopie le texte au survol : un clic droit sous le curseur bascule
  // le mode sans quitter la cloche, il faut donc lui redonner le nouveau texte.
  onTooltipChanged: if (button.containsMouse && root.bar) root.bar.showTooltip(root, root.tooltip)

  // Meme gabarit que Network et Displays : une boite de glyphe de largeur fixe
  // entre deux gouttieres egales, pour que l'ilot ne tressaute pas quand le
  // glyphe change avec le mode.
  readonly property int glyphWidth: Style.space(14)
  readonly property int contentGap: Style.space(5)

  // Lu par le filet de securite de la barre, qui repose le tooltip si sa cible
  // disparait sous le curseur sans emettre son `exited`.
  readonly property bool tooltipHovered: button.containsMouse

  implicitWidth: contentGap + glyphWidth + contentGap
  implicitHeight: islandSize

  Rectangle {
    anchors.fill: parent
    anchors.leftMargin: -root.haloInsetX
    anchors.rightMargin: -root.haloInsetX
    anchors.topMargin: -root.haloInsetY
    anchors.bottomMargin: -root.haloInsetY
    radius: root.islandRadius
    color: root.accentColor
    opacity: button.containsMouse ? root.accentFillOpacity : 0

    Behavior on opacity {
      NumberAnimation { duration: root.revealDuration; easing.type: Easing.OutCubic }
    }
  }

  Text {
    x: root.contentGap
    width: root.glyphWidth
    text: root.dnd ? "󰂛" : "󰂚"
    // En DND la cloche s'eteint sur l'encre secondaire : le mode est volontaire,
    // il n'a pas a reclamer l'attention.
    color: root.dnd ? root.mutedColor : root.foregroundColor
    font.family: root.fontFamily
    font.pixelSize: Style.font.body
    renderType: Text.NativeRendering
    horizontalAlignment: Text.AlignHCenter
    anchors.verticalCenter: parent.verticalCenter

    Behavior on color { ColorAnimation { duration: root.revealDuration } }
  }

  MouseArea {
    id: button

    anchors.fill: parent
    hoverEnabled: true
    cursorShape: Qt.PointingHandCursor
    acceptedButtons: Qt.LeftButton | Qt.RightButton | Qt.MiddleButton
    onEntered: if (root.bar) root.bar.showTooltip(root, root.tooltip)
    onExited: if (root.bar) root.bar.hideTooltip(root)
    onClicked: function(mouse) {
      if (mouse.button === Qt.RightButton) root.toggleDnd()
      else if (mouse.button === Qt.MiddleButton) root.dismissAll()
      else root.showHistory()
    }
  }
}
