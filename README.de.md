# Ideal Pro Home Assistant Integration

[English](README.md) | **Deutsch**

Dieses Repository enthält eine Custom Integration für Home Assistant, mit der sich Ideal-Pro-Geräte wie Luftreiniger direkt aus Home Assistant steuern und überwachen lassen. Die Steuerung läuft komplett lokal, ohne Cloud.

## Funktionen

*   **Lüftersteuerung**: Lüfterstufen `Quiet`, `Auto`, `Speed 1`, `Speed 2`, `Speed 3` und `Turbo`.
*   **Ein/Aus**: Gerät ein- und ausschalten. Die Integration kümmert sich selbst um das Umschalten des Gerätezustands.
*   **Zuverlässige Zustandssynchronisierung**:
    *   **Polling**: Der Gerätezustand wird alle 30 Sekunden in Home Assistant aktualisiert.
    *   **Wiederverbindung**: Wird das Gerät vom Strom getrennt, markiert Home Assistant es als `Nicht verfügbar` und verbindet sich automatisch neu, sobald es wieder erreichbar ist.
    *   **Bestätigung**: Befehle (z. B. Stufenwechsel) werden anhand der Geräteantwort geprüft, damit sicher ist, dass sie tatsächlich ausgeführt wurden.
*   **LED-Steuerung**: LED ein-/ausschalten und dimmen, entweder als Licht oder über genaue Stufen (`Aus`, `1`-`9`).
*   **Auto-Leistung**: Einstellen, wie schnell der Lüfter im Auto-Modus läuft (`0`-`9`), wie „Auto Settings“ in der App IDEALAIRPRO.
*   **Luftqualität**: PM2.5-Sensor auf Basis des eingebauten Partikelsensors (Gerätefeld `D`, in µg/m³ mit zwei Nachkommastellen).
*   **Einfache Einrichtung**: Über die Oberfläche von Home Assistant.

## Unterstützte Geräte

Die Integration ist für Ideal-Pro-Geräte gedacht (z. B. Luftreiniger AP30, AP40, AP60, AP80, AP140), die per TCP/IP auf Port `8899` kommunizieren. Den Status fragt sie mit einem „GD“-Handshake ab, eingeschaltet und ausgeschaltet wird mit dem Befehl „ON“.

## Installation

### Option 1: HACS (empfohlen)

1.  HACS in Home Assistant öffnen.
2.  **Integrationen** > Menü oben rechts (drei Punkte) > **Benutzerdefinierte Repositories**.
3.  Die URL dieses Repositorys eintragen.
4.  Kategorie: **Integration**.
5.  **Hinzufügen** -> **Herunterladen** klicken.
6.  Home Assistant neu starten.

### Option 2: Manuelle Installation

1.  Per File Editor oder SSH in das `config`-Verzeichnis von Home Assistant wechseln.
2.  Den Ordner `custom_components/idealpro` anlegen, falls er noch nicht existiert.
3.  Alle Dateien aus `custom_components/idealpro/` dieses Repositorys in diesen Ordner kopieren.
4.  Home Assistant neu starten.

### Einrichtung

1.  In Home Assistant **Einstellungen** -> **Geräte & Dienste** öffnen.
2.  Luftreiniger im Netzwerk erscheinen dort meist unter **Entdeckt**; auf **Hinzufügen** klicken.
3.  Sonst **+ Integration hinzufügen** klicken und nach „Ideal Pro“ suchen. Home Assistant durchsucht das Netzwerk und listet alle gefundenen Luftreiniger auf. Antwortet keiner, **IP-Adresse manuell eingeben** wählen (Port 8899 ist voreingestellt) oder **Neuen Luftreiniger einrichten** für einen, der noch nicht im WLAN ist (siehe unten).

