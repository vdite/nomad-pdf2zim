"""Tests without nautilus: helpers, validation, the upload archive and both UI languages.

Run: python -m unittest discover -s tests -v
"""

import io
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

TMP = Path(tempfile.mkdtemp(prefix="pdf2zim-test-"))
os.environ.update(ZIM_DIR=str(TMP / "zim"), WORK_DIR=str(TMP / "work"), NOMAD_URL="", LANGUAGE="en")
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "app"))

import server  # noqa: E402

PDF = b"%PDF-1.4\n%test\n"
# Words that must never show up on the English page
GERMAN = re.compile(r"[äöüÄÖÜß]|\b(Sammlung|Datei|Dateien|hochladen|Titel|Sprache|Herunterladen|Fehler|Noch|bauen|Auftr)", re.I)


def post(client, meta, files):
    data = {"meta": json.dumps(meta), "files": [(io.BytesIO(body), name) for name, body in files]}
    return client.post("/api/jobs", data=data, content_type="multipart/form-data")


class HelperTests(unittest.TestCase):
    def setUp(self):
        server.set_language("en")

    def test_slugify(self):
        self.assertEqual(server.slugify("Bedienungsanleitungen Küche"), "bedienungsanleitungen-kueche")
        self.assertEqual(server.slugify("  !!  "), "collection")

    def test_safe_filename(self):
        self.assertEqual(server.safe_filename("Kühlschrank Größe #2 (Handbuch).pdf", 0),
                         "Kuehlschrank_Groesse_2_Handbuch.pdf")
        self.assertEqual(server.safe_filename("../../etc/passwd", 0), "passwd")
        self.assertEqual(server.safe_filename("C:\\Users\\x\\Doc.PDF", 0), "Doc.pdf")
        self.assertEqual(server.safe_filename("###.pdf", 4), "document-5.pdf")

    def test_unique_name(self):
        used = {"collection.json"}
        self.assertEqual(server.unique_name("a.pdf", used), "a.pdf")
        self.assertEqual(server.unique_name("A.pdf", used), "A-2.pdf")
        self.assertEqual(server.unique_name("collection.json", used), "collection-2.json")

    def test_parse_language(self):
        self.assertEqual(server.parse_language("de_DE.UTF-8"), "de")
        self.assertEqual(server.parse_language("DE"), "de")
        self.assertEqual(server.parse_language("fr"), "en")
        self.assertEqual(server.parse_language(""), "en")


class AppTests(unittest.TestCase):
    def setUp(self):
        server.set_language("en")
        self.client = server.app.test_client()
        server.ZIM_DIR.mkdir(parents=True, exist_ok=True)
        server.jobs.clear()

    def test_english_page_has_no_german(self):
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('lang="en"', html)
        self.assertIn("Build ZIM", html)
        self.assertIsNone(GERMAN.search(html), GERMAN.search(html))

    def test_german_page(self):
        server.set_language("de")
        html = self.client.get("/").get_data(as_text=True)
        self.assertIn('lang="de"', html)
        self.assertIn("ZIM bauen", html)
        self.assertIn('<option value="deu">Deutsch</option>', html)

    def test_validation(self):
        r = post(self.client, {"title": "x"}, [])
        self.assertEqual((r.status_code, r.json["error"]), (400, "Please select at least one file."))
        r = post(self.client, {"title": "x" * 31}, [("a.pdf", PDF)])
        self.assertEqual(r.status_code, 400)
        r = post(self.client, {"title": "x", "language": "klingon"}, [("a.pdf", PDF)])
        self.assertEqual(r.status_code, 400)
        server.set_language("de")
        r = post(self.client, {"title": ""}, [("a.pdf", PDF)])
        self.assertEqual(r.json["error"], "Bitte einen Titel für die Sammlung eingeben.")

    def test_job_archive(self):
        meta = {"title": "Manuals", "language": "eng",
                "items": [{"title": "Zeta drill", "author": "Bosch"}, {"title": ""}, {"title": "Alpha"}]}
        r = post(self.client, meta, [("drill.pdf", PDF), ("My Fridge_manual.pdf", PDF), ("drill.pdf", PDF)])
        self.assertEqual(r.status_code, 201, r.json)
        job = r.json
        self.assertRegex(job["zim_file"], r"^pdf_en_manuals_\d{4}-\d{2}\.zim$")
        self.assertTrue(server.OWN_ZIM.match(job["zim_file"]))
        with zipfile.ZipFile(server.WORK_DIR / "jobs" / job["id"] / "content.zip") as zf:
            self.assertEqual(sorted(zf.namelist()), ["My_Fridge_manual.pdf", "collection.json", "drill-2.pdf", "drill.pdf"])
            collection = json.loads(zf.read("collection.json"))
        self.assertEqual([e["title"] for e in collection], ["Alpha", "My Fridge manual", "Zeta drill"])
        self.assertEqual(collection[2], {"title": "Zeta drill", "authors": "Bosch", "description": "", "files": ["drill.pdf"]})

    def test_existing_zim_needs_replace(self):
        r = post(self.client, {"title": "Twice", "language": "deu"}, [("a.pdf", PDF)])
        (server.ZIM_DIR / r.json["zim_file"]).write_bytes(b"zim")
        server.jobs.clear()
        self.assertEqual(post(self.client, {"title": "Twice", "language": "deu"}, [("a.pdf", PDF)]).status_code, 409)
        r = post(self.client, {"title": "Twice", "language": "deu", "replace": True}, [("a.pdf", PDF)])
        self.assertEqual(r.status_code, 201)

    def test_download_only_own_zims(self):
        (server.ZIM_DIR / "pdf_de_test_2026-12.zim").write_bytes(b"zim")
        (server.ZIM_DIR / "wikipedia_de_all_2026-12.zim").write_bytes(b"zim")
        with self.client.get("/download/pdf_de_test_2026-12.zim") as r:
            self.assertEqual((r.status_code, r.data), (200, b"zim"))
        self.assertEqual(self.client.get("/download/wikipedia_de_all_2026-12.zim").status_code, 404)
        self.assertEqual(self.client.get("/download/..%2F..%2Fetc%2Fpasswd").status_code, 404)
        names = [z["file"] for z in self.client.get("/api/zims").json]
        self.assertIn("pdf_de_test_2026-12.zim", names)
        self.assertNotIn("wikipedia_de_all_2026-12.zim", names)


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
