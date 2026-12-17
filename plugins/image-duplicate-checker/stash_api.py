"""Small Stash GraphQL client for the raw plugin interface (stdlib only)."""

import json
import urllib.error
import urllib.request

PLUGIN_ID = "image-duplicate-checker"


def _get(mapping, key, default=None):
    if not isinstance(mapping, dict):
        return default
    if key in mapping:
        return mapping[key]
    lowered = key.lower()
    for k, v in mapping.items():
        if str(k).lower() == lowered:
            return v
    return default


class StashError(Exception):
    pass


class Stash:
    def __init__(self, server_connection):
        conn = dict(server_connection or {})
        scheme = str(_get(conn, "Scheme", "http") or "http").lower()
        host = str(_get(conn, "Host", "") or _get(conn, "Domain", "") or "localhost")
        if host in ("0.0.0.0", "::", ""):
            host = "127.0.0.1"
        if ":" in host and not host.startswith("["):
            host = "[" + host + "]"
        port = int(_get(conn, "Port", 9999) or 9999)
        self.url = "%s://%s:%d/graphql" % (scheme, host, port)
        self.config_dir = _get(conn, "Dir", "") or ""
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": PLUGIN_ID,
        }
        api_key = _get(conn, "ApiKey")
        if api_key:
            self.headers["ApiKey"] = str(api_key)
        cookie = _get(conn, "SessionCookie")
        value = _get(cookie, "Value") if isinstance(cookie, dict) else cookie
        if value:
            self.headers["Cookie"] = "session=" + str(value)

    def query(self, query, variables=None, timeout=300):
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        request = urllib.request.Request(self.url, data=body, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise StashError("Stash GraphQL HTTP %s: %s" % (exc.code, detail))
        except urllib.error.URLError as exc:
            raise StashError("Cannot reach Stash at %s: %s" % (self.url, exc))
        if result.get("errors"):
            raise StashError("; ".join(e.get("message", "?") for e in result["errors"]))
        return result.get("data") or {}

    def environment(self):
        data = self.query("""
            query IDCEnv($ids: [ID!]) {
              configuration { interface { language } plugins(include: $ids) }
            }""", {"ids": [PLUGIN_ID]})
        conf = data.get("configuration") or {}
        return {
            "settings": (conf.get("plugins") or {}).get(PLUGIN_ID) or {},
            "language": (conf.get("interface") or {}).get("language") or "",
        }

    def iter_image_hashes(self, path=None, page_size=4000, with_galleries=False, progress=None):
        """Yield every image with its image-file phashes, page by page.

        Yields dicts {id, files: [(file_id, phash_hex|None, width, height, size, zip)], galleries}.
        Video files of image clips are skipped: their phash is a video phash and not
        comparable with image phashes.
        """
        image_filter = {}
        if path:
            image_filter["path"] = {"value": path, "modifier": "INCLUDES"}
        gal = "galleries { id }" if with_galleries else ""
        query = """
            query IDCHashes($f: ImageFilterType, $p: FindFilterType) {
              findImages(image_filter: $f, filter: $p) {
                count
                images {
                  id %s
                  visual_files {
                    ... on ImageFile { id size width height zip_file { id } fingerprint(type: "phash") }
                  }
                }
              }
            }""" % gal
        page, total, seen = 1, None, 0
        while True:
            data = self.query(query, {"f": image_filter, "p": {
                "page": page, "per_page": page_size, "sort": "id", "direction": "ASC"}})
            result = data.get("findImages") or {}
            if total is None:
                total = int(result.get("count") or 0)
            images = result.get("images") or []
            for img in images:
                files = []
                for f in img.get("visual_files") or []:
                    if not f or "width" not in f:
                        continue  # VideoFile (image clip)
                    files.append((str(f["id"]), f.get("fingerprint"), int(f.get("width") or 0),
                                  int(f.get("height") or 0), int(f.get("size") or 0),
                                  bool(f.get("zip_file"))))
                yield {"id": str(img["id"]), "files": files,
                       "galleries": {str(g["id"]) for g in img.get("galleries") or []}}
            seen += len(images)
            if progress and total:
                progress(seen, total)
            if len(images) < page_size or seen >= total:
                break
            page += 1

    def generate_phashes(self, image_ids=None):
        payload = {"imagePhashes": True, "overwrite": False}
        if image_ids:
            payload["imageIDs"] = [str(i) for i in image_ids]
        data = self.query("""
            mutation IDCGenerate($i: GenerateMetadataInput!) { metadataGenerate(input: $i) }""",
                          {"i": payload})
        return data.get("metadataGenerate")
