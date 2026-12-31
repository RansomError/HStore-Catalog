"""Build the public feed. Only GitHub API calls receive the ephemeral Actions token."""

import concurrent.futures, hashlib, json, os, re, time
from urllib import request, error
from pathlib import Path

REPO = os.environ.get("GITHUB_REPOSITORY", "RansomError/HStore-Catalog")
API = "https://api.github.com/repos/" + REPO
CATS = ["apps", "games", "mods", "plugins", "themes", "libraries"]
NAME = r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,119}"
MAX = 8 * 1024 * 1024


def check(ok, why):
    if not ok:
        raise ValueError(why)


def valid_name(s):
    return (
        isinstance(s, str)
        and re.fullmatch(NAME, s)
        and not s.endswith(".")
        and not re.fullmatch(
            r"(?i)(con|prn|aux|nul|com[0-9]|lpt[0-9])", s.split(".")[0]
        )
    )


def fetch(url, api=False):
    for attempt in range(4):
        headers = {"User-Agent": "HandyLab-HStore/1"}
        if api and os.getenv("GH_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["GH_TOKEN"]
        try:
            return request.urlopen(request.Request(url, headers=headers), timeout=45)
        except error.HTTPError as e:
            if attempt == 3 or e.code not in [403, 429, 500, 502, 503, 504]:
                raise
            delay = max(
                int(e.headers.get("Retry-After", "0")),
                (
                    int(e.headers.get("X-RateLimit-Reset", "0")) - int(time.time())
                    if e.headers.get("X-RateLimit-Remaining") == "0"
                    else 0
                ),
            )
            if delay > 90:
                raise RuntimeError(
                    "Лимит GitHub. Повторите запуск после сброса лимита."
                ) from e
            time.sleep(max(delay, 2**attempt))
        except OSError:
            if attempt == 3:
                raise
            time.sleep(2**attempt)


def pages(path):
    for i in range(1, 10001):
        with fetch(API + path + "?per_page=100&page=" + str(i), True) as res:
            items = json.load(res)
        yield from items
        if len(items) < 100:
            return
    raise ValueError("Too many pages")


def digest(asset):
    h = asset.get("digest") or ""
    if re.fullmatch(r"sha256:[a-f0-9]{64}", h):
        return h[7:]
    sha = hashlib.sha256()
    with fetch(asset["browser_download_url"]) as res:
        for chunk in iter(lambda: res.read(1024 * 1024), b""):
            sha.update(chunk)
    return sha.hexdigest()


def release(r):
    tag = r["tag_name"]
    assets = r["assets"]
    if len(assets) >= 30:
        assets = list(pages("/releases/%s/assets" % r["id"]))
    pool = {a["name"]: a for a in assets if a["state"] == "uploaded"}
    check(valid_name(tag), "Небезопасный тег " + tag)

    def asset(name):
        check(
            valid_name(name) and name in pool and pool[name]["size"] > 0,
            tag + ": отсутствует или неверно назван файл " + str(name),
        )
        return pool[name]

    meta = asset("metadata.json")
    check(meta["size"] <= 65536, "metadata.json >64 KiB")
    with fetch(meta["browser_download_url"]) as res:
        m = json.loads(res.read(65537).decode("utf-8-sig"))
    out = {"tag": tag, "date": r["published_at"][:10]}
    for key, limit in dict(
        id=64,
        name=90,
        description=10000,
        category=30,
        version=40,
        author=120,
        changelog=4000,
    ).items():
        val = m.get(key)
        check(
            isinstance(val, str) and val.strip() and len(val) <= limit,
            "Проверьте " + key,
        )
        out[key] = val
    check(
        re.fullmatch(r"[a-z0-9][a-z0-9_.-]*", m["id"]) and m["category"] in CATS,
        "id/category",
    )
    check(type(m["build"]) is int and 0 < m["build"] <= 2147483647, "build")
    out["build"] = m["build"]
    out["featured"] = m.get("featured") is True
    check(
        isinstance(m["screenshots"], list) and 1 <= len(m["screenshots"]) <= 10,
        "screenshots",
    )
    out["icon"] = m["icon"]
    out["screenshots"] = m["screenshots"]
    for pic in [m["icon"]] + m["screenshots"]:
        a = asset(pic)
        check(
            pic.lower().endswith((".jpg", ".jpeg", ".png", ".webp"))
            and a["size"] <= 4 * 1024 * 1024,
            "Изображение до 4 МБ: " + pic,
        )
    check(isinstance(m["files"], list) and 1 <= len(m["files"]) <= 20, "files")
    out["files"] = []
    for f in m["files"]:
        name = f["name"]
        a = asset(name)
        ext = name.rsplit(".", 1)[-1].lower()
        platform = f["platform"]
        check(
            ext in ("exe", "apk", "zip", "theme", "plugin")
            and platform in ("android", "windows", "all"),
            "Тип файла или платформа",
        )
        check(
            ext not in ("apk", "exe")
            or platform == {"apk": "android", "exe": "windows"}[ext],
            "Неверная платформа",
        )
        req = f["requirements"]
        check(isinstance(req, str) and 1 <= len(req) <= 300, "requirements")
        sha = digest(a)
        check(
            f["sha256"] == "auto" or f["sha256"].lower() == sha,
            "SHA-256 не совпадает: " + name,
        )
        out["files"].append(
            dict(
                name=name,
                platform=platform,
                requirements=req,
                sha256=sha,
                size=a["size"],
            )
        )
    return out


def build(items):
    seen = set()
    with concurrent.futures.ThreadPoolExecutor(4) as executor:
        releases = list(
            executor.map(
                release, (r for r in items if not r["draft"] and not r["prerelease"])
            )
        )
    for r in releases:
        key = (r["id"], r["build"])
        check(key not in seen, "Повтор id/build " + str(key))
        seen.add(key)
    releases.sort(key=lambda r: (r["id"], r["build"]), reverse=True)
    data = (
        json.dumps(
            dict(schema=1, releases=releases), ensure_ascii=False, separators=(",", ":")
        )
        + "\n"
    )
    check(len(data.encode()) <= MAX, "Индекс больше 8 МБ")
    return data


if __name__ == "__main__":
    data = build(list(pages("/releases")))
    Path("catalog.json").write_text(data, encoding="utf-8")
    print("Проверено версий:", len(json.loads(data)["releases"]))
