// Tests du bouton de diffusion vers la tele du panneau d'affichage.
// Sans dependance : `node --test tests/`.
//
// Chaque ligne d'ecran porte un bouton qui lance `tv-cast toggle <ecran>`. Le
// modele decide de ce que le panneau montre a partir de `tv-cast state` : le
// bouton n'existe que sur une machine ou tv-cast est configure, et il dit si
// l'ecran est diffuse, en cours de bascule, ou non diffusable.

const assert = require("node:assert/strict")
const test = require("node:test")
const fs = require("node:fs")
const path = require("node:path")
const Module = require("node:module")

// Meme chargeur que CliampModel.test.js : node ne connait pas `.pragma library`.
const Model = (function loadModel() {
  const file = path.join(__dirname, "..", "DisplayCastModel.js")
  const source = fs.readFileSync(file, "utf8").replace(/^\s*\.pragma\s+\w+\s*$/gm, "")
  const module_ = new Module(file)
  module_.filename = file
  module_.paths = Module._nodeModulePaths(path.dirname(file))
  module_._compile(source, file)
  return module_.exports
})()

// --- AC-TV-10 : le bouton n'existe que si tv-cast est configure --------------

const NO_BUTTON = { available: false, monitor: "", playing: false }

test("AC-TV-10 : une machine configuree sans diffusion offre le bouton", () => {
  assert.deepEqual(Model.parseState('{"configured": true, "monitor": null, "playing": false}'),
    { available: true, monitor: "", playing: false })
})

test("AC-TV-10 : l'ecran diffuse est nomme, et on sait si la tele le lit deja", () => {
  assert.deepEqual(Model.parseState('{"configured": true, "monitor": "DP-3", "playing": true}\n'),
    { available: true, monitor: "DP-3", playing: true })
  assert.deepEqual(Model.parseState('{"configured": true, "monitor": "DP-3", "playing": false}'),
    { available: true, monitor: "DP-3", playing: false })
})

test("AC-TV-10 : une lecture qui n'est pas affirmee par true n'est pas une lecture", () => {
  for (const playing of ['"true"', "1", "null", '"yes"']) {
    const state = Model.parseState('{"configured": true, "monitor": "DP-3", "playing": ' + playing + "}")
    assert.equal(state.playing, false, playing)
  }
  assert.equal(Model.parseState('{"configured": true, "monitor": "DP-3"}').playing, false)
  // Sans ecran diffuse, rien n'est en lecture, quoi que dise la sortie.
  assert.equal(Model.parseState('{"configured": true, "monitor": null, "playing": true}').playing, false)
})

test("AC-TV-10 : une machine non configuree n'offre pas le bouton", () => {
  assert.deepEqual(Model.parseState('{"configured": false, "monitor": null, "playing": false}'), NO_BUTTON)
})

test("AC-TV-10 : tv-cast absent ou sortie illisible n'offre pas le bouton", () => {
  for (const raw of ["", null, undefined, "command not found", "[]", "42", '"oui"', '{"monitor": "DP-3"}',
    '{"configured": "true", "monitor": "DP-3"}']) {
    assert.deepEqual(Model.parseState(raw), NO_BUTTON, String(raw))
  }
})

test("AC-TV-10 : un nom d'ecran qui n'est pas du texte est ignore", () => {
  assert.deepEqual(Model.parseState('{"configured": true, "monitor": 3, "playing": true}'),
    { available: true, monitor: "", playing: false })
})

// --- AC-TV-11 : les colonnes suivent l'ordre de lecture ----------------------

test("AC-TV-11 : avec le bouton, la diffusion s'insere entre l'allumage et l'etoile", () => {
  assert.deepEqual(Model.columns(true), { power: 0, cast: 1, primary: 2, count: 3 })
})

test("AC-TV-11 : sans le bouton, les deux colonnes d'origine sont inchangees", () => {
  const columns = Model.columns(false)
  assert.deepEqual(columns, { power: 0, cast: -1, primary: 1, count: 2 })
  // Aucune position du curseur (0..count-1) ne doit tomber sur la diffusion.
  for (let position = 0; position < columns.count; position++) assert.notEqual(position, columns.cast)
})

test("AC-TV-11 : quand la colonne de diffusion apparait, le curseur reste sur son bouton", () => {
  const before = Model.columns(false)
  const after = Model.columns(true)
  assert.equal(Model.remapColumn(before.power, before, after), after.power)
  // Sans ce suivi, le curseur pose sur l'etoile se retrouvait sur la diffusion :
  // Entree lancait une diffusion au lieu de changer l'ecran principal.
  assert.equal(Model.remapColumn(before.primary, before, after), after.primary)
  assert.notEqual(Model.remapColumn(before.primary, before, after), after.cast)
})

test("AC-TV-11 : quand la colonne de diffusion disparait, le curseur ne vise jamais un bouton absent", () => {
  const before = Model.columns(true)
  const after = Model.columns(false)
  assert.equal(Model.remapColumn(before.power, before, after), after.power)
  assert.equal(Model.remapColumn(before.primary, before, after), after.primary)
  // Le bouton de diffusion n'existe plus : repli sur l'allumage, pas sur l'etoile.
  assert.equal(Model.remapColumn(before.cast, before, after), after.power)
  for (const column of [before.power, before.cast, before.primary]) {
    const landed = Model.remapColumn(column, before, after)
    assert.ok(landed >= 0 && landed < after.count, String(column))
  }
})

test("AC-TV-11 : sans changement de colonnes, le curseur ne bouge pas", () => {
  for (const available of [true, false]) {
    const columns = Model.columns(available)
    for (let position = 0; position < columns.count; position++)
      assert.equal(Model.remapColumn(position, columns, columns), position)
  }
})

