"""Build a tiny ZIM with nautilus while the Docker image is built.

The image lifts several packages above the versions nautilus 1.2.1 pins (security updates).
This run fails the image build if one of those updates breaks nautilus, instead of shipping
an image that only fails on the first real upload.
"""

import json
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

PDF = b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n2 0 obj<</Type/Pages/Kids[]/Count 0>>endobj\ntrailer<</Root 1 0 R>>\n%%EOF\n"


def main() -> None:
    work = Path(tempfile.mkdtemp(prefix="selftest-"))
    try:
        archive = work / "content.zip"
        collection = [{"title": 'Selbsttest "Quote"', "authors": "nomad-pdf2zim", "description": "", "files": ["test.pdf"]}]
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("test.pdf", PDF)
            zf.writestr("collection.json", json.dumps(collection))
        (work / "about.html").write_text("<p>Selbsttest</p>", encoding="utf-8")
        subprocess.run(
            ["nautiluszim", "--archive", str(archive), "--name", "pdf_de_selftest", "--title", 'Monitor 27"',
             "--description", "Selbsttest", "--language", "deu", "--about", str(work / "about.html"),
             "--output", str(work / "out"), "--zim-file", "selftest.zim"],
            check=True,
        )
        from libzim.reader import Archive

        zim = Archive(str(work / "out" / "selftest.zim"))
        init_js = bytes(zim.get_entry_by_path("init.js").get_item().content).decode()
        home = bytes(zim.get_entry_by_path("home").get_item().content).decode()
        assert 'title: "Monitor 27\\""' in init_js, "init.js patch missing"
        assert "Suchbegriffe" in home, "German labels missing"
        assert zim.has_entry_by_path("files/test.pdf"), "PDF missing in ZIM"
        print("selftest: ok")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
