#!/bin/bash
# Garde-fou : local.osd reste l'OSD natif plus une seule personnalisation.
#
# local.osd est un clone de omarchy.osd (`clonedFrom`) : `shell.summon("omarchy.osd")`
# et l'IPC `osd` aboutissent chez lui. Sa seule différence est
# `suppressedByBarGauge()`, appelée en tête de `show()` : le volume ne s'affiche
# pas en OSD, la barre local.menubar porte déjà sa jauge. Voir local.osd/UPSTREAM.md.
#
# Ce test échoue quand une mise à jour d'Omarchy fait dériver le clone
# (resynchroniser), ou quand le service media cesse d'envoyer le volume sous la
# forme que le filtre reconnaît (icône `volume-*` avec une valeur).
#
# Lancement : bash tests/omarchy-osd-clone.test.sh [dossier-du-clone]
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
CLONE=${1:-"$ROOT/dot_config/omarchy/plugins/local.osd"}
HOST="${OMARCHY_PATH:-/usr/share/omarchy}/shell"
NATIVE="$HOST/plugins/osd"
MEDIA="$HOST/plugins/services/media"

PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
ko() { FAIL=$((FAIL + 1)); printf 'FAIL %s\n%s\n' "$1" "$2"; }

if [[ ! -d "$NATIVE" ]]; then
  printf 'skip hôte introuvable : %s\n' "$NATIVE"
  exit 0
fi

# --- Le clone colle au natif ---------------------------------------------------

if cmp -s "$CLONE/OsdModel.js" "$NATIVE/OsdModel.js"; then
  ok "OsdModel.js : copie conforme du natif"
else
  ko "OsdModel.js : copie conforme du natif" "  l'hôte a changé : resynchroniser (local.osd/UPSTREAM.md)"
fi

# Retirer la personnalisation doit redonner le natif à l'octet près.
stripped=$(python3 -I - "$CLONE/Osd.qml" <<'PY'
import re, sys
s = open(sys.argv[1], encoding="utf-8").read()
s = re.sub(r"  // Seule difference avec l'OSD d'origine.*?\n  }\n\n", "", s, count=1, flags=re.S)
s = s.replace("    if (suppressedByBarGauge(iconName, rawValue)) return\n\n", "", 1)
sys.stdout.write(s)
PY
)
if [[ "$stripped" == "$(cat "$NATIVE/Osd.qml")" ]]; then
  ok "Osd.qml : natif + la seule personnalisation"
else
  ko "Osd.qml : natif + la seule personnalisation" \
    "  l'écart dépasse le filtre de volume : resynchroniser (local.osd/UPSTREAM.md)"
fi

# --- La personnalisation est en place ----------------------------------------

if grep -qF 'function suppressedByBarGauge(iconName, rawValue)' "$CLONE/Osd.qml" \
  && grep -A1 -F 'function show(iconName' "$CLONE/Osd.qml" | grep -qF 'if (suppressedByBarGauge(iconName, rawValue)) return'; then
  ok "Osd.qml : show() commence par le filtre de volume"
else
  ko "Osd.qml : show() commence par le filtre de volume" "  filtre absent ou déplacé"
fi

# --- L'hôte envoie toujours le volume sous la forme filtrée -------------------

if grep -qF 'shell.summon("omarchy.osd"' "$MEDIA/Service.qml" \
  && grep -qE 'return .*"volume-muted" : "volume-high"' "$MEDIA/MediaModel.js" \
  && grep -A6 -F 'shell.summon("omarchy.osd"' "$MEDIA/Service.qml" | grep -qF 'value: String(step.percent)'; then
  ok "hôte : le volume arrive en icône volume-* avec une valeur"
else
  ko "hôte : le volume arrive en icône volume-* avec une valeur" \
    "  le payload du service media a changé : revoir suppressedByBarGauge()"
fi

printf '\n%d ok, %d échec(s)\n' "$PASS" "$FAIL"
[[ $FAIL -eq 0 ]]