// --- AC-TV-12 : ce que montre le bouton d'un ecran ---------------------------
// castStatus(ecran, allume, ecran diffuse, ecran dont la bascule est en vol ici, la tele lit-elle)

test("AC-TV-12 : un ecran allume et non diffuse est diffusable", () => {
  assert.equal(Model.castStatus("DP-2", true, "", "", false), "idle")
  assert.equal(Model.castStatus("DP-2", true, "DP-3", "", true), "idle")
})

test("AC-TV-12 : l'ecran diffuse le dit, et pas son voisin", () => {
  assert.equal(Model.castStatus("DP-3", true, "DP-3", "", true), "casting")
  assert.notEqual(Model.castStatus("DP-2", true, "DP-3", "", true), "casting")
})

test("AC-TV-12 : tant que la tele ne lit pas, la diffusion demarre et ne se dit pas en cours", () => {
  // Cas d'une diffusion lancee depuis un terminal : le panneau l'apprend par `tv-cast state`.
  assert.equal(Model.castStatus("DP-3", true, "DP-3", "", false), "starting")
  assert.notEqual(Model.castStatus("DP-2", true, "DP-3", "", false), "starting")
})

test("AC-TV-12 : une bascule en vol prime sur l'etat connu", () => {
  assert.equal(Model.castStatus("DP-3", true, "", "DP-3", false), "pending")
  assert.equal(Model.castStatus("DP-3", true, "DP-3", "DP-3", true), "pending")
  assert.equal(Model.castStatus("DP-3", true, "DP-3", "DP-3", false), "pending")
})

test("AC-TV-12 : un ecran eteint n'est pas diffusable, mais sa diffusion peut s'arreter", () => {
  assert.equal(Model.castStatus("DP-2", false, "", "", false), "unavailable")
  assert.equal(Model.castGesture("unavailable", false, false), "none")
  // Ecran eteint pendant qu'il etait diffuse : le bouton doit rester un bouton d'arret.
  assert.equal(Model.castStatus("DP-2", false, "DP-2", "", true), "casting")
})

// castGesture(etat du bouton, une bascule est en vol dans le panneau, une diffusion demarre)

test("AC-TV-12 : hors bascule, un clic lance ou arrete la diffusion", () => {
  assert.equal(Model.castGesture("idle", false, false), "toggle")
  assert.equal(Model.castGesture("casting", false, false), "toggle")
})

test("AC-TV-12 : pendant une bascule, les autres ecrans ne repondent pas", () => {
  // tv-cast ne mene qu'une diffusion a la fois.
  assert.equal(Model.castGesture("idle", true, false), "none")
  assert.equal(Model.castGesture("casting", true, false), "none")
  assert.equal(Model.castGesture("unavailable", true, false), "none")
})

test("AC-TV-12 : une diffusion qui attend la tele s'annule d'un clic sur son bouton", () => {
  // La tele peut attendre une autorisation plus d'une minute : sans annulation,
  // tous les boutons resteraient inertes pendant ce temps.
  assert.equal(Model.castGesture("pending", true, false), "cancel")
  assert.equal(Model.castGesture("pending", true, true), "cancel")
  // Diffusion lancee depuis un terminal, que la tele ne lit pas encore.
  assert.equal(Model.castStarting("DP-3", false), true)
  assert.equal(Model.castGesture("starting", false, true), "cancel")
})

test("AC-TV-12 : une diffusion qui demarre gele les autres ecrans", () => {
  assert.equal(Model.castStarting("DP-3", true), false)
  assert.equal(Model.castStarting("", false), false)
  assert.equal(Model.castGesture("idle", false, true), "none")
  assert.equal(Model.castGesture("unavailable", false, true), "none")
})

test("AC-TV-12 : un etat inconnu ne declenche rien", () => {
  assert.equal(Model.castGesture("inconnu", false, false), "none")
  assert.equal(Model.castGesture("", false, false), "none")
})

test("AC-TV-12 : le bouton parait actif exactement quand un clic fait quelque chose", () => {
  for (const status of ["idle", "casting", "starting", "pending", "unavailable", "inconnu"])
    for (const busy of [true, false])
      for (const starting of [true, false])
        assert.equal(Model.canCast(status, busy, starting), Model.castGesture(status, busy, starting) !== "none",
          [status, busy, starting].join(" "))
})

test("AC-TV-12 : chaque etat a une bulle d'aide distincte", () => {
  const hints = ["idle", "casting", "starting", "pending", "unavailable"].map(Model.castHint)
  assert.equal(new Set(hints).size, 5)
  for (const hint of hints) assert.ok(hint.length > 0)
  assert.equal(Model.castHint("inconnu"), "")
})

// --- AC-TV-14 : la barre ne fige pas la diffusion ---------------------------
// Lire la luminosite d'un ecran passe par DDC, et chaque lecture fige la
// capture de l'ecran un tiers de seconde. Le releve periodique des ecrans
// s'arrete donc tant qu'une diffusion tourne.

test("AC-TV-14 : sans diffusion, le releve periodique des ecrans a lieu", () => {
  assert.equal(Model.pollsDisplays(""), true)
})

test("AC-TV-14 : pendant une diffusion, le releve periodique des ecrans est suspendu", () => {
  assert.equal(Model.pollsDisplays("DP-3"), false)
  // Quel que soit l'ecran diffuse : le bus DDC d'un ecran gele toute capture.
  assert.equal(Model.pollsDisplays("DP-2"), false)
})
