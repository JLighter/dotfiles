# On-screen display

Cloned from `omarchy.osd`.

Source: `/usr/share/omarchy/shell/plugins/osd`

The original remains built into Omarchy. Remove this plugin directory or swap
your bar entry back to `omarchy.osd` whenever you want to return to the built-in.

## Resynchronisation

Dernière : **2026-12-06**, contre Omarchy `4.6.0`. Précédentes : 2026-11-05,
contre `4.5.0` ; 2026-08-15, contre `4.0.0.alpha`.

La méthode : recopier `Osd.qml` et `OsdModel.js` depuis le natif, puis
réappliquer la seule personnalisation ci-dessous. Ne pas fusionner à la main —
l'amont refond régulièrement le dimensionnement de la carte, et un merge
conserverait des largeurs mortes.

### La seule personnalisation

`suppressedByBarGauge()` dans `Osd.qml`, appelée en tête de `show()` : le volume
ne s'affiche pas en OSD, la barre `local.menubar` porte déjà sa propre jauge. Le
filtre ne vise que les notifications de niveau (icône `volume-*` **avec** un
pourcentage) ; le changement de périphérique de sortie n'envoie qu'un message et
continue de passer, comme la luminosité, le micro et le touchpad.

`OsdModel.js` est une copie conforme du natif — aucune personnalisation.

### Ce que la resynchro 4.6.0 a rapporté

- Une seule ligne amont : `import Quickshell.Io` retiré d'`Osd.qml`, qui ne
  s'en servait plus. Le filtre n'en dépend pas. `OsdModel.js` est inchangé.
- Aide mécanique : `git merge-file --diff3` entre le clone, `Osd.qml` du tag
  `v4.5.0` et le natif installé — aucun conflit.

### Ce que la resynchro 4.5.0 a rapporté

- Nombres et pourcentages formatés selon la langue du bureau
  (`Commons.I18n.formatNumber`), passés à `OsdModel.stateForShow`.
- Le volume n'arrive plus seulement par l'IPC `osd` : depuis la 4.5, les touches
  volume sont des raccourcis globaux du shell, et le service `media` appelle
  directement `shell.summon("omarchy.osd", …)`. `resolveEnabledId` redirige cet
  appel vers ce clone (`clonedFrom`), et le payload garde la forme que le filtre
  reconnaît (`icon: volume-high|volume-muted`, `value` renseignée).
- L'OSD natif reste chargé à côté (plugin first-party) : le journal du shell
  signale que son gestionnaire IPC `osd` « ne sera pas utilisé ». C'est attendu.

### Garde-fou

`tests/omarchy-osd-clone.test.sh` échoue si `OsdModel.js` diverge du natif, si
`Osd.qml` diffère d'autre chose que du filtre, si le filtre n'ouvre plus
`show()`, ou si le service `media` change la forme du payload de volume.

### Ce que la resynchro du 2026-08-15 avait rapporté

- Dimensionnement de la carte par colonnes mesurées (`TextMetrics`) au lieu de
  largeurs fixes : le padding reste égal quel que soit le glyphe ou le message.
- Colonne d'icône calée sur l'encre du glyphe et non sur sa chasse, épinglée au
  glyphe le plus large (`widestIcon`) pour que la barre ne saute plus quand
  l'icône change de seuil.
- Nouveaux glyphes `reboot`, `shutdown`, `logout` ; glyphe `touch` corrigé.
- Animation de la barre de progression, et mise à jour de l'état avant ouverture
  pour qu'un OSD neuf démarre à sa valeur.

Pour mesurer la dérive avant la prochaine resynchro :

```bash
diff ~/.config/omarchy/plugins/local.osd/Osd.qml \
     /usr/share/omarchy/shell/plugins/osd/Osd.qml
```

Elle doit valoir 13 lignes — la personnalisation et rien d'autre.
