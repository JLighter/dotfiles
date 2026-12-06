import QtQuick
import QtQuick.Layouts
import Quickshell
import Quickshell.Hyprland
import Quickshell.Io
import qs.Commons
import qs.Commons as Commons
import qs.Ui
import "WorkspacesModel.js" as Model

// Switcher de workspaces Hyprland, par ecran.
//
// Depuis Omarchy 4.5, le decoupage par ecran est natif
// (default/hypr/monitor-workspaces.lua) : chaque ecran physique possede un bloc
// de dix identifiants, 1..10 pour le premier, 11..20 pour le suivant, et
// SUPER+1..0 visent le bloc de l'ecran qui a le focus. L'attribution vit dans
// ~/.local/state/omarchy/monitors/workspaces (monitor-workspaces jusqu'a la
// 4.5). Cette barre la relit et ne montre
// que le bloc de son ecran, reetiquete 一..十 pour correspondre aux touches.
// La regle des pastilles est celle du widget natif, voir WorkspacesModel.js.
BarWidget {
  id: root
  moduleName: "local.menubar.workspaces"

  // Doit valoir SLOTS dans $OMARCHY_PATH/default/hypr/monitor-workspaces.lua.
  readonly property int slots: 10

  // Connecteur -> bloc, tel qu'Omarchy l'ecrit a chaque changement d'ecran.
  property var blocks: ({})

  FileView {
    path: (Quickshell.env("XDG_STATE_HOME") || Quickshell.env("HOME") + "/.local/state") + "/omarchy/monitors/workspaces"
    watchChanges: true
    printErrors: false
    onFileChanged: reload()
    onLoaded: root.blocks = Model.parseBlocks(text())
    onLoadFailed: root.blocks = Model.parseBlocks("")
  }

  // Ecran qui porte cette instance de la barre, passe par Bar.qml. Sans lui on
  // ne peut pas savoir quelle tranche afficher.
  property var barScreen: null

  // Hauteur de l'ilot qui nous contient : plus petite que `barSize`, qui compte
  // en plus l'air laisse entre les ilots et les bords de la surface.
  readonly property int islandSize: bar && bar.islandSize !== undefined ? bar.islandSize : barSize

  readonly property color accentColor: bar ? bar.accent : Commons.Color.urgent
  readonly property real accentFillOpacity: bar && bar.accentFillOpacity !== undefined ? bar.accentFillOpacity : 0.18
  readonly property int revealDuration: bar && bar.revealDuration !== undefined ? bar.revealDuration : 180
  readonly property int haloInsetX: bar && bar.islandPaddingX !== undefined ? bar.islandPaddingX : 0
  readonly property int haloInsetY: bar && bar.islandPaddingY !== undefined ? bar.islandPaddingY : 0

  // `Hyprland.monitors` se remplit a la demande : tant que personne n'a reclame
  // un moniteur, la liste est vide. On les amorce tous des le depart, pour que
  // `monitorNameOf()` sache rattacher chaque workspace a son ecran.
  Component.onCompleted: {
    for (var i = 0; i < Quickshell.screens.length; i++) Hyprland.monitorFor(Quickshell.screens[i])
  }

  // Compteur de rafraîchissement forcé.
  //
  // Un binding QML ne rejoue que si une propriété *lue pendant sa dernière
  // évaluation* change. Une branche court-circuitée par un `continue` n'a donc
  // enregistré aucune dépendance : un `moveworkspace` qui pousse un workspace
  // hors tranche sur cet écran ne réveille rien, et la barre reste sur son
  // ancien calcul. Lire `revision` dans un binding l'y inscrit de force ;
  // l'incrémenter le fait repartir de zéro.
  property int revision: 0

  // Les événements Hyprland qui peuvent changer la composition de la barre.
  // Volontairement plus large que ce que l'on affiche : un événement de trop ne
  // coûte qu'un recalcul d'une dizaine de pastilles, un événement manquant
  // laisse une barre mensongère.
  //
  // `changeworkspaceid` et `configreloaded` viennent d'Omarchy 4.5 : son
  // réconciliateur (monitor-workspaces.lua) renumérote les workspaces à chaque
  // reload, et quand un workspace change d'écran (SUPER+SHIFT+ALT+flèche) il
  // l'adopte dans le bloc d'arrivée sous un nouvel identifiant.
  readonly property var workspaceEvents: [
    "workspace", "workspacev2",
    "createworkspace", "createworkspacev2",
    "destroyworkspace", "destroyworkspacev2",
    "moveworkspace", "moveworkspacev2",
    "changeworkspaceid", "configreloaded",
    "focusedmon", "urgent"
  ]

  Connections {
    target: Hyprland

    function onRawEvent(event) {
      if (root.workspaceEvents.indexOf(event.name) === -1) return

      // `Hyprland.workspaces` se remplit paresseusement, comme `monitors` plus
      // haut : on relit l'état par IPC avant de réveiller les bindings, sinon
      // ils recalculeraient sur un modèle périmé. Les moniteurs aussi, comme le
      // widget natif : Quickshell attribue tout changement de workspace à
      // l'écran qui a le focus, et rate celui sur lequel un écran se rabat
      // quand le sien part ailleurs.
      Hyprland.refreshMonitors()
      Hyprland.refreshWorkspaces()
      root.revision++
    }
  }

  readonly property var monitor: {
    var _ = root.revision
    return root.barScreen ? Hyprland.monitorFor(root.barScreen) : null
  }

  // Bloc de cet ecran : celui du fichier d'etat, a defaut celui du workspace
  // qu'il affiche.
  readonly property int block: {
    var _ = root.revision
    var name = root.monitor ? root.monitor.name : ""
    var active = root.monitor && root.monitor.activeWorkspace ? root.monitor.activeWorkspace.id : -1
    return Model.blockFor(root.blocks, name, active, root.slots)
  }

  // Nom de l'écran qui porte ce workspace.
  //
  // `workspace.monitor` reste null tant que Quickshell n'a pas hydraté l'objet
  // moniteur correspondant. On se rabat alors sur la charge IPC brute, où le
  // moniteur n'est qu'une chaîne : sans ce repli, un workspace serait écarté de
  // la barre pendant cette fenêtre — donc inatteignable à la souris, ce que la
  // boucle « hors tranche » cherche justement à éviter.
  function monitorNameOf(workspace) {
    if (!workspace) return ""
    if (workspace.monitor && workspace.monitor.name) return String(workspace.monitor.name)

    var ipc = workspace.lastIpcObject
    if (ipc && ipc.monitor) return String(ipc.monitor)

    return ""
  }

  function workspaceById(id) {
    var values = Hyprland.workspaces.values
    for (var i = 0; i < values.length; i++) {
      if (values[i].id === id) return values[i]
    }

    return null
  }

  // Les pastilles de cet ecran : les cinq premiers slots du bloc meme vides,
  // les suivants s'ils existent, puis les workspaces d'un autre bloc poses ici
  // (ceux d'un ecran debranche) — les cacher les rendrait inatteignables a la
  // souris.
  function slotEntries() {
    // Inscrit `revision` parmi les dépendances du binding qui nous appelle.
    var _ = root.revision

    var values = Hyprland.workspaces.values
    var workspaces = []
    for (var i = 0; i < values.length; i++) {
      workspaces.push({ id: values[i].id, monitorName: root.monitorNameOf(values[i]) })
    }

    return Model.workspaceEntries({
      block: root.block,
      slots: root.slots,
      monitorName: root.monitor ? root.monitor.name : "",
      workspaces: workspaces
    })
  }

  // Hyprland 0.56 a remplace les dispatchers historiques par une API Lua :
  // `hyprctl dispatch workspace 2` renvoie desormais une erreur de syntaxe.
  //
  // Un workspace du bloc passe par `o.workspaces.focus(slot, ecran)`, comme le
  // widget natif : c'est la barre cliquee qui decide de l'ecran, et Omarchy y
  // ramene le workspace s'il etait parti ailleurs. Un invite est vise par son
  // identifiant. Cliquer la barre de l'ecran voisin y amene le focus.
  function focusWorkspace(id) {
    if (!root.bar) return

    var expression = Model.blockOf(id, root.slots) === root.block && root.monitor
      ? "o.workspaces.focus(" + Model.slotOf(id, root.slots) + ", \"" + root.monitor.name + "\")"
      : "hl.dsp.focus({ workspace = \"" + id + "\" })"
    root.bar.run("hyprctl dispatch " + Util.shellQuote(expression))
  }

  implicitWidth: grid.implicitWidth
  implicitHeight: grid.implicitHeight

  GridLayout {
    id: grid

    anchors.fill: parent
    columns: root.vertical ? 1 : root.slotEntries().length
    columnSpacing: root.vertical ? 0 : Style.space(1)
    rowSpacing: root.vertical ? Style.space(2) : 0

    Repeater {
      model: root.slotEntries()

      Item {
        id: cell

        required property var modelData

        implicitWidth: workspaceButton.implicitWidth
        implicitHeight: workspaceButton.implicitHeight

        // Halo de survol, dans la meme teinte que le workspace actif. Il deborde
        // du padding de l'ilot : les pastilles extremes en epousent alors les
        // bords, et celles du milieu restent centrees sur leur numero.
        Rectangle {
          anchors.fill: parent
          anchors.leftMargin: -root.haloInsetX
          anchors.rightMargin: -root.haloInsetX
          anchors.topMargin: -root.haloInsetY
          anchors.bottomMargin: -root.haloInsetY
          radius: Math.min(height / 2, Style.cornerRadius)
          // Le même halo sert deux rôles : voile au survol, pastille pleine
          // quand le workspace est urgent. La distinction tient à la forme et
          // non à la teinte, donc elle reste lisible sur un thème où
          // `bar.active` et `urgent` se confondent.
          color: workspaceButton.urgent ? Commons.Color.urgent : root.accentColor
          opacity: workspaceButton.urgent ? 1 : (workspaceButton.tooltipHovered ? root.accentFillOpacity : 0)

          Behavior on opacity {
            NumberAnimation { duration: root.revealDuration; easing.type: Easing.OutCubic }
          }

          Behavior on color {
            ColorAnimation { duration: root.revealDuration; easing.type: Easing.OutCubic }
          }
        }

        WidgetButton {
          id: workspaceButton

          readonly property var workspace: root.workspaceById(cell.modelData.id)
          readonly property bool occupied: workspace !== null && workspace.toplevels.values.length > 0

          // Hyprland lève `urgent` quand un client réclame l'attention depuis un
          // workspace qui n'a pas le focus. Quickshell 0.3 l'expose en propriété
          // avec son signal de changement : rien à suivre à la main ici, le
          // `revision` ci-dessus ne couvre que l'apparition du workspace.
          readonly property bool urgent: workspace !== null && workspace.urgent === true

          // Le workspace actif de CET ecran, pas celui qui a le focus clavier :
          // les deux barres montrent chacune ou elles en sont, et celle de
          // l'ecran inactif garde sa pastille allumee.
          readonly property bool current: root.monitor !== null
            && root.monitor.activeWorkspace !== null
            && root.monitor.activeWorkspace.id === cell.modelData.id

          anchors.fill: parent
          bar: root.bar
          text: cell.modelData.label
          // Actif = couleur d'accent ; vide = estompé, sans disparaître.
          // Urgent = pastille pleine, et le texte passe alors sur le fond de la
          // barre : la couleur d'accent s'y perdrait.
          active: current && !urgent
          foreground: urgent ? Commons.Color.bar.background
                             : (root.bar ? root.bar.barForeground : Commons.Color.foreground)
          opacity: occupied || current || urgent ? 1 : 0.4
          // Un id hors tranche peut s'ecrire en plusieurs kanji (十一) : la
          // pastille s'elargit alors plutot que de deborder sur sa voisine.
          fixedWidth: root.vertical ? root.islandSize : Math.max(Style.space(20), labelWidth + Style.space(6))
          fixedHeight: root.islandSize
          onPressed: function(mouseButton) {
            if (mouseButton === Qt.LeftButton) root.focusWorkspace(cell.modelData.id)
          }
        }
      }
    }
  }
}