Die Integration erkennt jeden Luftreiniger an seiner MAC-Adresse. Vergibt der Router eine neue IP-Adresse, findet Home Assistant den Luftreiniger von selbst wieder: über die DHCP-Erkennung oder indem es das Netzwerk durchsucht, sobald die alte Adresse nicht mehr antwortet. Entities, Verlauf und Automationen bleiben erhalten. **Neu konfigurieren** bietet zwei Optionen:

*   **IP-Adresse**: eine neue Adresse von Hand eintragen.
*   **WLAN**: den Luftreiniger in ein anderes WLAN umziehen, z. B. bevor der Router getauscht wird. Die Liste der Netze stammt aus dem Scan des Luftreinigers, mit Signalstärke. Der Luftreiniger startet danach neu. Mit einem falschen Passwort lässt er sich nur über ein Zurücksetzen des WLAN und die Hotspot-Einrichtung unten zurückholen.

### WLAN-Einrichtung ohne App

Ideal stellt die App IDEALAIRPRO und ihre Server ein. Luftreiniger, die schon im WLAN sind, laufen mit dieser Integration weiter: Sie spricht das Gerät lokal an und nutzt keine Cloud. Neue oder zurückgesetzte Luftreiniger lassen sich ohne App ins WLAN bringen.

Im Luftreiniger steckt ein WLAN-Modul HF-LPT120 von Hi-Flying (Modul-ID `IDEAL` nach dem Zurücksetzen, `IDEAL_NET` nach der Einrichtung per App). Es hat einen Einrichtungs-Hotspot, eine kleine Weboberfläche und ein Konfigurationsprotokoll über UDP-Port 48899, das kein Passwort braucht. Home Assistant nutzt dieses Protokoll für die Erkennung und den WLAN-Wechsel.

Ein zurückgesetzter Luftreiniger ist nur über seinen eigenen Hotspot erreichbar. Ein Schritt passiert deshalb außerhalb von Home Assistant: Ein Gerät muss sich mit dem Hotspot verbinden und die WLAN-Daten senden. Home Assistant zeigt diese Schritte unter **Neuen Luftreiniger einrichten** an.

1.  WLAN des Luftreinigers zurücksetzen. Die Tasten hängen vom Modell ab:
    *   **AP30 PRO / AP40 PRO:** Bei eingeschaltetem Luftreiniger und aktiviertem WLAN die **Schalt-Taste** und die **WLAN-Taste** gleichzeitig gedrückt halten, bis die Schalt-Taste **pink** blinkt. Weiter gedrückt halten, bis das pinke Blinken aufhört, erst dann loslassen.
    *   **AP60 PRO / AP80 PRO / AP140 PRO:** Netzstecker ziehen, die Taste **Quiet** gedrückt halten, den Stecker wieder einstecken und weiter gedrückt halten, bis die Luftqualitätsanzeige **pink** blinkt.
2.  Handy oder Computer mit dem offenen WLAN **`IDEAL`** verbinden. Dort ist der Luftreiniger unter `10.10.100.254` erreichbar.
3.  Die WLAN-Daten senden, auf einem der beiden Wege:
    *   **Browser (Handy):** `http://10.10.100.254` öffnen (Benutzer `admin`, Passwort `admin`).
        1.  Unter **STA Setting** auf **Scan** tippen, das eigene 2,4-GHz-WLAN wählen, das Passwort eingeben und **Save** tippen. Den Neustart bestätigen, nach dem die Seite fragt. Das Modul startet neu („Rebooting Successful!“), bleibt aber im AP-Modus.
        2.  Das Handy wieder mit `IDEAL` verbinden, falls es getrennt wurde, und die Seite neu laden. Unter **Work Mode** **AP mode** auf **STA mode** umstellen, **Save** tippen und den Neustart wieder bestätigen.
    *   **Skript (Computer):** Folgenden Befehl ausführen und das WLAN-Passwort eingeben, wenn danach gefragt wird. Das Skript braucht nur Python 3, keine weiteren Pakete:
        ```bash
        python3 tools/ideal_wifi_setup.py setup --ssid "MeinWLAN"
        ```
