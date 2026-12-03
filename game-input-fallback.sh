#!/usr/bin/env bash
# Optional system-level remap when model 518 ignores its stored side-button table.
# Run as root through pkexec/sudo only after confirming the physical buttons still
# emit mouse Button 4 and Button 5. The rule is limited to the YJX USB IDs.
set -euo pipefail

rule=/etc/udev/hwdb.d/70-rgb518-game-keys.hwdb
udev_rule=/etc/udev/rules.d/71-rgb518-game-keys.rules
mode=${1:-}

valid_key() {
  [[ $1 =~ ^(f([1-9]|1[0-9]|2[0-4])|[a-z0-9]|space|tab|enter|esc)$ ]]
}

if [[ $mode == install ]]; then
  back=${2:-}
  front=${3:-}
  if ! valid_key "$back" || ! valid_key "$front" || [[ $back == "$front" ]]; then
    echo 'Use two different keys: f1-f24, a-z, 0-9, space, tab, enter, or esc.' >&2
    exit 2
  fi
  install -d -m 0755 /etc/udev/hwdb.d
  cat > "$rule" <<EOF
# Model 518, physical side buttons to game-bindable keys.
evdev:input:b0003vA8A4p2255*
 KEYBOARD_KEY_90004=$back
 KEYBOARD_KEY_90005=$front

evdev:input:b0003vA8A5p2255*
 KEYBOARD_KEY_90004=$back
 KEYBOARD_KEY_90005=$front
EOF
  chmod 0644 "$rule"
  cat > "$udev_rule" <<'EOF'
# Mouse input nodes need the keyboard builtin to apply KEYBOARD_KEY mappings.
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="YJX-CHIP USB MOUSE Mouse", IMPORT{builtin}="hwdb --subsystem=input --lookup-prefix=evdev:", RUN{builtin}+="keyboard"
SUBSYSTEM=="input", KERNEL=="event*", ATTRS{name}=="YJX-CHIP USB Receiver Mouse", IMPORT{builtin}="hwdb --subsystem=input --lookup-prefix=evdev:", RUN{builtin}+="keyboard"
EOF
  chmod 0644 "$udev_rule"
elif [[ $mode == remove ]]; then
  if [[ -e $rule ]]; then
    unlink "$rule"
  fi
  if [[ -e $udev_rule ]]; then
    unlink "$udev_rule"
  fi
else
  echo 'Usage: game-input-fallback.sh install <back-key> <front-key> | remove' >&2
  exit 2
fi

systemd-hwdb update
udevadm control --reload
for vendor in a8a4 a8a5; do
  udevadm trigger --subsystem-match=input --property-match="ID_VENDOR_ID=$vendor" \
    --property-match=ID_MODEL_ID=2255 --action=change --settle
done
