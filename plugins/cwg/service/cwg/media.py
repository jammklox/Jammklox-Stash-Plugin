"""The original pictures: read from the disk if we may, otherwise from Stash. Decoded ones stay in memory for a while."""

import asyncio
import collections
import io
import threading

from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 300_000_000


class NoPicture(ValueError):
    """There is no readable picture (deleted, damaged, a video)."""


def decode(src, need=0):
    """A picture in RGB, turned the right way. need: the long side it should have at least; JPEG can then be read smaller, which is much quicker."""
    try:
        with Image.open(src) as im:
            size = im.size
            if need and im.format == "JPEG":
                k = need / max(size)
                im.draft("RGB", (max(1, int(size[0] * k)), max(1, int(size[1] * k))))
            im.load()
            turned = im.getexif().get(0x0112, 1) in (5, 6, 7, 8)
            out = ImageOps.exif_transpose(im)
            if out.mode in ("RGBA", "LA", "PA") or "transparency" in out.info:
                out = out.convert("RGBA")
                ground = Image.new("RGB", out.size, (255, 255, 255))
                ground.paste(out, mask=out.getchannel("A"))
                out = ground
            out = out.convert("RGB") if out.mode != "RGB" else out
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise NoPicture("the picture cannot be read (%s)" % exc) from exc
    return out, (size[::-1] if turned else size)


class Media:
    def __init__(self, stash, store, limit=700_000_000):
        self.stash, self.store, self.limit = stash, store, limit
        self.kept, self.bytes, self.lock = collections.OrderedDict(), 0, threading.Lock()        # picture -> (image, real size)
        self.busy, self.gate = {}, asyncio.Semaphore(4)

    def _kept(self, pic, need):
        with self.lock:
            hit = self.kept.get(pic)
            if hit and (max(hit[0].size) >= max(hit[1]) or need and max(hit[0].size) >= need):
                self.kept.move_to_end(pic)
                return hit
        return None

    def _keep(self, pic, im, size):
        cost = lambda x: x[0].width * x[0].height * 3  # noqa: E731
        with self.lock:
            old = self.kept.pop(pic, None)
            self.bytes += cost((im, size)) - (cost(old) if old else 0)
            self.kept[pic] = (im, size)
            while self.bytes > self.limit and len(self.kept) > 1:
                self.bytes -= cost(self.kept.popitem(last=False)[1])

    def forget(self, ids):
        with self.lock:
            for i in ids:
                old = self.kept.pop(i, None)
                if old:
                    self.bytes -= old[0].width * old[0].height * 3

    async def open(self, pic, need=0):
        """(picture, its real size). need: long side in pixels, 0 = everything it has. Whoever calls this has asked Sources.check() before."""
        hit = self._kept(pic, need)
        if hit:
            return hit
        lock = self.busy.setdefault(pic, asyncio.Lock())
        try:
            async with lock:
                hit = self._kept(pic, need)
                if hit:
                    return hit
                async with self.gate:
                    im, size = await self._read(pic, need)
                    self._keep(pic, im, size)
                    return im, size
        finally:
            if not lock.locked():
                self.busy.pop(pic, None)

    async def _read(self, pic, need):
        path = (self.store.one("SELECT path FROM pics WHERE id=?", (pic,)) or ("",))[0]
        if path:
            try:
                return await asyncio.to_thread(decode, path, need)
            except NoPicture:                            # in a ZIP archive, not mounted here, no permission: Stash can read it
                pass
        data = await self.stash.fetch("/image/%d/image" % pic)
        if not data:
            raise NoPicture("Stash has no file for picture %d" % pic)
        return await asyncio.to_thread(decode, io.BytesIO(data), need)

    async def same(self, pic, need):
        """Always exactly the same pixels, whatever the memory holds: for choices that have to come out the same another time."""
        return (await self._read(pic, need))[0]

    async def once(self, pic, short):
        """A copy with about this short side for a single use, past the memory."""
        im = self._kept(pic, 0) or await self._read(pic, 2 * short)
        k = short / min(im[0].size)
        return await asyncio.to_thread(im[0].resize, [max(1, round(v * k)) for v in im[0].size], Image.LANCZOS, None, 3.0) if k < 1 else im[0]

    async def small(self, pic, side):
        """A copy with this long side at most."""
        im, _ = await self.open(pic, side)
        if max(im.size) <= side:
            return im
        k = side / max(im.size)
        return await asyncio.to_thread(im.resize, (max(1, round(im.width * k)), max(1, round(im.height * k))), Image.LANCZOS, None, 3.0)
