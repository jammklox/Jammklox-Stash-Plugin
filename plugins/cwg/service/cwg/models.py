"""The three small models that find outlines: where they come from. They only say where a person is, they never paint."""

import hashlib
import logging
import os
import urllib.request

log = logging.getLogger("cwg")
HF = "https://huggingface.co/"
FILES = {   # name: (url, bytes, sha256)
    # RTMO (OpenMMLab, Apache-2.0): people and 17 points of each body
    "rtmo-s.onnx": (HF + "Xenova/RTMO-s/resolve/d8c526187f341d287753831c9c8b1ecc4855bba1/onnx/model.onnx", 39636400,
                    "1cd6a3517658903233e9ccb78666554862f57f0944b6886e2048093594aef4e7"),
    # MobileSAM (Kyung Hee University, Apache-2.0): everything that belongs to one body or to a click
    "sam-encoder.onnx": (HF + "Acly/MobileSAM/resolve/0d3b403339b4674a82493d5e97964dd78089ddc8/mobile_sam_image_encoder.onnx", 28157093,
                         "580f5fb648ea1062c0aabc26217aed56921985f03f0cbbd852bba81d760cc749"),
    "sam-decoder.onnx": (HF + "Acly/MobileSAM/resolve/0d3b403339b4674a82493d5e97964dd78089ddc8/sam_mask_decoder_multi.onnx", 16496559,
                         "8976b90a87ba50a6a72217a5ff994f7d25ce16f2229fcc1ed259e1294c622ffe"),
    # MODNet (City University of Hong Kong, Apache-2.0): fine edges and hair
    "modnet.onnx": (HF + "Xenova/modnet/resolve/fa2fa546052fba4c08921230a26cc69a333fca12/onnx/model.onnx", 25888640,
                    "07c308cf0fc7e6e8b2065a12ed7fc07e1de8febb7dc7839d7b7f15dd66584df9"),
}


def fetch(path, url, size, sha):
    """Download once, resume if it breaks off, accept only the exact file."""
    if os.path.exists(path) and os.path.getsize(path) == size:
        return False
    part = path + ".part"
    for _ in range(6):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have > size:
            os.remove(part)
            have = 0
        if have < size:
            req = urllib.request.Request(url, headers={"User-Agent": "cwg", "Range": "bytes=%d-" % have})
            try:
                with urllib.request.urlopen(req, timeout=60) as r, open(part, "ab" if r.status == 206 else "wb") as fh:
                    while True:
                        b = r.read(1 << 20)
                        if not b:
                            break
                        fh.write(b)
            except OSError as exc:
                log.warning("download of %s broke off (%s), trying again", os.path.basename(path), exc)
                continue
        if os.path.getsize(part) == size:
            h = hashlib.sha256()
            with open(part, "rb") as fh:
                for b in iter(lambda: fh.read(1 << 20), b""):
                    h.update(b)
            if h.hexdigest() == sha:
                os.replace(part, path)
                return True
            os.remove(part)
            log.warning("%s arrived damaged, trying again", os.path.basename(path))
    raise RuntimeError("could not download %s" % url)


def prepare(folder):
    for name, (url, size, sha) in FILES.items():
        if fetch(os.path.join(folder, name), url, size, sha):
            log.info("downloaded %s", name)


def there(folder):
    return all(os.path.exists(os.path.join(folder, n)) and os.path.getsize(os.path.join(folder, n)) == f[1] for n, f in FILES.items())
