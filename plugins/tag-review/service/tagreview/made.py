"""What this plugin creates in Stash besides tags and names: scene markers, galleries, performers and their pictures.

Every creation leaves a note in the history. Undo goes through these notes backwards and takes away exactly what was
created, unless somebody has changed it in Stash since then.
"""

import base64
import hashlib


def data_url(jpeg):
    return "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()


class Maker:
    def __init__(self, svc):
        self.svc = svc

    async def make(self, x):
        """Create one thing, give a note for each step. Notes come as early as possible: if the next step fails, they are all that is known.

        {"type": "performer", "name", "jpeg" or None}         {"type": "picture", "perf", "jpeg"}
        {"type": "marker", "scene", "tag", "start", "end"}    {"type": "gallery", "title", "perfs", "tags", "images"}
        {"type": "images", "gallery", "images"}               more pictures for a gallery that exists
        """
        st, t = self.svc.stash, x["type"]
        if t == "performer":
            pid, img = await st.performer_add(x["name"], data_url(x["jpeg"]) if x.get("jpeg") else None)
            yield {"type": t, "id": pid, "name": x["name"], "img": img}
        elif t == "picture":
            img = await st.performer_image(x["perf"], data_url(x["jpeg"]))
            yield {"type": t, "perf": x["perf"], "sha": hashlib.sha256(x["jpeg"]).hexdigest(), "img": img}
        elif t == "marker":
            note = {"type": t, "scene": x["scene"], "tag": x["tag"], "start": x["start"], "end": x.get("end")}
            yield dict(note, id=await st.marker_add(**{k: note[k] for k in ("scene", "tag", "start", "end")}))
        elif t in ("gallery", "images"):
            gid = x.get("gallery")
            if t == "gallery":
                gid = await st.gallery_add(x["title"], x.get("perfs") or (), x.get("tags") or ())
                yield {"type": t, "id": gid, "title": x["title"]}
            yield {"type": "images", "gallery": gid, "ids": x["images"]}
            await st.gallery_images(gid, x["images"], True)
        else:
            raise ValueError(t)

    async def unmake(self, notes):
        """Take creations back, the last one first. Returns the notes of those that are really gone."""
        st, out = self.svc.stash, []
        for x in reversed(notes):
            t = x["type"]
            if t == "marker":
                there = (await st.markers([x["scene"]])).get(x["scene"], ())
                ok = any(m["id"] == x["id"] and m["tag"] == x["tag"] and not m["title"] and abs(m["start"] - x["start"]) < 0.01
                         and abs((m["end"] or 0) - (x["end"] or 0)) < 0.01 for m in there)
                if ok:
                    await st.marker_del([x["id"]])
            elif t == "images":
                g = await st.gallery(x["gallery"])
                ok = g is not None
                if ok:
                    await st.gallery_images(x["gallery"], x["ids"], False)
            elif t == "gallery":
                g = await st.gallery(x["id"])
                ok = g is not None and g["count"] == 0 and g["title"] == x["title"]
                if ok:
                    await st.gallery_del(x["id"])
            elif t == "picture":
                now = await st.performer_picture(x["perf"])
                ok = now is not None and hashlib.sha256(now).hexdigest() == x["sha"]
                if ok:
                    await st.performer_image(x["perf"], None)
            elif t == "performer":
                p = await st.performer(x["id"])
                ok = p is not None and p["name"] == x["name"] and p["used"] == 0
                if ok:
                    await st.performer_del(x["id"])
            else:
                ok = False
            if ok:
                out.append(x)
        return out
