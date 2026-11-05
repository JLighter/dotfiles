#!/bin/bash
# Règle udev du Keychron K3 HE : Keychron Launcher (WebHID) doit pouvoir ouvrir
# le canal de configuration du clavier, et rien d'autre.
#
# Le clavier (3434:0e31, filaire) expose quatre interfaces hidraw. Seule la 01
# porte l'usage page 0xFF60, celle du canal de configuration. udev ne lui donne
# que le tag `seat` : l'utilisateur ne peut pas l'ouvrir et le launcher reste sur
# « HID Device Connected ». Contexte : omacom/omarchy#11036.
#
# Le test passe chaque hidraw présent au vrai moteur (`udevadm test`, sans root),
# règles du dépôt chargées par --extra-rules-dir : elles masquent la copie de
# /etc/udev/rules.d qui porte le même nom. Sans le clavier branché, ces
# vérifications sont sautées et seules restent la syntaxe et la numérotation.
#
# Limites : seuls les hidraw branchés sont évalués. Une règle qui viserait aussi
# d'autres modèles Keychron, ou d'autres sous-systèmes que hidraw, passerait
# tant qu'aucun de ces périphériques n'est présent.
#
# Lancement : bash tests/udev-keychron.test.sh
set -u

ROOT=$(cd "$(dirname "$0")/.." && pwd)
RULES_DIR="$ROOT/system/udev"
RULE="$RULES_DIR/70-keychron-k3-he.rules"

PASS=0
FAIL=0
SKIP=0

ok() { PASS=$((PASS + 1)); printf 'ok   %s\n' "$1"; }
ko() { FAIL=$((FAIL + 1)); printf 'FAIL %s\n%s\n' "$1" "$2"; }
skip() { SKIP=$((SKIP + 1)); printf 'skip %s\n' "$1"; }

summary() {
  printf '\n%d ok, %d échec(s), %d sauté(s)\n' "$PASS" "$FAIL" "$SKIP"
  ((FAIL == 0))
}

# ── Présence ─────────────────────────────────────────────────────────────────
if [[ ! -f $RULE ]]; then
  ko "la règle existe" "absente : $RULE"
  summary
  exit
fi
ok "la règle existe"

if ! command -v udevadm >/dev/null 2>&1; then
  skip "udevadm absent : rien d'autre n'est vérifiable"
  summary
  exit
fi

# ── Syntaxe ──────────────────────────────────────────────────────────────────
if out=$(udevadm verify --no-summary "$RULE" 2>&1); then
  ok "udevadm verify accepte la règle"
else
  ko "udevadm verify accepte la règle" "$out"
fi

# ── Numérotation ─────────────────────────────────────────────────────────────
# Le tag uaccess n'ouvre l'accès que s'il est posé avant 73-seat-late.rules, qui
# applique l'ACL. Le moteur ne le vérifie pas toujours ci-dessous : la copie
# installée dans /etc, si elle porte un autre nom, poserait le tag à sa place.
num=$(basename "$RULE" | grep -oE '^[0-9]+')
if [[ -n $num ]] && ((10#$num < 73)); then
  ok "numérotée avant 73-seat-late ($num)"
else
  ko "numérotée avant 73-seat-late" "préfixe : ${num:-aucun}"
fi

# ── Moteur udev, périphériques réels ─────────────────────────────────────────
# Sortie de `udevadm test` pour un hidraw, avec les règles du dépôt.
engine() { # <nom hidraw>
  udevadm test --action=change --extra-rules-dir="$RULES_DIR" \
    "/sys/class/hidraw/$1" 2>&1
}

# Lignes d'exécution venant des règles du dépôt.
from_repo() { # <sortie engine>
  grep -F "$RULES_DIR/" <<<"$1" | grep -F ': ' | grep -v 'Reading rules file'
}

# Interface de configuration : HID 3434:0e31, interface USB 01.
target=""
for d in /sys/class/hidraw/hidraw*; do
  [[ -e $d ]] || continue
  dev=$(readlink -f "$d/device")
  grep -qx 'HID_ID=0003:00003434:00000E31' "$dev/uevent" 2>/dev/null || continue
  [[ $(cat "$dev/../bInterfaceNumber" 2>/dev/null) == 01 ]] && target=$(basename "$d")
done

if [[ -z $target ]]; then
  skip "Keychron K3 HE non branché en USB : moteur udev non vérifié"
  summary
  exit
fi

out=$(engine "$target")
repo=$(from_repo "$out")

if grep -qE '^\s*CURRENT_TAGS=.*:uaccess:' <<<"$out" \
  && grep -qE 'RUN\{builtin\}\+="uaccess"' <<<"$out"; then
  ok "$target (K3 HE, interface 01) : tag uaccess et ACL de session appliqués"
else
  ko "$target (K3 HE, interface 01) : tag uaccess et ACL de session appliqués" \
    "$(grep -E 'CURRENT_TAGS=|uaccess' <<<"$out")"
fi

# Rien d'autre que l'accès de la session : aucune affectation hors MODE (sans
# droit pour les autres) et TAG uaccess. Interdit GROUP=, OWNER=, RUN+=…
extra=$(grep -vE ' (MODE="0[0-7][0-7]0"|TAG\+="uaccess")(:|$)' <<<"$repo")
if [[ -z $extra ]]; then
  ok "$target : aucun droit au-delà de la session"
else
  ko "$target : aucun droit au-delà de la session" "$extra"
fi

# Tous les autres hidraw présents : la règle du dépôt ne doit jamais s'appliquer.
for d in /sys/class/hidraw/hidraw*; do
  name=$(basename "$d")
  [[ $name == "$target" ]] && continue
  label="$name ($(grep -oP '^HID_NAME=\K.*' "$(readlink -f "$d/device")/uevent"))"
  repo=$(from_repo "$(engine "$name")")
  if [[ -z $repo ]]; then
    ok "inchangé : $label"
  else
    ko "inchangé : $label" "$repo"
  fi
done

summary
