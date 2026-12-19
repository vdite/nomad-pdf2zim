# nomad-pdf2zim

**English** · [Deutsch](README.de.md)

Turn a pile of PDFs into a ZIM file for [Kiwix](https://kiwix.org), right on your [Project NOMAD](https://github.com/Crosstalk-Solutions/project-nomad) server. Drop the PDFs in, enter a title, click **Build ZIM**. The collection shows up in Kiwix a few seconds later, next to Wikipedia and the rest of your offline library.

It is a small web UI around [openZIM nautilus](https://github.com/openzim/nautilus), which does the actual ZIM building. nautilus wants a ZIP archive plus a hand-written `collection.json` on the command line. This app does that part for you.

Article with background, screenshots and a step-by-step installation guide (in German): [PDFs in Kiwix: So kommen eigene Ratgeber in die Offline-Bibliothek von Project N.O.M.A.D.](https://mizine.de/homeserver/pdf-in-kiwix/)

- **Drag & drop**: PDFs (EPUB and other documents work too). Each document gets a title (taken from the file name, editable) and an optional author.
- **Straight into Kiwix**: the finished `.zim` is written to NOMAD's zim folder, then NOMAD is asked to rescan its Kiwix library. No restart, nothing to copy by hand.
- **Inside the ZIM**: a list of your documents with a search over titles and authors. Clicking one opens the PDF in the browser.
- **Download** button for every collection, e.g. for the Kiwix app on your phone.
- One build at a time, so a small home server is not overloaded.
- Interface in English and German (`LANGUAGE=en` or `de`). The labels inside the ZIM follow the content language you pick.

![Upload page: drop PDFs, edit titles and authors, set the collection title](docs/screenshots/upload.png)

![The new collection in the Kiwix library next to Wikipedia, iFixit and co.](docs/screenshots/kiwix-library.png)

*Screenshots show the German interface.*

## Quick start (on the NOMAD server)

```bash
sudo git clone https://github.com/vdite/nomad-pdf2zim.git /opt/nomad-pdf2zim
cd /opt/nomad-pdf2zim
sudo cp .env.example .env      # optional: LANGUAGE, port, paths
sudo docker compose up -d --build
```

Then open `http://<your-nomad-server>:8095`.

Update later with `sudo git pull && sudo docker compose up -d --build`.

**Dashboard tile:** on the NOMAD home screen, use **Add Link** with the URL `http://<your-nomad-server>:8095`.

## Settings

All optional, set them in `.env` (see [.env.example](.env.example)):

| Variable | Default | Purpose |
|---|---|---|
| `LANGUAGE` | `en` | Interface language, `en` or `de` |
| `PDF2ZIM_PORT` | `8095` | Port of the web UI |
| `NOMAD_ZIM_DIR` | `/opt/project-nomad/storage/zim` | Folder Kiwix serves (`NOMAD_STORAGE_PATH/zim`). Change it if you moved NOMAD's storage. |
| `NOMAD_URL` | `http://host.docker.internal:8080` | NOMAD admin API, used for the library rescan. Leave empty without NOMAD. |
| `KIWIX_PORT` | `8090` | Kiwix port, for the "Open in Kiwix" links |
| `MAX_UPLOAD_GB` | `20` | Upload limit per build |
| `ZIM_PUBLISHER` | `Project NOMAD` | Publisher metadata of the ZIM |

## How it works

1. The browser uploads the files. The app writes them into an uncompressed ZIP together with a `collection.json` (title, author, file per entry).
2. `nautiluszim` builds the ZIM from it. Files are named `pdf_<language>_<title>_<YYYY-MM>.zim`, e.g. `pdf_en_user-manuals_2026-12.zim`.
3. The ZIM is copied into NOMAD's zim folder under a temporary name and then renamed, so Kiwix never sees a half-written file.
4. `POST /api/zim/rescan-library` on NOMAD rebuilds `kiwix-library.xml`. Kiwix runs with `--monitorLibrary` and picks up the change on its own.

The image is based on the official `ghcr.io/openzim/nautilus` image. The `nautiluszim` package on PyPI lacks the JavaScript and CSS files of the ZIM interface, so ZIMs built with it are broken. The build also fixes a bug in nautilus 1.2.1's template: a quote in the title or description (`Monitor 27"`) produced invalid JavaScript and an empty document list ([docker/patch_nautilus.py](docker/patch_nautilus.py)).

The nautilus image dates from 2024, so the build also hardens it: Debian packages are brought up to date, the Node.js 12 runtime (which nautilus only needs to build itself) is removed, and vulnerable Python packages are updated, two of them beyond the versions nautilus pins ([docker/security-requirements.txt](docker/security-requirements.txt)). A real nautilus run during the image build ([docker/selftest.py](docker/selftest.py)) makes sure none of these updates broke it.

## Good to know

- The search inside the ZIM covers titles and authors, **not** the text inside the PDFs.
- To delete a collection, use NOMAD: Settings → Content Manager. The ZIMs are ordinary files in the zim folder.
- The same title in the same month gives the same file name. Tick "Replace existing ZIM" to overwrite it.
- If NOMAD can't be reached after a build, the ZIM is still there: in NOMAD, go to Settings → Content Manager and click **Rescan Library**.
- Without NOMAD (plain `kiwix-serve`): set `NOMAD_URL=` empty and add the ZIM to your Kiwix library yourself, e.g. with `kiwix-manage`.
- There is no login, just like NOMAD itself. Only run it on your own network.
- The official nautilus image is amd64 only, so this image is too.

## Tests

```bash
pip install -r requirements.txt
python -m unittest discover -s tests -v
```

## License

MIT, see [LICENSE](LICENSE). The ZIMs are built by [openZIM nautilus](https://github.com/openzim/nautilus) (GPL-3.0), which ships in the base image.