4.  Der Luftreiniger startet neu und verbindet sich mit dem WLAN. Handy oder Computer wieder mit dem eigenen WLAN verbinden. Home Assistant erkennt den Luftreiniger, oder unter **Neuen Luftreiniger einrichten** auf **Absenden** drücken, um nach ihm zu suchen.

Hinweise:

*   Das Modul kann nur 2,4-GHz-Netze und kein WEP. Voreingestellt ist WPA2-PSK; das Skript kennt außerdem `--auth WPAPSK` und `--auth OPEN`. Passwörter mit Komma werden abgelehnt, weil die kommagetrennte Befehlssyntax des Moduls sie zerteilen könnte.
*   Weitere Skript-Befehle: `discover` listet alle Luftreiniger im aktuellen Netz auf, `info --host <ip>` zeigt die WLAN-Einstellungen an (nur lesend; das gespeicherte Passwort wird nie ausgelesen), `scan --host <ip>` listet die Netze auf, die der Luftreiniger sieht.
*   Vollständig getestet mit einem AP40 PRO (Modul-Firmware 2.0.10), per Skript und per Browser.
*   Taucht das WLAN `IDEAL` nach dem Zurücksetzen nicht auf, prüfen, ob das WLAN aktiviert ist:
    *   **AP30 PRO / AP40 PRO:** Bei eingeschaltetem Luftreiniger die **WLAN-Taste** antippen. Die Schalt-Taste blinkt blau (WLAN an) oder weiß (aus); während sie blinkt, die WLAN-Taste noch einmal antippen, um das WLAN ein- oder auszuschalten.
    *   **AP60 PRO / AP80 PRO / AP140 PRO:** Bei eingestecktem, ausgeschaltetem Luftreiniger die Taste **Quiet** gedrückt halten, bis die Luftqualitätsanzeige blinkt. Blinkt sie blau, ist das WLAN an, blinkt sie weiß, ist es aus.
*   Die Schritte zum Zurücksetzen stammen aus den Anleitungen: AP30/AP40 PRO und AP80 PRO (vollständige Anleitungen), AP60 PRO und AP140 PRO (ManualsLib). Getestet ist das Zurücksetzen beim AP40 PRO; zuverlässig klappte es nur, wenn die Tasten gehalten wurden, bis das pinke Blinken aufhörte (das steht nicht in der Anleitung).
*   Das Zurücksetzen des WLANs setzt auch Einstellungen am Luftreiniger selbst zurück. Bei einem AP40 PRO stand die **Auto-Leistung** danach auf `5` und die LED auf Stufe 6. Wirkt der Auto-Modus nach dem Zurücksetzen schwächer, die **Auto-Leistung** wieder auf den gewünschten Wert stellen.
*   Jeder im Netzwerk kann die WLAN-Einstellungen des Luftreinigers über das Protokoll oder die Weboberfläche (`admin`/`admin`) ändern. Ein eigenes Login für die Weboberfläche lässt sich dort unter **Account** setzen; das UDP-Protokoll hat gar kein Passwort.

## Verwendung

Nach der Einrichtung stehen in Home Assistant folgende Entities zur Verfügung (z. B. unter `ideal_pro`):

*   **Lüfter** (`fan.ideal_pro_fan`):
    *   Ein-/ausschalten.
    *   Preset `Auto` wählen; eine Stufe über den Schieberegler schaltet auf Manuell.
    *   Lüfterstufe über einen fünfstufigen Schieberegler: `Quiet`, `Speed 1-3` und `Turbo`.
    *   HomeKit nutzt seine eigene Auto/Manuell-Steuerung, statt für jedes Preset einen eigenen Schalter anzulegen.
    *   Im Auto-Modus folgt der Schieberegler der aktuellen Auto-Stufe des Geräts.
