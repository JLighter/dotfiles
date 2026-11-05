// Tests des libelles du switcher de workspaces. Sans dependance : `node --test tests/`.
//
// Les pastilles affichent leur numero en kanji (numeration japonaise
// traditionnelle) plutot qu'en chiffres arabes. Deux sources de numeros :
// les slots 1..slotsPerScreen de l'ecran, et l'identifiant reel d'un workspace
// hors tranche, qui peut depasser 10.

const assert = require("node:assert/strict")
const test = require("node:test")
const fs = require("node:fs")
const path = require("node:path")
const Module = require("node:module")

// Meme chargeur que CliampModel.test.js : node ne connait pas `.pragma library`.
const Model = (function loadModel() {
  const file = path.join(__dirname, "..", "WorkspacesModel.js")
  const source = fs.readFileSync(file, "utf8").replace(/^\s*\.pragma\s+\w+\s*$/gm, "")
  const module_ = new Module(file)
  module_.filename = file
  module_.paths = Module._nodeModulePaths(path.dirname(file))
  module_._compile(source, file)
  return module_.exports
})()

// --- AC-WS-01 : les slots 1..9 s'ecrivent avec un seul kanji -----------------

test("AC-WS-01 : les chiffres 1 a 9 deviennent 一 a 九", () => {
  const expected = ["一", "二", "三", "四", "五", "六", "七", "八", "九"]
  for (let n = 1; n <= 9; n++) assert.equal(Model.kanjiNumeral(n), expected[n - 1])
})

// --- AC-WS-02 : un identifiant hors tranche suit la numeration positionnelle --

test("AC-WS-02 : 10 s'ecrit 十, sans 一 devant", () => {
  assert.equal(Model.kanjiNumeral(10), "十")
})

test("AC-WS-02 : les dizaines composent multiplicateur et unites", () => {
  assert.equal(Model.kanjiNumeral(11), "十一")
  assert.equal(Model.kanjiNumeral(20), "二十")
  assert.equal(Model.kanjiNumeral(25), "二十五")
  assert.equal(Model.kanjiNumeral(99), "九十九")
})

test("AC-WS-02 : centaines et milliers omettent 一 et les rangs nuls", () => {
  assert.equal(Model.kanjiNumeral(100), "百")
  assert.equal(Model.kanjiNumeral(101), "百一")
  assert.equal(Model.kanjiNumeral(110), "百十")
  assert.equal(Model.kanjiNumeral(300), "三百")
  assert.equal(Model.kanjiNumeral(1000), "千")
  assert.equal(Model.kanjiNumeral(2024), "二千二十四")
  assert.equal(Model.kanjiNumeral(9999), "九千九百九十九")
})

test("AC-WS-02 : un rang nul au milieu du nombre ne s'ecrit pas", () => {
  assert.equal(Model.kanjiNumeral(1001), "千一")
  assert.equal(Model.kanjiNumeral(1010), "千十")
})

test("AC-WS-02 : aucun chiffre arabe ne subsiste sur tout le domaine 1..9999", () => {
  for (let n = 1; n <= 9999; n++) {
    const label = Model.kanjiNumeral(n)
    assert.match(label, /^[一二三四五六七八九十百千]+$/, n + " -> " + label)
  }
})

// --- AC-WS-03 : hors domaine, on garde le chiffre arabe -----------------------
//
// Un libelle vide rendrait la pastille muette ; une exception casserait toute
// la barre. On retombe donc sur l'ecriture d'origine.

test("AC-WS-03 : au-dela de 9999 le libelle reste en chiffres arabes", () => {
  assert.equal(Model.kanjiNumeral(10000), "10000")
})

test("AC-WS-03 : zero, negatifs et non-entiers restent en chiffres arabes", () => {
  assert.equal(Model.kanjiNumeral(0), "0")
  assert.equal(Model.kanjiNumeral(-3), "-3")
  assert.equal(Model.kanjiNumeral(1.5), "1.5")
  assert.equal(Model.kanjiNumeral(NaN), "NaN")
})

test("AC-WS-03 : une valeur absente ne leve pas et ne donne pas un libelle vide", () => {
  for (const value of [undefined, null]) {
    const label = Model.kanjiNumeral(value)
    assert.equal(typeof label, "string")
    assert.notEqual(label, "")
  }
})

// --- Workspaces par ecran, version Omarchy 4.5 -------------------------------
//
// Depuis la 4.5, Omarchy decoupe lui-meme les workspaces par ecran
// (default/hypr/monitor-workspaces.lua) : un bloc de dix identifiants par ecran
// physique, 1..10, 11..20, etc. L'attribution vit dans
// ~/.local/state/omarchy/monitor-workspaces, une ligne
// `bloc<TAB>connecteur<TAB>identite` par ecran. La barre reproduit la regle du
// widget natif (shell/plugins/bar/widgets/Workspaces.qml) : les cinq premiers
// slots du bloc toujours, les autres s'ils existent, puis les invites.

const STATE = "0\tDP-2\tASUS VG249Q3A R9LMTF215028\n1\tDP-3\tASUS VG249Q3A R9LMTF213861\n"

