.pragma library

// Logique pure du switcher de workspaces : rien ici ne touche a QML ni a
// Hyprland, donc tout se teste avec un simple `node --test tests/`.

var DIGITS = ["", "一", "二", "三", "四", "五", "六", "七", "八", "九"]

// Rangs du plus fort au plus faible. Au-dela de 9999 il faudrait le groupement
// par 万 : aucun workspace n'y arrive, on s'arrete donc a 千.
var UNITS = [
  { value: 1000, kanji: "千" },
  { value: 100, kanji: "百" },
  { value: 10, kanji: "十" }
]

// Numeration japonaise traditionnelle : 11 -> 十一, 20 -> 二十, 2024 -> 二千二十四.
// Le 一 multiplicateur s'omet devant 十, 百 et 千 (10 -> 十, pas 一十), et un
// rang nul ne s'ecrit pas (101 -> 百一).
//
// Hors de 1..9999, ou pour un non-entier, on rend le chiffre arabe : un libelle
// vide rendrait la pastille muette, une exception casserait la barre entiere.
function kanjiNumeral(value) {
  if (typeof value !== "number" || value % 1 !== 0 || value < 1 || value > 9999) return String(value)

  var rest = value
  var text = ""

  for (var i = 0; i < UNITS.length; i++) {
    var count = Math.floor(rest / UNITS[i].value)
    rest -= count * UNITS[i].value
    if (count === 0) continue
    text += (count === 1 ? "" : DIGITS[count]) + UNITS[i].kanji
  }

  return text + DIGITS[rest]
}

// --- Workspaces par ecran (Omarchy 4.5) --------------------------------------
//
// Omarchy decoupe les workspaces par ecran physique dans
// default/hypr/monitor-workspaces.lua : un bloc de `slots` identifiants par
// ecran, 1..10 pour le bloc 0, 11..20 pour le bloc 1, etc. Ce qui suit reprend
// la regle du widget natif shell/plugins/bar/widgets/Workspaces.qml, pour que
// cette barre et les touches SUPER+1..0 designent les memes workspaces.

// Toujours affiches, meme vides : la barre ne se decale pas quand on ferme le
// dernier client d'un workspace. Le natif en montre cinq, on s'y aligne.
var PINNED_SLOTS = 5

// ~/.local/state/omarchy/monitors/workspaces (monitor-workspaces jusqu'a la 4.5) :
// `bloc<TAB>connecteur<TAB>identite`.
// Une ligne illisible ou sans connecteur (ecran debranche) ne dit rien de
// l'ecran qui porte cette barre : on l'ignore plutot que de lever.
function parseBlocks(text) {
  var blocks = {}
  var lines = String(text || "").split("\n")

  for (var i = 0; i < lines.length; i++) {
    var fields = lines[i].split("\t")
    if (fields.length < 3 || fields[1] === "") continue
    if (!/^\d+$/.test(fields[0])) continue
    blocks[fields[1]] = parseInt(fields[0], 10)
  }

  return blocks
}

function blockOf(id, slots) {
  return Math.floor((id - 1) / slots)
}

function slotOf(id, slots) {
  return (id - 1) % slots + 1
}

// Tant que Hyprland n'a pas ecrit le fichier, l'ecran est dans le bloc du
// workspace qu'il affiche ; a defaut, dans le premier.
function blockFor(blocks, monitorName, activeId, slots) {
  if (blocks && Object.prototype.hasOwnProperty.call(blocks, monitorName)) return blocks[monitorName]
  return activeId > 0 ? blockOf(activeId, slots) : 0
}

// Les pastilles d'un ecran : les PINNED_SLOTS premiers slots de son bloc, puis
// ceux de 6 a 10 qui existent, etiquetes par leur slot. Viennent ensuite les
// invites, workspaces d'un autre bloc poses sur cet ecran (ceux d'un ecran
// debranche), sous leur identifiant reel pour qu'ils se distinguent.
//
// `workspaces` : [{ id, monitorName }]. Un ecran inconnu ("") ne se rattache a
// aucune barre, et les workspaces speciaux (id <= 0) ne se selectionnent pas
// comme un workspace normal.
function workspaceEntries(options) {
  var slots = options.slots
  var base = options.block * slots
  var monitorName = String(options.monitorName || "")
  var workspaces = options.workspaces || []

  var own = []
  for (var slot = 1; slot <= PINNED_SLOTS; slot++) own.push(base + slot)

  var guests = []
  for (var i = 0; i < workspaces.length; i++) {
    var id = workspaces[i].id
    if (typeof id !== "number" || id <= 0) continue

    if (blockOf(id, slots) === options.block) {
      if (own.indexOf(id) === -1) own.push(id)
    } else if (monitorName !== "" && workspaces[i].monitorName === monitorName) {
      if (guests.indexOf(id) === -1) guests.push(id)
    }
  }

  function ascending(left, right) { return left - right }
  own.sort(ascending)
  guests.sort(ascending)

  return own.map(function(id) {
    return { id: id, label: kanjiNumeral(slotOf(id, slots)) }
  }).concat(guests.map(function(id) {
    return { id: id, label: kanjiNumeral(id) }
  }))
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    kanjiNumeral: kanjiNumeral,
    parseBlocks: parseBlocks,
    blockOf: blockOf,
    slotOf: slotOf,
    blockFor: blockFor,
    workspaceEntries: workspaceEntries
  }
}
