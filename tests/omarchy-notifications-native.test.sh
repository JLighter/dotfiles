#!/bin/bash
# Garde-fou : les notifications passent par le service natif d'Omarchy 4.5.
#
# La 4.5 a réécrit `omarchy.notifications` (piles par expéditeur, DND,
# historique en live/history/quiet.json). Le plugin `local.notifications`
# s'accrochait aux internes de la 4.0 (`popupModel`, `liveRefs`,
# `archivePopupFileFor`) et à un historique fichier par fichier : il est retiré.
# La cloche de `local.menubar` devient un simple bouton qui pilote le natif :
#   clic gauche  → `omarchy-shell notifications showHistory` (rejoue les dernières)
#   clic droit   → Ne pas déranger, par le proxy `setDoNotDisturb`
#   clic milieu  → `omarchy-shell notifications dismissAll`
#
# Le proxy de service remis aux barres n'expose que `doNotDisturb` et
# `setDoNotDisturb` (shell.qml) : le reste passe par l'IPC du service.
#
# Lancement : bash tests/omarchy-notifications-native.test.sh
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
PLUGINS="$ROOT/dot_config/omarchy/plugins"
SHELL_JSON="$ROOT/dot_config/omarchy/private_shell.json"
BELL=${BELL:-"$PLUGINS/local.menubar/Notifications.qml"}
HOST="${OMARCHY_PATH:-/usr/share/omarchy}/shell"

PASS=0
FAIL=0
SKIP=0

ok() { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
ko() { FAIL=$((FAIL + 1)); printf 'FAIL %s\n%s\n' "$1" "$2"; }
skip() { SKIP=$((SKIP + 1)); printf 'skip %s\n' "$1"; }

# --- Ce qui ne doit plus exister ---------------------------------------------

if [[ -e "$PLUGINS/local.notifications" ]]; then
  ko "local.notifications : le plugin est retiré du dépôt" "  $PLUGINS/local.notifications existe encore"
else
  ok "local.notifications : le plugin est retiré du dépôt"
fi

refs=$(grep -rnF 'local.notifications' "$PLUGINS" 2>/dev/null)
if [[ -n "$refs" ]]; then
  ko "plugins : aucune référence à local.notifications" "$refs"
else
  ok "plugins : aucune référence à local.notifications"
fi

if grep -qF '"local.notifications"' "$SHELL_JSON"; then
  ko "shell.json : local.notifications n'est plus activé" "  $SHELL_JSON le liste encore"
else
  ok "shell.json : local.notifications n'est plus activé"
fi

# Le code de la cloche, sans ses commentaires : une mention en commentaire ne
# doit ni faire échouer ni faire passer un test.
code() { grep -vE '^\s*//' "$BELL" | sed -E 's://.*$::'; }

# Internes de la 4.0, absents en 4.5 : les appeler échoue en silence.
stale=$(code | grep -nE 'popupModel|clearPopups|liveRefs|serviceFor\(|\bstore\.')
if [[ -n "$stale" ]]; then
  ko "cloche : n'appelle plus l'archive ni les internes de la 4.0" "$stale"
else
  ok "cloche : n'appelle plus l'archive ni les internes de la 4.0"
fi

# --- Ce que la cloche doit faire ----------------------------------------------

for call in 'omarchy-shell notifications showHistory' 'omarchy-shell notifications dismissAll' 'setDoNotDisturb('; do
  if code | grep -qF "$call"; then
    ok "cloche : appelle $call"
  else
    ko "cloche : appelle $call" "  absent de $BELL"
  fi
done

# Chaque bouton fait ce que l'utilisateur a choisi, et seulement cela.
buttons=$(code | grep -A4 -F 'onClicked: function(mouse)')
expect_button() { # <libellé> <motif>
  if grep -qE "$2" <<<"$buttons"; then ok "cloche : $1"; else ko "cloche : $1" "$buttons"; fi
}
expect_button "clic droit → Ne pas déranger" 'Qt\.RightButton\) root\.toggleDnd\(\)'
expect_button "clic milieu → tout effacer" 'Qt\.MiddleButton\) root\.dismissAll\(\)'
expect_button "clic gauche → rejouer l'historique" 'else root\.showHistory\(\)'

# --- L'hôte offre toujours ce contrat -----------------------------------------
# Échoue quand une mise à jour d'Omarchy retire l'une des portes utilisées.

NATIVE="$HOST/plugins/notifications/Service.qml"
if [[ ! -f "$NATIVE" ]]; then
  skip "hôte : $NATIVE introuvable"
else
  # Les méthodes doivent vivre dans le gestionnaire que vise la cloche.
  ipc=$(awk '/ShellIpc \{/ { block = ""; inside = 1 } inside { block = block $0 "\n" }
             inside && /^  \}/ { if (block ~ /target: "notifications"/) printf "%s", block; inside = 0 }' "$NATIVE")
  for method in 'function showHistory()' 'function dismissAll()'; do
    if grep -qF "$method" <<<"$ipc"; then
      ok "hôte : l'IPC notifications expose $method"
    else
      ko "hôte : l'IPC notifications expose $method" "  absent de $NATIVE"
    fi
  done
  if grep -qF '_setDoNotDisturb' "$HOST/shell.qml"; then
    ok "hôte : le proxy de service des barres expose setDoNotDisturb"
  else
    ko "hôte : le proxy de service des barres expose setDoNotDisturb" "  absent de $HOST/shell.qml"
  fi
  allowed=$(grep -A3 -F 'function pluginFirstPartyServiceFor' "$HOST/shell.qml" | grep -F 'var allowed')
  if grep -qF '"omarchy.notifications"' <<<"$allowed"; then
    ok "hôte : une barre peut joindre omarchy.notifications par le proxy"
  else
    ko "hôte : une barre peut joindre omarchy.notifications par le proxy" "  ${allowed:-liste autorisée introuvable}"
  fi
fi

printf '\n%d ok, %d échec(s), %d sauté(s)\n' "$PASS" "$FAIL" "$SKIP"
[[ $FAIL -eq 0 ]]