// --- AC-WS-04 : le fichier d'etat donne le bloc de chaque connecteur ---------

test("AC-WS-04 : chaque ligne associe un connecteur a son bloc", () => {
  assert.deepEqual(Model.parseBlocks(STATE), { "DP-2": 0, "DP-3": 1 })
})

test("AC-WS-04 : une ligne malformee, sans connecteur ou au bloc non numerique est ignoree", () => {
  const text = "garbage\n2\t\tecran debranche\nx\tHDMI-A-1\tidentite\n3\tDP-1\n1\tDP-3\tok\n"
  assert.deepEqual(Model.parseBlocks(text), { "DP-3": 1 })
})

test("AC-WS-04 : un fichier absent ou vide ne donne aucun bloc, sans lever", () => {
  assert.deepEqual(Model.parseBlocks(""), {})
  assert.deepEqual(Model.parseBlocks(undefined), {})
  assert.deepEqual(Model.parseBlocks(null), {})
})

// --- AC-WS-05 : identifiant global <-> bloc et slot --------------------------

test("AC-WS-05 : un identifiant se decompose en bloc et en slot 1..10", () => {
  assert.equal(Model.blockOf(1, 10), 0)
  assert.equal(Model.blockOf(10, 10), 0)
  assert.equal(Model.blockOf(11, 10), 1)
  assert.equal(Model.slotOf(10, 10), 10)
  assert.equal(Model.slotOf(16, 10), 6)
})

// --- AC-WS-06 : quel bloc montre cette barre ---------------------------------

test("AC-WS-06 : le bloc de l'ecran vient du fichier d'etat", () => {
  assert.equal(Model.blockFor(Model.parseBlocks(STATE), "DP-3", 3, 10), 1)
})

test("AC-WS-06 : sans entree pour l'ecran, on prend le bloc du workspace qu'il affiche", () => {
  assert.equal(Model.blockFor({}, "DP-3", 14, 10), 1)
})

test("AC-WS-06 : sans entree ni workspace actif, la barre montre le premier bloc", () => {
  assert.equal(Model.blockFor({}, "DP-3", -1, 10), 0)
})

// --- AC-WS-07 : les pastilles d'un ecran -------------------------------------

function ids(entries) { return entries.map((entry) => entry.id) }

test("AC-WS-07 : les cinq premiers slots du bloc sont toujours la, meme vides", () => {
  const entries = Model.workspaceEntries({ block: 1, slots: 10, monitorName: "DP-3", workspaces: [] })
  assert.deepEqual(ids(entries), [11, 12, 13, 14, 15])
  assert.deepEqual(entries.map((entry) => entry.label), ["一", "二", "三", "四", "五"])
})

test("AC-WS-07 : un slot 6..10 n'apparait que s'il existe, etiquete par son slot", () => {
  const entries = Model.workspaceEntries({
    block: 1, slots: 10, monitorName: "DP-3",
    workspaces: [{ id: 17, monitorName: "DP-3" }]
  })
  assert.deepEqual(ids(entries), [11, 12, 13, 14, 15, 17])
  assert.equal(entries[5].label, "七")
})

test("AC-WS-07 : un invite present sur cet ecran vient apres le bloc, sous son identifiant reel", () => {
  const entries = Model.workspaceEntries({
    block: 1, slots: 10, monitorName: "DP-3",
    workspaces: [{ id: 8, monitorName: "DP-3" }, { id: 12, monitorName: "DP-3" }]
  })
  assert.deepEqual(ids(entries), [11, 12, 13, 14, 15, 8])
  assert.equal(entries[5].label, "八")
})

test("AC-WS-07 : un invite d'un autre ecran n'apparait pas", () => {
  const entries = Model.workspaceEntries({
    block: 1, slots: 10, monitorName: "DP-3",
    workspaces: [{ id: 8, monitorName: "DP-2" }]
  })
  assert.deepEqual(ids(entries), [11, 12, 13, 14, 15])
})

test("AC-WS-07 : un invite dont l'ecran est inconnu n'apparait sur aucune barre", () => {
  const entries = Model.workspaceEntries({
    block: 0, slots: 10, monitorName: "",
    workspaces: [{ id: 14, monitorName: "" }]
  })
  assert.deepEqual(ids(entries), [1, 2, 3, 4, 5])
})

test("AC-WS-07 : les workspaces speciaux (id <= 0) sont ignores", () => {
  const entries = Model.workspaceEntries({
    block: 0, slots: 10, monitorName: "DP-2",
    workspaces: [{ id: -98, monitorName: "DP-2" }, { id: 0, monitorName: "DP-2" }]
  })
  assert.deepEqual(ids(entries), [1, 2, 3, 4, 5])
})

test("AC-WS-07 : un workspace ne figure qu'une fois, meme liste deux fois", () => {
  const entries = Model.workspaceEntries({
    block: 0, slots: 10, monitorName: "DP-2",
    workspaces: [{ id: 3, monitorName: "DP-2" }, { id: 7, monitorName: "DP-2" }, { id: 7, monitorName: "DP-2" }]
  })
  assert.deepEqual(ids(entries), [1, 2, 3, 4, 5, 7])
})
