"""nudostar.tv extractor.

Model page:  https://nudostar.tv/models/<slug>/
Image page:  https://nudostar.tv/models/<slug>/<num>/
Full image:  https://nudostar.tv/contents/<s0>/<s1>/<slug>/<bucket>/<slug>_<num:04>.jpg
Thumbnail:   same with _320px before .jpg
bucket = (num // 1000 + 1) * 1000   (1..999 -> 1000, 1000..1999 -> 2000, ...)
s0/s1 = first two slug characters, each kept if a letter a-z, else "-"
        (111-lillyy -> -/-/, k4yla668 -> k/-/, abigail-breslin -> a/b/)

The site has no tags or categories; the page title holds the model name and
aliases: "Name / alias / alias Nude OnlyFans - NudoStar.TV!".
"""

import re

from .base import NotFound, SiteError, clean_text

ROOT = "https://nudostar.tv"
SITE = "nudostar"

URL_RE = re.compile(
    r"(?:https?://)?(?:[a-z]{2}\.)?(?:www\.)?nudostar\.tv/models/([A-Za-z0-9._-]+)(?:/(\d+))?/?",
    re.I,
)
TITLE_RE = re.compile(r"<title>(.*?)</title>", re.S | re.I)


def parse_url(value):
    match = URL_RE.search(value or "")
    if not match:
        return None
    slug = match.group(1).lower()
    if slug in ("page",) or slug.startswith("next-"):
        return None
    num = int(match.group(2)) if match.group(2) else None
    return {"type": "model", "slug": slug, "num": num}


def slugify(name):
    value = (name or "").strip().lower()
    if parse_url(value):
        return parse_url(value)["slug"]
    value = re.sub(r"[^a-z0-9._-]+", "-", value)
    return value.strip("-")


def model_url(slug):
    return "%s/models/%s/" % (ROOT, slug)


def image_page_url(slug, num):
    return "%s/models/%s/%d/" % (ROOT, slug, num)


def _dir_char(char):
    """NudoStar folder letter: a-z stays, digits and . _ - become '-'."""
    return char if "a" <= char <= "z" else "-"


def image_url(slug, num, thumb=False):
    s0 = _dir_char(slug[0])
    s1 = _dir_char(slug[1] if len(slug) > 1 else slug[0])
    bucket = (num // 1000 + 1) * 1000
    suffix = "_320px" if thumb else ""
    return "%s/contents/%s/%s/%s/%d/%s_%04d%s.jpg" % (
        ROOT, s0, s1, slug, bucket, slug, num, suffix)


def media_key(slug, num):
    return "nudostar:%s:%d" % (slug, num)


def filename(slug, num):
    """Same naming scheme as the user's old scraper: acc_0001.jpg"""
    return "%s_%04d.jpg" % (slug, num)


def _names_from_title(page):
    match = TITLE_RE.search(page)
    title = clean_text(match.group(1)) if match else ""
    head = re.split(r"\s+Nude\b", title, maxsplit=1)[0]
    names = []
    for part in head.split(" / "):
        part = part.strip()
        if not part or ":" in part or "http" in part.lower() or len(part) > 60:
            continue
        if part.casefold() not in [n.casefold() for n in names]:
            names.append(part)
    return names


def fetch_model(client, slug):
    """Return model metadata with the current image count."""
    url = model_url(slug)
    try:
        page = client.get_text(url, referer=ROOT + "/")
    except NotFound:
        raise SiteError("NudoStar model '%s' not found" % slug)
    names = _names_from_title(page)
    numbers = [
        int(n) for n in re.findall(
            r"/contents/[^\"']*?/%s_(\d+)(?:_320px)?\.jpg" % re.escape(slug), page)
    ]
    count = max(numbers) if numbers else 0
    return {
        "site": SITE,
        "slug": slug,
        "name": names[0] if names else slug,
        "aliases": names[1:],
        "count": count,
        "page_url": url,
        "thumb": image_url(slug, count, thumb=True) if count else "",
    }


def probe_count(client, slug, start, max_gap=7, limit=9999):
    """Fallback like the old scraper: probe until max_gap misses in a row."""
    num = max(1, start)
    last_found = start - 1
    gap = 0
    while gap < max_gap and num <= limit:
        if client.exists(image_url(slug, num), referer=model_url(slug)):
            last_found = num
            gap = 0
        else:
            gap += 1
        num += 1
    return last_found


def model_items(model, start=1, end=None):
    """List of downloadable items for numbers start..end (inclusive)."""
    slug = model["slug"]
    end = model["count"] if end is None else end
    items = []
    for num in range(max(1, start), end + 1):
        items.append({
            "key": media_key(slug, num),
            "kind": "image",
            "num": num,
            "url": image_url(slug, num),
            "thumb": image_url(slug, num, thumb=True),
            "page_url": image_page_url(slug, num),
            "filename": filename(slug, num),
            "referer": model_url(slug),
        })
    return items


def draft_metadata(model):
    """Metadata proposal for a model gallery."""
    return {
        "site": SITE,
        "title": "NudoStar - %s" % model["name"],
        "urls": [model["page_url"]],
        "date": None,
        "details": "",
        "performers": [{"name": model["name"], "aliases": model.get("aliases") or []}],
        "studio": None,
        "tags": [],
    }
