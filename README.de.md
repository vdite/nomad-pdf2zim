# nomad-pdf2zim

[English](README.md) · **Deutsch**

Aus einem Stapel PDFs eine ZIM-Datei für [Kiwix](https://kiwix.org) machen, direkt auf deinem [Project-NOMAD](https://github.com/Crosstalk-Solutions/project-nomad)-Server. PDFs reinziehen, Titel eintragen, **ZIM bauen** klicken. Ein paar Sekunden später steht die Sammlung in Kiwix, neben Wikipedia und dem Rest deiner Offline-Bibliothek.

Es ist eine kleine Weboberfläche um [openZIM nautilus](https://github.com/openzim/nautilus), das die ZIM baut. nautilus erwartet auf der Kommandozeile ein ZIP-Archiv und eine von Hand geschriebene `collection.json`. Das übernimmt diese App.

Ausführlicher Beitrag mit Hintergrund, Screenshots und Schritt-für-Schritt-Installation: [PDFs in Kiwix: So kommen eigene Ratgeber in die Offline-Bibliothek von Project N.O.M.A.D.](https://mizine.de/homeserver/pdf-in-kiwix/)

- **Drag & Drop**: PDFs (EPUB und andere Dokumente gehen auch). Jedes Dokument bekommt einen Titel (aus dem Dateinamen, änderbar) und optional einen Autor.
- **Direkt in Kiwix**: Die fertige `.zim` landet im zim-Ordner von NOMAD, danach scannt NOMAD seine Kiwix-Bibliothek neu. Kein Neustart, nichts von Hand kopieren.
- **In der ZIM**: eine Liste deiner Dokumente mit Suche über Titel und Autoren. Ein Klick öffnet das PDF im Browser.
- **Herunterladen** für jede Sammlung, z. B. für die Kiwix-App am Handy.
- Immer nur ein Build gleichzeitig, damit ein kleiner Homeserver nicht in die Knie geht.
- Oberfläche auf Deutsch und Englisch (`LANGUAGE=de` oder `en`). Die Beschriftungen in der ZIM folgen der Inhaltssprache, die du auswählst.

![Upload-Seite: PDFs reinziehen, Titel und Autoren anpassen, Titel der Sammlung eintragen](docs/screenshots/upload.png)

![Die neue Sammlung in der Kiwix-Bibliothek neben Wikipedia, iFixit und Co.](docs/screenshots/kiwix-library.png)

## Schnellstart (auf dem NOMAD-Server)

```bash
sudo git clone https://github.com/vdite/nomad-pdf2zim.git /opt/nomad-pdf2zim
cd /opt/nomad-pdf2zim
sudo cp .env.example .env      # in .env LANGUAGE=de eintragen
sudo docker compose up -d --build
```

Dann `http://<dein-nomad-server>:8095` öffnen.

Später aktualisieren: `sudo git pull && sudo docker compose up -d --build`.

**Kachel im Dashboard:** auf dem NOMAD-Home-Screen **Add Link** wählen, URL `http://<dein-nomad-server>:8095`.

## Einstellungen

Alle optional, in `.env` setzen (siehe [.env.example](.env.example)):

| Variable | Standard | Zweck |
|---|---|---|
| `LANGUAGE` | `en` | Sprache der Oberfläche, `de` oder `en` |
| `PDF2ZIM_PORT` | `8095` | Port der Weboberfläche |
| `NOMAD_ZIM_DIR` | `/opt/project-nomad/storage/zim` | Ordner, den Kiwix ausliefert (`NOMAD_STORAGE_PATH/zim`). Anpassen, wenn du den NOMAD-Speicher verschoben hast. |
| `NOMAD_URL` | `http://host.docker.internal:8080` | NOMAD-Admin-API für den Rescan der Bibliothek. Ohne NOMAD leer lassen. |
| `KIWIX_PORT` | `8090` | Port von Kiwix, für die Links „In Kiwix öffnen“ |
| `MAX_UPLOAD_GB` | `20` | Upload-Limit pro Build |
| `ZIM_PUBLISHER` | `Project NOMAD` | Publisher-Metadaten der ZIM |

## So funktioniert es

1. Der Browser lädt die Dateien hoch. Die App packt sie zusammen mit einer `collection.json` (Titel, Autor, Datei pro Eintrag) in ein unkomprimiertes ZIP.
2. `nautiluszim` baut daraus die ZIM. Dateiname: `pdf_<sprache>_<titel>_<JJJJ-MM>.zim`, z. B. `pdf_de_bedienungsanleitungen_2026-12.zim`.
3. Die ZIM wird unter einem temporären Namen in den zim-Ordner von NOMAD kopiert und dann umbenannt. So sieht Kiwix nie eine halb geschriebene Datei.
4. `POST /api/zim/rescan-library` bei NOMAD baut die `kiwix-library.xml` neu. Kiwix läuft mit `--monitorLibrary` und übernimmt die Änderung von selbst.

Das Image baut auf dem offiziellen `ghcr.io/openzim/nautilus` auf. Dem PyPI-Paket `nautiluszim` fehlen die JavaScript- und CSS-Dateien der ZIM-Oberfläche, damit gebaute ZIMs sind kaputt. Beim Build wird außerdem ein Fehler im Template von nautilus 1.2.1 behoben: Ein Anführungszeichen in Titel oder Beschreibung (`Monitor 27"`) ergab ungültiges JavaScript und eine leere Dokumentliste ([docker/patch_nautilus.py](docker/patch_nautilus.py)).

Das nautilus-Image stammt von 2024, deshalb härtet der Build es nach: Die Debian-Pakete werden aktualisiert, die Node.js-12-Laufzeit (die nautilus nur zum Bauen von sich selbst braucht) fliegt raus, und anfällige Python-Pakete werden aktualisiert, zwei davon über die Versionen hinaus, die nautilus festlegt ([docker/security-requirements.txt](docker/security-requirements.txt)). Ein echter nautilus-Lauf beim Bauen des Images ([docker/selftest.py](docker/selftest.py)) stellt sicher, dass dabei nichts kaputtgeht.

## Gut zu wissen

- Die Suche in der ZIM durchsucht Titel und Autoren, **nicht** den Text in den PDFs.
- Löschen geht über NOMAD: Settings → Content Manager. Die ZIMs sind normale Dateien im zim-Ordner.
- Gleicher Titel im selben Monat ergibt denselben Dateinamen. Mit dem Haken „Vorhandene ZIM ersetzen“ wird sie überschrieben.
- Ist NOMAD nach dem Build nicht erreichbar, ist die ZIM trotzdem da: in NOMAD unter Settings → Content Manager auf **Rescan Library** klicken.
- Ohne NOMAD (reines `kiwix-serve`): `NOMAD_URL=` leer setzen und die ZIM selbst in die Kiwix-Bibliothek aufnehmen, z. B. mit `kiwix-manage`.
- Es gibt keinen Login, genau wie bei NOMAD selbst. Nur im eigenen Netz betreiben.
- Das offizielle nautilus-Image gibt es nur für amd64, dieses Image deshalb auch.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## Lizenz

MIT, siehe [LICENSE](LICENSE). Die ZIMs baut [openZIM nautilus](https://github.com/openzim/nautilus) (GPL-3.0), das im Basis-Image steckt.
