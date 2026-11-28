# Radball Anzeigetafel

Empfängt den Spielstand der Kivy-Regie im lokalen Netzwerk und zeigt Spiel, Spielzeit und Ergebnis an. Optional kann die Tafel eine Turnierübersicht im Kiosk-Modus anzeigen. Die Hallenanzeige benötigt für den Livebetrieb kein Internet.

## Download

Fertige Dateien gibt es im [GitHub-Release](https://github.com/radeddi/Anzeigetafel/releases/latest):

- **Raspberry Pi OS / Debian:** `radball-anzeige_*_all.deb`
- **Linux x86_64:** `Radball-Anzeige-*-Linux-x86_64.tar.gz`
- **Windows x64:** `Radball-Anzeige-*-Windows-x64.exe`
- **Python 3.9+:** `Radball-Anzeige-*.pyz`

Beim Raspberry Pi sorgt das Debian-Paket für den Menüeintrag und den Start nach der Desktop-Anmeldung. Installiere es per Doppelklick im Dateimanager oder mit `sudo apt install ./radball-anzeige_*_all.deb`.

## Netzwerk

Regie und Tafel müssen im selben WLAN/LAN sein; WLAN-Geräteisolation verhindert die Geräteerkennung. Standardmäßig empfängt die Tafel Spielpakete auf UDP-Port `5005` und die Geräteerkennung auf UDP-Port `5006`. Ports und Anzeigeprofil können über Umgebungsvariablen konfiguriert werden; Details stehen in `client.py` und `hall_screen.py`.

## Entwicklung und Tests

```sh
python3 -m unittest -v test_hall_screen.py
```
