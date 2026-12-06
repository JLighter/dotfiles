#!/bin/bash
# Garde-fou : le switcher de workspaces de local.menubar lit l'état que tient
# le réconciliateur natif d'Omarchy.
#
# Depuis la 4.5, Omarchy découpe les workspaces par écran
# (default/hypr/monitor-workspaces.lua) et écrit l'attribution bloc/écran dans
# un fichier d'état. local.menubar/Workspaces.qml relit ce fichier pour ne
# montrer que le bloc de son écran. La 4.6 a déplacé ce fichier
# (`omarchy/monitor-workspaces` -> `omarchy/monitors/workspaces`) sans bruit :
# la barre lisait un fichier absent et montrait les workspaces de tous les
# écrans.
#
# Ce test échoue quand le chemin lu par la barre ou la taille de bloc ne sont
# plus ceux du réconciliateur installé.
#
# Lancement : bash tests/omarchy-menubar-workspaces.test.sh
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
WIDGET="$ROOT/dot_config/omarchy/plugins/local.menubar/Workspaces.qml"
LUA="${OMARCHY_PATH:-/usr/share/omarchy}/default/hypr/monitor-workspaces.lua"

PASS=0
FAIL=0

ok() { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
ko() { FAIL=$((FAIL + 1)); printf 'FAIL %s\n%s\n' "$1" "$2"; }

if [[ ! -f "$LUA" ]]; then
  printf 'skip réconciliateur introuvable : %s\n' "$LUA"
  exit 0
fi

# Chemin relatif à l'état XDG, des deux côtés :
#   lua : STATE_DIR = paths.state_home .. "/omarchy/monitors" ; STATE_FILE = STATE_DIR .. "/workspaces"
#   qml : path: (...XDG_STATE_HOME... "/.local/state") + "/omarchy/monitors/workspaces"
state_dir=$(grep -oP '^local STATE_DIR = paths\.state_home \.\. "\K[^"]+' "$LUA")
state_file=$(grep -oP '^local STATE_FILE = STATE_DIR \.\. "\K[^"]+' "$LUA")
host_path="$state_dir$state_file"
bar_path=$(grep -oP '\+ "\K/omarchy/[^"]+(?="\s*$)' "$WIDGET" | head -1)

if [[ -z "$state_dir" || -z "$state_file" ]]; then
  ko "réconciliateur : STATE_DIR et STATE_FILE lisibles" \
    "  la déclaration a changé de forme dans $LUA : relire le fichier et adapter ce test"
elif [[ "$bar_path" == "$host_path" ]]; then
  ok "Workspaces.qml lit l'état du réconciliateur ($host_path)"
else
  ko "Workspaces.qml lit l'état du réconciliateur" \
    "  barre : '${bar_path:-introuvable}' ; hôte : '$host_path'"
fi

# Le cas que le test doit refuser : l'ancien chemin de la 4.5.
if [[ "$bar_path" != "/omarchy/monitor-workspaces" ]]; then
  ok "Workspaces.qml ne lit plus le chemin de la 4.5"
else
  ko "Workspaces.qml ne lit plus le chemin de la 4.5" "  /omarchy/monitor-workspaces n'existe plus depuis la 4.6"
fi

host_slots=$(grep -oP '^local SLOTS = \K[0-9]+' "$LUA")
bar_slots=$(grep -oP 'readonly property int slots: \K[0-9]+' "$WIDGET")
if [[ -n "$host_slots" && "$host_slots" == "$bar_slots" ]]; then
  ok "taille de bloc : $bar_slots, comme SLOTS"
else
  ko "taille de bloc égale à SLOTS" "  barre : '${bar_slots:-?}' ; hôte : '${host_slots:-?}'"
fi

printf '\n%d ok, %d échec(s)\n' "$PASS" "$FAIL"
[[ $FAIL -eq 0 ]]
