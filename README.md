# Mouse Light & Battery

A small Pop!_OS/Linux desktop app for the **RGB518 / model 518** mouse tested with a YJX USB cable and 2.4 GHz receiver. It reads battery percentage and charging state, sets Off / Steady / Breathing light modes, and configures the two side buttons for games. A low-battery desktop notification appears at 20% or below while the app stays open.

## Start

The app needs Linux, Python 3, PyGObject/GTK 3, `pkexec`, `setfacl`, `systemd-hwdb`, and `udevadm` for the optional game-key rule. These were present on the Pop!_OS machine used for development.

1. Check that your mouse is the **RGB518 / model 518**. Other YJX mice share the same USB IDs; this protocol has only been verified on this model.
2. Plug in the cable and/or receiver. Run `python3 detect.py` to list their serials. This command only inspects USB descriptors.
3. Copy `mouse-profile.example.json` to `mouse-profile.json`, replace the two placeholders with your own serials, and save it. The personal profile is ignored by Git. Leave a serial blank if you use only one connection.
4. Run `./launch.sh` from this folder.

The first time, click **Grant access** and complete the system authorization prompt. This gives your account access to the mouse's vendor HID interface for the current plug-in session. After unplugging or rebooting, click **Grant access** again. The app does not request access to the keyboard or pointer interfaces.

With the cable and receiver connected together, **USB cable** is selected first. Use **Read through** to check the receiver's reading if the wired reading seems wrong. Click **Refresh** after moving or waking the mouse.

## Light control

The direct light command comes from the [documented YJX protocol](https://github.com/JoaoBoscoDuarte/rs7-linux/blob/main/docs/PROTOCOL.md). It was tested live on one RGB518 through both the USB cable and 2.4 GHz receiver. The receiver confirmed Off (mode 0), Steady (mode 1), and Breathing (mode 2), and the breathing effect was visually confirmed. Choose a mode under **Mouse light** and click **Apply**. The underside red / colorful / off switch can make the visible light differ from the reported software mode. The app never rewrites the mouse's full DPI/settings block or sets an arbitrary RGB color.

## Side buttons for games

Click **Side buttons**. Pick a separate keyboard key for the Back and Front side buttons, then click **Save to mouse**. The mapping is stored in the mouse, so the app does not need to stay open while gaming. You can choose F1–F24, letters, digits, and several common keys. You can also choose Mouse 4/5, Disabled, or Factory for either button. **Factory buttons** resets both side buttons to their original factory mapping.

The key picker is a bordered, searchable list that stays within a short scroll area. On the tested model, the physical Back button corresponds to button table slot 4 / scan code `90004`, and Front corresponds to slot 5 / scan code `90005`. The app uses that physical order for both mouse storage and its Linux game-key rule. The initial suggested pair is **Front F9, Back F10**. After changing keys for wireless play, use **Save to mouse**, then **Apply game keys in Linux**, and reconnect the dongle.

With both connections present, Side buttons saves through USB. Unplug the cable to read or write through the receiver. The receiver can report an older button table while the mouse is in wired mode; test the actual wireless button presses with the cable unplugged.

To test, click the test area in the Side buttons window and press each physical side button. On the tested mouse, the wired mapping survived a USB reconnect. The test area records recent keyboard and mouse inputs.

For the tested firmware, **Apply game keys in Linux** adds a system input rule for the two physical side buttons. F9/F10 were confirmed as separate game inputs over the dongle after this rule was installed. The rule can be updated from the app and runs independently of the app. **Remove Linux rule** removes it. The Linux rule accepts F1–F24, letters, digits, Space, Tab, Enter, and Escape; the mouse's own mapping menu has a few additional choices. The rule matches this YJX mouse's input device names and maps physical Button 4/5 scan codes to the chosen keys; no other mouse buttons are changed. If a change does not take effect immediately, reconnect the dongle and grant HID access again in the app. If your game reserves F9/F10, choose a different pair, save to the mouse, and apply the Linux rule again.

The battery and current light-mode reads follow [PeriHub's YJX protocol notes](https://github.com/hex-dump/perihub/blob/main/docs/protocols/yjx-mice.md). The receiver can show an older wireless state while the cable is connected. Compare the two sources if a wired reading seems wrong.

## Test

`python3 -m unittest -v` runs the protocol tests without touching the mouse.
