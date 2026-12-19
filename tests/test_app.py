"""Tests without nautilus: helpers, validation, the upload archive, the build step (nautilus mocked),
the init.js template patch and both UI languages.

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
from unittest import mock

import jinja2

TMP = Path(tempfile.mkdtemp(prefix="pdf2zim-test-"))
os.environ.update(ZIM_DIR=str(TMP / "zim"), WORK_DIR=str(TMP / "work"), NOMAD_URL="", LANGUAGE="en")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "app"))
sys.path.insert(0, str(ROOT / "docker"))

import patch_nautilus  # noqa: E402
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

    def test_same_title_twice_at_once(self):
        """A second upload with the same title, arriving while the first is still being received, is refused."""
        second = {}
        copy = shutil.copyfileobj

        def slow_copy(src, dst, *args):
            if not second:
                second["started"] = True
                second["response"] = post(self.client, {"title": "Race", "language": "deu"}, [("b.pdf", PDF)])
            return copy(src, dst, *args)

        with mock.patch.object(server.shutil, "copyfileobj", slow_copy):
            first = post(self.client, {"title": "Race", "language": "deu"}, [("a.pdf", PDF)])
        self.assertEqual(first.status_code, 201, first.json)
        self.assertEqual(second["response"].status_code, 409)
        self.assertEqual(server.reserved, set())
        # once the first job exists, it blocks the name too
        self.assertEqual(post(self.client, {"title": "Race", "language": "deu", "replace": True}, [("c.pdf", PDF)]).status_code, 409)

    def test_failed_upload_releases_name(self):
        before = set((server.WORK_DIR / "jobs").glob("*"))
        with mock.patch.object(server.shutil, "copyfileobj", side_effect=OSError("disk full")):
            r = post(self.client, {"title": "Broken", "language": "deu"}, [("a.pdf", PDF)])
        self.assertEqual(r.status_code, 500)
        self.assertEqual(set((server.WORK_DIR / "jobs").glob("*")), before)  # half-written job folder removed
        self.assertEqual(server.reserved, set())
        self.assertEqual(post(self.client, {"title": "Broken", "language": "deu"}, [("a.pdf", PDF)]).status_code, 201)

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


class BuildTests(unittest.TestCase):
    """build() with nautilus replaced by a fake that just writes the output file."""

    def setUp(self):
        server.set_language("en")
        server.ZIM_DIR.mkdir(parents=True, exist_ok=True)
        server.jobs.clear()
        self.calls = []

    def fake_popen(self, cmd, cwd, env, **_kwargs):
        self.calls.append((cmd, env))
        args = dict(zip(cmd[1::2], cmd[2::2]))
        Path(args["--output"]).mkdir(parents=True, exist_ok=True)
        (Path(args["--output"]) / args["--zim-file"]).write_bytes(b"new zim")
        return mock.Mock(stdout=io.StringIO("all done!\n"), wait=mock.Mock(return_value=0))

    def make_job(self, title, description, replace=False):
        client = server.app.test_client()
        r = post(client, {"title": title, "description": description, "language": "deu", "replace": replace}, [("a.pdf", PDF)])
        self.assertEqual(r.status_code, 201, r.json)
        return server.jobs[r.json["id"]]

    def test_about_page_is_escaped_and_language_env_dropped(self):
        job = self.make_job('Monitor 27"', 'Die "Pro" Serie <b>fett</b>')
        with mock.patch.object(server.subprocess, "Popen", self.fake_popen), mock.patch.dict(os.environ, LANGUAGE="de"):
            server.build(job)
        cmd, env = self.calls[0]
        about = Path(cmd[cmd.index("--about") + 1]).read_text()
        self.assertEqual(about, "<p>Die &quot;Pro&quot; Serie &lt;b&gt;fett&lt;/b&gt;</p>")
        self.assertEqual(cmd[cmd.index("--title") + 1], 'Monitor 27"')
        self.assertNotIn("LANGUAGE", env)
        self.assertEqual((server.ZIM_DIR / job["zim_file"]).read_bytes(), b"new zim")
        self.assertEqual(job["status"], "done")

    def test_build_does_not_overwrite_without_replace(self):
        job = self.make_job("Appeared meanwhile", "")
        (server.ZIM_DIR / job["zim_file"]).write_bytes(b"old zim")
        with mock.patch.object(server.subprocess, "Popen", self.fake_popen):
            with self.assertRaises(RuntimeError):
                server.build(job)
        self.assertEqual((server.ZIM_DIR / job["zim_file"]).read_bytes(), b"old zim")


class PatchNautilusTests(unittest.TestCase):
    # The two lines of nautilus 1.2.1's templates/init.js this patch is about
    UPSTREAM = 'var o = {\n        title: "{{ title|safe }}",\n        description: "{{ description|safe }}",\n};\n'

    def render(self, template, **values):
        return jinja2.Environment(autoescape=True).from_string(template).render(**values)

    def test_upstream_breaks_on_quotes(self):
        js = self.render(self.UPSTREAM, title='Monitor 27"', description="x")
        self.assertIn('title: "Monitor 27"",', js)

    def test_patched_template_gives_valid_strings(self):
        patched = patch_nautilus.patch(self.UPSTREAM)
        title, description = 'Monitor 27" </script> \\ \'x\'', 'Die "Pro" Serie\nneu'
        js = self.render(patched, title=title, description=description)
        values = re.findall(r"(?:title|description): (.*),", js)
        self.assertEqual([json.loads(v) for v in values], [title, description])
        self.assertNotIn("</script>", js)

    def test_changed_upstream_template_is_refused(self):
        with self.assertRaises(ValueError):
            patch_nautilus.patch("title: {{ title }},")


def tearDownModule():
    shutil.rmtree(TMP, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