*   **Lüftermodus** (`select.ideal_pro_fan_mode`, im Bereich „Konfiguration“ des Geräts):
    *   Modus per Namen wählen: `Aus`, `Auto`, `Leise`, `Stufe 1`-`3` oder `Turbo`. In Automationen lauten die Werte `off`, `auto`, `quiet`, `speed_1`-`speed_3` und `turbo`.
    *   HomeKit Bridge übernimmt diese Entity standardmäßig nicht; in HomeKit bleiben Auto/Manuell-Schalter und Geschwindigkeitsregler.
*   **Schalter** (`switch.ideal_pro`):
    *   Hauptschalter: an bei jedem laufenden Modus (auch Auto), aus wenn der Luftreiniger aus ist.
    *   Der Luftreiniger kennt nur einen Umschaltbefehl. Er wird erst gesendet, wenn der aktuelle Zustand gelesen wurde. Bleibt der Zustand unlesbar, wird nichts gesendet.
*   **LED-Licht** (`light.ideal_pro_led`):
    *   LED ein-/ausschalten und dimmen; die Helligkeit in Home Assistant wird auf die Gerätestufen 1-9 umgerechnet.
*   **LED-Stufe** (`select.ideal_pro_led_level`, im Bereich „Konfiguration“ des Geräts):
    *   Genaue LED-Stufe wählen: `Aus` oder `1`-`9`. In Automationen lauten die Werte `off` bzw. `1`-`9`.
    *   HomeKit Bridge übernimmt diese Entity standardmäßig nicht, dort entstehen also keine zusätzlichen Schalter.
*   **Auto-Leistung** (`select.ideal_pro_auto_performance`, im Bereich „Konfiguration“ des Geräts):
    *   Dieselbe Einstellung wie **Auto Settings** (Quiet bis Performance) in der App IDEALAIRPRO: `0` (leise) bis `9` (volle Leistung).
    *   Sie bestimmt, wie schnell der Lüfter in den Auto-Stufen 2 (gelb) und 3 (rot) läuft, nicht ab wann diese Stufen anspringen. Bei einem AP40 PRO lief Stufe 3 mit `9` bei etwa 3.120 U/min (wie Turbo) und mit `5` bei etwa 2.040 U/min.
*   **PM2.5-Sensor** (`sensor.ideal_pro_pm2_5`):
    *   Aktuelle PM2.5-Konzentration in µg/m³ vom Partikelsensor des Luftreinigers.
    *   Zusätzliche Attribute: Rohwert des Gassensors und vollständiger Rohstatus.
*   **Diagnosesensoren** (im Bereich „Diagnose“ des Geräts):
    *   `sensor.ideal_pro_fan_rpm`: Motordrehzahl in U/min.
    *   `sensor.ideal_pro_auto_stage`: vom Auto-Modus gewählte Stufe (`off`/`low`/`medium`/`high`).
    *   `sensor.ideal_pro_boost_remaining`: verbleibende Sekunden des aktuellen Auto-Boosts.
    *   `sensor.ideal_pro_operating_hours`: Betriebsstunden insgesamt (nützlich für den Filterwechsel).

**Hinweis:** Werden Einstellungen am Gerät selbst geändert (z. B. per Fernbedienung oder über eine andere App), übernimmt Home Assistant den neuen Zustand innerhalb von 30 Sekunden.

**Fehlgeschlagene Befehle:** Bestätigt der Luftreiniger einen Befehl nicht, schlägt die Aktion mit einer Fehlermeldung fehl. Eine Automation bricht dort ab, außer der Schritt hat `continue_on_error: true`.

## Für Entwickler

Testskripte, das Verhalten bei schnellen Befehlsfolgen, ein Beispiel für die API und die Dokumentation des per Reverse Engineering ermittelten Protokolls stehen in der [englischen README](README.md#for-developers--standalone-usage).

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).

Dies ist ein unabhängiges Community-Projekt. Es steht in keiner Verbindung zu Ideal (Krug & Priester) und wird von Ideal weder unterstützt noch empfohlen. „Ideal“ ist eine Marke des jeweiligen Inhabers.
