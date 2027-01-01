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

    def test_installer(self):
        meta = json.loads(self.payload["metadata.json"])
        self.payload["Setup.exe"] = b"sample"
        self.item["assets"].append(
            dict(
                name="Setup.exe",
                size=6,
                browser_download_url="Setup.exe",
                state="uploaded",
            )
        )
        file = dict(
            name="Setup.exe",
            sha256="auto",
            platform="windows",
            installer="online",
            downloadSize=450000,
            requirements="Windows",
        )
        meta["files"] = [file]
        with patch.object(p, "fetch", self.content):
            self.payload["metadata.json"] = json.dumps(meta).encode()
            self.assertEqual(p.release(self.item)["files"][0]["downloadSize"], 450000)
            for k, v in (
                ("downloadSize", -1),
                ("installer", "other"),
                ("installer", "portable"),
            ):
                meta["files"] = [dict(file, **{k: v})]
                self.payload["metadata.json"] = json.dumps(meta).encode()
                with self.assertRaises(ValueError):
                    p.release(self.item)
            meta["id"] = "handylab.hstore"
            meta["files"] = [file]
            self.payload["metadata.json"] = json.dumps(meta).encode()
            with self.assertRaises(ValueError):
                p.release(self.item)

    def test_reviews(self):
        a = dict(product="handylab.iris", stars=1, text="На планшете не работает")
        rows = [
            dict(a, user="xyz"),
            a,
            dict(a, stars=7),
            dict(a, stars=True),
            dict(a, product="bad"),
        ]
        rows.extend(
            dict(a, text=s)
            for s in [
                "spam sale",
                "<script>test",
                "https://example.com",
                "какой мудак",
                "телефон 1234567890",
                "ab",
                "X" * 501,
            ]
        )
        with patch.object(p, "fetch", self.content):
            self.assertEqual(json.loads(p.build([self.item], rows))["reviews"], [a])

    def test_owner_approval(self):
        rows = {}
        a = {"product": "handylab.iris", "stars": 2, "text": "Не нравится цвет"}
        e = {
            "action": "labeled",
            "sender": {"login": "visitor"},
            "label": {"name": "hstore-approved"},
            "issue": {
                "number": 98,
                "title": "HStore Review",
                "body": json.dumps(dict(a, user="example")),
            },
        }
        p.update_moderation(e, "owner", rows)
        self.assertEqual(rows, {})
        e["sender"]["login"] = "owner"
        p.update_moderation(e, "owner", rows)
        self.assertEqual(rows, {"98": a})
        e["issue"]["body"] = "not valid"
        with self.assertRaises(ValueError):
            p.update_moderation(e, "owner", rows)
        self.assertEqual(rows, {"98": a})
        e["action"] = "unlabeled"
        p.update_moderation(e, "owner", rows)
        self.assertEqual(rows, {})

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
