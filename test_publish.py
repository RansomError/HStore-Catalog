import json, unittest, io, hashlib
from unittest.mock import patch
from pathlib import Path
import publish as p


class Publishing(unittest.TestCase):
    def setUp(self):
        self.payload = {f.name: f.read_bytes() for f in Path("examples/iris").glob("*")}
        self.item = {
            "id": 1,
            "tag_name": "iris-test",
            "draft": False,
            "prerelease": False,
            "published_at": "2026-01-03T17:00:00Z",
            "assets": [
                dict(
                    name=name,
                    state="uploaded",
                    size=len(value),
                    browser_download_url=name,
                )
                for name, value in self.payload.items()
            ],
        }

    def content(self, url):
        return io.BytesIO(self.payload[url])

    def test_release(self):
        with patch.object(p, "fetch", self.content):
            feed = json.loads(
                p.build(
                    [
                        dict(self.item, draft=True),
                        dict(self.item, prerelease=True),
                        self.item,
                    ]
                )
            )
            self.assertEqual(len(feed["releases"]), 1)
            file = feed["releases"][0]["files"][0]
            self.assertEqual(
                file["sha256"], hashlib.sha256(self.payload[file["name"]]).hexdigest()
            )
            with self.assertRaises(ValueError):
                p.build([self.item, self.item])

    def test_mismatch_and_absent(self):
        with patch.object(p, "fetch", self.content):
            self.payload["Iris.theme"] = b"corrupt"
            with self.assertRaises(ValueError):
                p.release(self.item)
            self.item["assets"] = [
                a for a in self.item["assets"] if a["name"] != "iris.png"
            ]
            with self.assertRaises(ValueError):
                p.release(self.item)

    def test_auto(self):
        meta = json.loads(self.payload["metadata.json"])
        meta["files"][0]["sha256"] = "auto"
        self.payload["metadata.json"] = json.dumps(meta).encode()
        with patch.object(p, "fetch", self.content):
            self.assertEqual(
                p.release(self.item)["files"][0]["sha256"],
                hashlib.sha256(self.payload["Iris.theme"]).hexdigest(),
            )

    def test_pagination(self):
        def pages(url, api):
            self.assertTrue(api)
            k = int(url.rsplit("=", 1)[-1]) - 1
            return io.BytesIO(
                json.dumps(list(range(205))[100 * k : 100 * (k + 1)]).encode()
            )

        with patch.object(p, "fetch", pages):
            self.assertEqual(list(p.pages("/releases")), list(range(205)))

    def test_file_names(self):
        for s in [
            "../hack",
            "LPT1.exe",
            "C:\\evil",
            "x.zip.",
            "foo%20",
            "a/b",
            "a:\u03a3",
        ]:
            self.assertFalse(p.valid_name(s))


if __name__ == "__main__":
    unittest.main()
