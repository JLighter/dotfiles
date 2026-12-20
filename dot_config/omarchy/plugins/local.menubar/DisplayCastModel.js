.pragma library

// Logique pure du bouton de diffusion vers la tele : rien ici ne touche a QML
// ni a tv-cast, donc tout se teste avec un simple `node --test tests/`.
//
// Le panneau d'affichage lit `tv-cast state`, qui repond sans interroger la
// tele : {"configured": bool, "monitor": "DP-3" | null, "playing": bool}.
// `playing` passe a true quand la tele lit le flux : avant, la diffusion
// demarre (la tele examine le flux, ou attend qu'on l'autorise).

function noButton() {
  return { available: false, monitor: "", playing: false }
}

// Toute sortie qui n'est pas l'objet attendu vaut "pas de bouton" : binaire
// absent, machine sans tele configuree, ou message d'erreur a la place du JSON.
// `configured` et `playing` doivent etre le booleen true, pas une valeur qui y
// ressemble.
function parseState(raw) {
  var parsed = null
  try {
    parsed = JSON.parse(String(raw === null || raw === undefined ? "" : raw).trim())
  } catch (e) {
    return noButton()
  }

  if (!parsed || typeof parsed !== "object" || Array.isArray(parsed) || parsed.configured !== true)
    return noButton()

  var monitor = typeof parsed.monitor === "string" ? parsed.monitor : ""
  return { available: true, monitor: monitor, playing: monitor !== "" && parsed.playing === true }
}

// Colonnes d'une ligne d'ecran, dans l'ordre ou elles se lisent : les fleches
// horizontales suivent ce que l'oeil voit. Sans tele configuree la colonne de
// diffusion n'existe pas (-1) et les deux autres gardent leur place d'origine.
function columns(castAvailable) {
  return castAvailable
    ? { power: 0, cast: 1, primary: 2, count: 3 }
    : { power: 0, cast: -1, primary: 1, count: 2 }
}

// Les colonnes se renumerotent quand celle de diffusion apparait ou disparait.
// Le curseur clavier suit son bouton, pas son numero : sinon Entree, pose sur
// l'etoile, lancerait une diffusion. Un bouton qui n'existe plus rend la main
// a l'allumage.
function remapColumn(column, before, after) {
  if (column === before.primary) return after.primary
  if (column === before.cast && after.cast >= 0) return after.cast
  return after.power
}

// Une diffusion annoncee que la tele ne lit pas encore.
function castStarting(castMonitor, playing) {
  return castMonitor !== "" && !playing
}

// Ce que montre le bouton de l'ecran `name`. Une bascule en vol dans ce
// panneau prime : tant que tv-cast n'a pas rendu la main, l'etat lu juste avant
// ne fait plus foi. L'ecran diffuse garde son bouton d'arret meme eteint.
function castStatus(name, enabled, castMonitor, pendingMonitor, playing) {
  if (pendingMonitor !== "" && pendingMonitor === name) return "pending"
  if (castMonitor !== "" && castMonitor === name) return playing ? "casting" : "starting"
  if (!enabled) return "unavailable"
  return "idle"
}

// Ce que fait un clic sur le bouton : "toggle" (lancer, arreter, changer
// d'ecran), "cancel" (arreter une diffusion que la tele ne lit pas encore) ou
// "none". tv-cast ne mene qu'une diffusion a la fois :
//   - `busy` : le panneau a une bascule en vol ; seul l'ecran concerne repond,
//     pour annuler. La tele peut attendre une autorisation plus d'une minute.
//   - `starting` : une diffusion lancee ailleurs (un terminal) demarre ; meme
//     regle, seul son bouton repond.
function castGesture(status, busy, starting) {
  if (status === "pending" || status === "starting") return "cancel"
  if (busy || starting) return "none"
  if (status === "idle" || status === "casting") return "toggle"
  return "none"
}

// Le bouton parait actif exactement quand un clic fait quelque chose.
function canCast(status, busy, starting) {
  return castGesture(status, busy, starting) !== "none"
}

// AC-TV-14. Le releve periodique des ecrans lit leur luminosite en DDC, et
// chaque lecture fige la capture de l'ecran un tiers de seconde : mesure faite,
// c'est ce qui donnait des images figees sur la tele. Il s'arrete donc tant
// qu'une diffusion tourne, quel que soit l'ecran diffuse.
function pollsDisplays(castMonitor) {
  return castMonitor === ""
}

function castHint(status) {
  if (status === "idle") return "Cast this screen to the TV"
  if (status === "casting") return "Stop casting to the TV"
  if (status === "starting") return "Waiting for the TV — click to cancel"
  if (status === "pending") return "Talking to the TV — click to cancel"
  if (status === "unavailable") return "Turn this screen on first"
  return ""
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    parseState: parseState,
    columns: columns,
    remapColumn: remapColumn,
    castStarting: castStarting,
    castStatus: castStatus,
    castGesture: castGesture,
    canCast: canCast,
    pollsDisplays: pollsDisplays,
    castHint: castHint
  }
}
