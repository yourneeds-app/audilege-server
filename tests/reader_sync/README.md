# Gemeinsame Mitlesetests

Im Server-Quellordner ausführen. Benötigt werden Python 3.10 oder neuer, ein Chromium-Browser mit CSS Highlight API, der Android-Quellcode mit Gradle 8.14, JDK 17 oder 21 und Android SDK 35.

```sh
python tests/reader_sync/run.py --android ../android/audilege --browser /pfad/zu/chromium
```

`--gradle` akzeptiert den Pfad zur ausführbaren Gradle-Datei, `--gradle-cache` ein separates Gradle-Projektcache-Verzeichnis. Der Test startet einen temporären lokalen HTTP-Server und ein eigenes Browserprofil.

Die gemeinsamen Fälle stehen im Android-Repository unter `app/src/test/resources/reader-sync.json`. Jeder Zeitpunkt hat vier von Hand festgelegte Erwartungen. Geprüft werden der aktive Wortanker, der Anker des Sinnabschnitts, alle tatsächlich markierten Wort-IDs und der Text des sichtbar markierten Abschnitts. Die Wörter sind erfunden. Ein Fall verwendet Zeitabstände aus *Krummer Hund*, darunter ein 140 ms kurzes Wort und eine Sprechpause von 1,7 Sekunden.

Beide Modi wechseln standardmäßig an der gesprochenen Stelle. Ein positiver, explizit gewählter Versatz verzögert die Anzeige, ein negativer zieht sie vor. Die Fälle enthalten Vorwärts- und Rücksprünge, überlappende Zeitmarken, kurze Wörter ohne eigenen Anker, Pausen und einen Trackwechsel.

Der Kotlin-Test bestimmt die Zeitmarken mit der Android-Wiedergabelogik. Der Browser führt sowohl die ausgelieferten Android-WebView-Skripte als auch den Webreader mit der simulierten Audiozeit aus. Jede abweichende Markierung lässt den Test fehlschlagen. Ladezeiten und die reale Ausgabe eines Geräts erfordern eine eigene Messung.
