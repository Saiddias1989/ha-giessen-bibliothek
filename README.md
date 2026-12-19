# Stadtbibliothek Gießen für Home Assistant

Community-Integration für ein Konto der Stadtbibliothek Gießen. Sie zeigt ausgeliehene Medien, Rückgabefristen und die verbleibenden Verlängerungen, soweit das Bibliotheksportal sie meldet. Der Warnsensor ist ab fünf Kalendertagen vor der Fälligkeit aktiv und bleibt bei überfälligen Medien aktiv. Die Integration ruft die Daten stündlich ab.

## Installation über den Marketplace

[![Im Home Assistant Marketplace öffnen](https://my.home-assistant.io/badges/marketplace_repository.svg)](https://my.home-assistant.io/redirect/marketplace_repository/?owner=Saiddias1989&repository=ha-giessen-bibliothek&category=integration)

Voraussetzung ist Home Assistant 2026.12.0 oder neuer.

1. Öffne **Einstellungen → Marketplace** und füge über das Menü für benutzerdefinierte Repositorys die GitHub-Adresse dieses Projekts mit der Kategorie **Integration** hinzu.
2. Installiere **Stadtbibliothek Gießen**. Starte Home Assistant neu, falls es dich dazu auffordert.
3. Öffne **Einstellungen → Geräte & Dienste → Integration hinzufügen** und wähle **Stadtbibliothek Gießen**.
4. Gib die Zugangsdaten ein, mit denen du dich auch im [Bibliotheksportal](https://sb-giessen.lmscloud.net/) anmeldest.

Für eine manuelle Installation kopiere den Ordner `custom_components/giessen_bibliothek` aus diesem Repository nach `/config/custom_components/`, starte Home Assistant neu und fahre mit Schritt 3 fort.

## Dashboard

Der Sensor **Stadtbibliothek Ausleihen** enthält die Anzahl und die Medienliste. Mit **Stadtbibliothek Rückgabewarnung** als Sichtbarkeitsbedingung kannst du eine Warnkachel nur bei fälligen oder überfälligen Medien zeigen. Die konkreten Entitäts-IDs findest du bei deiner Integration unter **Entitäten**.

### Optionale Karte mit Cover und Verlängern-Knopf

1. Kopiere `dashboard/giessen-bibliothek-karte.js` nach `/config/www/giessen-bibliothek-karte.js`.
2. Füge unter **Einstellungen → Dashboards → Ressourcen** die URL `/local/giessen-bibliothek-karte.js` als **JavaScript-Modul** hinzu und lade die Seite neu.
3. Füge eine manuelle Karte hinzu:

```yaml
type: custom:said-library-loans
show_title: true
```

Der Verlängern-Knopf ist für Home-Assistant-Administratoren verfügbar, wenn das Bibliotheksportal das jeweilige Medium für eine Online-Verlängerung freigibt. Die neue Frist legt das Bibliotheksportal fest. Cover werden, soweit verfügbar, vom Coverdienst des Bibliothekskatalogs im Browser geladen.

## Kontodaten und Support

Die Zugangsdaten werden in deiner Home-Assistant-Konfiguration gespeichert. Die Integration unterstützt pro Home-Assistant-Instanz ein Bibliothekskonto. Sie verarbeitet die Webseiten des Bibliotheksportals. Bei Änderungen am Portal kann ein Update der Integration nötig sein.

Die Integration ist ein unabhängiges Community-Projekt. Hänge an öffentliche Fehlermeldungen keine Kontodaten, Ausleihlisten oder Sicherungen an.

## Neuerungen in 1.3.0

- Die Dashboard-Karte gruppiert Ausleihen nach Rückgabedatum und zeigt den Verlängerungsstatus direkt am Medium an.
- Jedes Bibliothekskonto erhält einen schreibgeschützten Home-Assistant-Kalender mit ganztägigen Rückgabeterminen.
- Weitere Konten lassen sich über **Einstellungen → Geräte & Dienste → Integration hinzufügen** verbinden. Die Dashboard-Karte zeigt die Ausleihen der verbundenen Konten gemeinsam.

Aktualisiere bei einer manuell installierten Dashboard-Karte auch die JavaScript-Datei und erhöhe gegebenenfalls den Versionsparameter ihrer Ressourcen-URL. Die Benachrichtigung zum Rückgabetermin kannst du über den Rückgabewarnsensor und eine eigene Home-Assistant-Automation einrichten.

## Neuerungen in 1.4.0

- Mehrere Ausleihen auswählen und mit einer Bestätigung verlängern.
- Vom Katalog gemeldete Vormerksperren am Medium anzeigen und vor jeder Verlängerung den aktuellen Stand prüfen.
- Offene Gebühren im Bibliotheks-Popup anzeigen. Ausleihverlauf und Listen sind direkt verlinkt.

## Teststand: Katalogsuche

Der Kartenreiter **Katalog** durchsucht die öffentliche Stadtbibliothek Gießen nach
Stichwort, Titel, Autor oder ISBN. Er zeigt bis zu 20 Treffer mit dem aktuell im
Katalog gemeldeten Ausleihstatus. Wenn der Katalog dazu keine Angaben liefert,
führt der Titellink zum Eintrag im Portal. Die Suche braucht keinen Bibliotheksausweis.

**Im Bibliotheksportal vormerken (1 €)** öffnet die Vormerkseite für den Treffer,
wenn der Katalog dafür einen Link anbietet. Kontoauswahl, Anmeldung und die
endgültige Bestätigung bleiben im Portal. Die Karte legt keine Vormerkung an
und verwendet für die Suche keine hinterlegten Zugangsdaten.

Zum Ausprobieren in einer separaten Home-Assistant-Testinstanz den Ordner
`custom_components/giessen_bibliothek` und die aktuelle Kartendatei aus diesem
Zweig zusammen installieren. Nach dem Neustart die Dashboard-Ressource neu laden.
Die bestehende Kartenkonfiguration bleibt gleich.
