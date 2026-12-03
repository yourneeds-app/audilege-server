# Gemeinsame Mitlesetests

Im Server-Quellordner ausführen. Benötigt werden Python 3.10 oder neuer, ein Chromium-Browser mit CSS Highlight API, der Android-Quellcode mit Gradle 8.14, JDK 17 oder 21 und Android SDK 35.

```sh
python tests/reader_sync/run.py --android ../android/audilege --browser /pfad/zu/chromium
```

`--gradle` akzeptiert den Pfad zur ausführbaren Gradle-Datei, `--gradle-cache` ein separates Gradle-Projektcache-Verzeichnis. Der Test startet einen temporären lokalen HTTP-Server und ein eigenes Browserprofil.

Die gemeinsamen Fälle stehen im Android-Repository unter `app/src/test/resources/reader-sync.json`. Jeder Zeitpunkt hat vier von Hand festgelegte Erwartungen. Geprüft werden der aktive Wortanker, der Anker des Sinnabschnitts, alle tatsächlich markierten Wort-IDs und der Text des sichtbar markierten Abschnitts. Die Wörter sind erfunden. Ein Fall verwendet Zeitabstände aus *Krummer Hund*, darunter ein 140 ms kurzes Wort und eine Sprechpause von 1,7 Sekunden.

Beide Modi wechseln standardmäßig an der gesprochenen Stelle. Ein positiver, explizit gewählter Versatz verzögert die Anzeige, ein negativer zieht sie vor. Die Fälle enthalten Vorwärts- und Rücksprünge, überlappende Zeitmarken, kurze Wörter ohne eigenen Anker, Pausen und einen Trackwechsel.

Der Kotlin-Test liefert dieselben Kapiteldaten und Abspielpositionen wie der Android-Player. Die ausgelieferten Skripte beider Reader berechnen die Markierungen aus diesen Eingaben. Der Test prüft auch den Webreader mit der Textfassung aus dem Serverindex. Abweichungen lassen den Vergleich fehlschlagen.

## Gemeinsamer JavaScript-Kern

Die kanonische Datei liegt im Android-Repository. Der Server liefert sie im Browser-Bundle mit, damit der Reader auch im lokalen Schulnetz ohne Internetzugang funktioniert. [Quelle für diesen Serverstand](https://github.com/yourneeds-app/audilege/blob/v0.4.68/app/src/main/assets/reader-sync-core.js)

Änderungen an Zeitmarken, Pausen und Wortzuordnung im Android-Repository pflegen. Beim Übernehmen einer neuen Version die Datei unverändert nach `web/reader-sync-core.js` kopieren, Quell-Tag und Prüfsumme in `test_browser_ships_canonical_read_along_core` aktualisieren und den Vergleich ausführen. Die Serversuite prüft SHA-256 und Einbindung im ausgelieferten Bundle. Der gemeinsame Vergleich prüft zusätzlich die Bytegleichheit beider Arbeitskopien.
