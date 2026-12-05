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
2.  **+ Integration hinzufügen** klicken.
3.  Nach „Ideal Pro“ suchen und auswählen.
4.  Die **IP-Adresse** des Geräts eingeben (Port 8899 ist voreingestellt).
5.  Absenden.

Bekommt der Luftreiniger später eine neue IP-Adresse (z. B. nach einem Routerwechsel), im Menü der Integration **Neu konfigurieren** wählen und die neue Adresse eintragen. Entities, Verlauf und Automationen bleiben erhalten.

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
*   **LED-Licht** (`light.ideal_pro_led`):
    *   LED ein-/ausschalten und dimmen; die Helligkeit in Home Assistant wird auf die Gerätestufen 1-9 umgerechnet.
*   **LED-Stufe** (`select.ideal_pro_led_level`, im Bereich „Konfiguration“ des Geräts):
    *   Genaue LED-Stufe wählen: `Aus` oder `1`-`9`. In Automationen lauten die Werte `off` bzw. `1`-`9`.
    *   HomeKit Bridge übernimmt diese Entity standardmäßig nicht, dort entstehen also keine zusätzlichen Schalter.
*   **PM2.5-Sensor** (`sensor.ideal_pro_pm2_5`):
    *   Aktuelle PM2.5-Konzentration in µg/m³ vom Partikelsensor des Luftreinigers.
    *   Zusätzliche Attribute: Rohwert des Gassensors und vollständiger Rohstatus.
*   **Diagnosesensoren** (im Bereich „Diagnose“ des Geräts):
    *   `sensor.ideal_pro_fan_rpm`: Motordrehzahl in U/min.
    *   `sensor.ideal_pro_auto_stage`: vom Auto-Modus gewählte Stufe (`off`/`low`/`medium`/`high`).
    *   `sensor.ideal_pro_boost_remaining`: verbleibende Sekunden des aktuellen Auto-Boosts.
    *   `sensor.ideal_pro_operating_hours`: Betriebsstunden insgesamt (nützlich für den Filterwechsel).

**Hinweis:** Werden Einstellungen am Gerät selbst geändert (z. B. per Fernbedienung oder über eine andere App), übernimmt Home Assistant den neuen Zustand innerhalb von 30 Sekunden.

## Für Entwickler

Testskripte, das Verhalten bei schnellen Befehlsfolgen, ein Beispiel für die API und die Dokumentation des per Reverse Engineering ermittelten Protokolls stehen in der [englischen README](README.md#for-developers--standalone-usage).

## Lizenz

Dieses Projekt steht unter der [MIT-Lizenz](LICENSE).

Dies ist ein unabhängiges Community-Projekt. Es steht in keiner Verbindung zu Ideal (Krug & Priester) und wird von Ideal weder unterstützt noch empfohlen. „Ideal“ ist eine Marke des jeweiligen Inhabers.
