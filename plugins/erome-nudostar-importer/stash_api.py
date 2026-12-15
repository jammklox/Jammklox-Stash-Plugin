"""Small Stash GraphQL client for the raw plugin interface (stdlib only)."""

import json
import urllib.error
import urllib.request

PLUGIN_ID = "erome-nudostar-importer"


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
        self.plugin_dir = _get(conn, "PluginDir", "") or ""
        self.headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "erome-nudostar-importer",
        }
        api_key = _get(conn, "ApiKey")
        if api_key:
            self.headers["ApiKey"] = str(api_key)
        cookie = _get(conn, "SessionCookie")
        value = _get(cookie, "Value") if isinstance(cookie, dict) else cookie
        if value:
            self.headers["Cookie"] = "session=" + str(value)

    # ------------------------------------------------------------------ core
    def query(self, query, variables=None):
        body = json.dumps({"query": query, "variables": variables or {}}).encode()
        request = urllib.request.Request(self.url, data=body, headers=self.headers)
        try:
            with urllib.request.urlopen(request, timeout=120) as response:
                result = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", "replace")[:300]
            raise StashError("Stash GraphQL HTTP %s: %s" % (exc.code, detail))
        except urllib.error.URLError as exc:
            raise StashError("Cannot reach Stash at %s: %s" % (self.url, exc))
        if result.get("errors"):
            raise StashError("; ".join(e.get("message", "?") for e in result["errors"]))
        return result.get("data") or {}

    # ----------------------------------------------------------- settings
    def environment(self):
        data = self.query("""
            query ENNUEnv($ids: [ID!]) {
              configuration {
                general { stashes { path excludeImage excludeVideo }
                          createGalleriesFromFolders }
                interface { language }
                plugins(include: $ids)
              }
            }""", {"ids": [PLUGIN_ID]})
        conf = data.get("configuration") or {}
        general = conf.get("general") or {}
        plugins = conf.get("plugins") or {}
        return {
            "settings": plugins.get(PLUGIN_ID) or {},
            "stashes": general.get("stashes") or [],
            "folder_galleries": bool(general.get("createGalleriesFromFolders")),
            "language": (conf.get("interface") or {}).get("language") or "",
        }

    # ----------------------------------------------------------- entities
    def _find_named(self, kind, name):
        """kind: performer | tag | studio. Exact match on name or alias."""
        field = {"performer": "alias_list", "tag": "aliases", "studio": "aliases"}[kind]
        plural = {"performer": "findPerformers", "tag": "findTags",
                  "studio": "findStudios"}[kind]
        key = {"performer": "performers", "tag": "tags", "studio": "studios"}[kind]
        data = self.query("""
            query ENNUFind($f: FindFilterType) {
              %s(filter: $f) { %s { id name %s } }
            }""" % (plural, key, field), {"f": {"q": name, "per_page": 50}})
        wanted = (name or "").strip().casefold()
        candidates = (data.get(plural) or {}).get(key) or []
        for item in candidates:
            if (item.get("name") or "").strip().casefold() == wanted:
                return {"id": item["id"], "name": item["name"]}
        for item in candidates:
            for alias in item.get(field) or []:
                if (alias or "").strip().casefold() == wanted:
                    return {"id": item["id"], "name": item["name"]}
        return None

    def find_performer(self, name):
        return self._find_named("performer", name)

    def find_tag(self, name):
        return self._find_named("tag", name)

    def find_studio(self, name):
        return self._find_named("studio", name)

    def find_by_id(self, kind, entity_id):
        q = {"performer": "findPerformer", "tag": "findTag", "studio": "findStudio"}[kind]
        data = self.query("query ENNUById($id: ID!) { %s(id: $id) { id name } }" % q,
                          {"id": entity_id})
        return data.get(q)

    def create_performer(self, name, aliases=None, urls=None):
        payload = {"name": name}
        aliases = [a for a in (aliases or []) if a and a.casefold() != name.casefold()]
        if aliases:
            payload["alias_list"] = aliases
        if urls:
            payload["urls"] = urls
        data = self.query("""
            mutation ENNUPerfCreate($i: PerformerCreateInput!) {
              performerCreate(input: $i) { id name }
            }""", {"i": payload})
        return data["performerCreate"]

    def create_tag(self, name):
        data = self.query("""
            mutation ENNUTagCreate($i: TagCreateInput!) {
              tagCreate(input: $i) { id name }
            }""", {"i": {"name": name}})
        return data["tagCreate"]

    def create_studio(self, name, url=None):
        payload = {"name": name}
        if url:
            payload["urls"] = [url]
        data = self.query("""
            mutation ENNUStudioCreate($i: StudioCreateInput!) {
              studioCreate(input: $i) { id name }
            }""", {"i": payload})
        return data["studioCreate"]

    # ------------------------------------------------------------- media
    def images_in_folder(self, folder):
        data = self.query("""
            query ENNUImages($f: FindFilterType, $i: ImageFilterType) {
              findImages(filter: $f, image_filter: $i) {
                images {
                  id urls
                  performers { id } tags { id } studio { id }
                  galleries { id folder { path } }
                  visual_files { ... on ImageFile { path } ... on VideoFile { path } }
                }
              }
            }""", {"f": {"per_page": -1},
                   "i": {"path": {"value": folder, "modifier": "INCLUDES"}}})
        return (data.get("findImages") or {}).get("images") or []

    def scenes_in_folder(self, folder):
        data = self.query("""
            query ENNUScenes($f: FindFilterType, $s: SceneFilterType) {
              findScenes(filter: $f, scene_filter: $s) {
                scenes {
                  id title urls
                  performers { id } tags { id } studio { id } galleries { id }
                  files { path }
                }
              }
            }""", {"f": {"per_page": -1},
                   "s": {"path": {"value": folder, "modifier": "INCLUDES"}}})
        return (data.get("findScenes") or {}).get("scenes") or []

    def find_gallery_by_url(self, url):
        data = self.query("""
            query ENNUGallery($f: FindFilterType, $g: GalleryFilterType) {
              findGalleries(filter: $f, gallery_filter: $g) {
                galleries { id urls folder { path }
                            performers { id } tags { id } scenes { id } }
              }
            }""", {"f": {"per_page": 20},
                   "g": {"url": {"value": url, "modifier": "EQUALS"}}})
        for gallery in (data.get("findGalleries") or {}).get("galleries") or []:
            if url in (gallery.get("urls") or []):
                return gallery
        return None

    def find_gallery(self, gallery_id):
        data = self.query("""
            query ENNUGalleryId($id: ID!) {
              findGallery(id: $id) { id urls folder { path }
                                     performers { id } tags { id } scenes { id } }
            }""", {"id": gallery_id})
        return data.get("findGallery")

    def create_gallery(self, payload):
        data = self.query("""
            mutation ENNUGalleryCreate($i: GalleryCreateInput!) {
              galleryCreate(input: $i) { id }
            }""", {"i": payload})
        return data["galleryCreate"]["id"]

    def update_gallery(self, payload):
        self.query("""
            mutation ENNUGalleryUpdate($i: GalleryUpdateInput!) {
              galleryUpdate(input: $i) { id }
            }""", {"i": payload})

    def add_gallery_images(self, gallery_id, image_ids):
        if not image_ids:
            return
        self.query("""
            mutation ENNUAddImages($i: GalleryAddInput!) {
              addGalleryImages(input: $i)
            }""", {"i": {"gallery_id": gallery_id, "image_ids": image_ids}})

    def update_image(self, payload):
        self.query("""
            mutation ENNUImageUpdate($i: ImageUpdateInput!) {
              imageUpdate(input: $i) { id }
            }""", {"i": payload})

    def update_scene(self, payload):
        self.query("""
            mutation ENNUSceneUpdate($i: SceneUpdateInput!) {
              sceneUpdate(input: $i) { id }
            }""", {"i": payload})

    # -------------------------------------------------------------- jobs
    def scan(self, paths):
        data = self.query("""
            mutation ENNUScan($i: ScanMetadataInput!) { metadataScan(input: $i) }
            """, {"i": {"paths": list(dict.fromkeys(paths))}})
        return data.get("metadataScan")

    def find_job(self, job_id):
        try:
            data = self.query("""
                query ENNUJob($i: FindJobInput!) {
                  findJob(input: $i) { id status progress error }
                }""", {"i": {"id": job_id}})
        except StashError:
            return None
        return data.get("findJob")

    def run_task(self, task_name, args=None):
        data = self.query("""
            mutation ENNURunTask($p: ID!, $t: String!, $a: Map) {
              runPluginTask(plugin_id: $p, task_name: $t, args_map: $a)
            }""", {"p": PLUGIN_ID, "t": task_name, "a": args or {}})
        return data.get("runPluginTask")
