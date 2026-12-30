"""The picture models: download, preparation, preprocessing. Used by the worker and for text."""

import hashlib
import logging
import os
import platform
import tarfile
import threading
import urllib.request

import numpy as np

log = logging.getLogger("tag-review")
HF = "https://huggingface.co/"
SIGLIP = HF + "onnx-community/siglip2-base-patch16-256-ONNX/resolve/d1114256522a37ffa257a0a58017348ab0058db2/"
FILES = {   # name: (url, bytes, sha256)
    "siglip2-vision.onnx": (SIGLIP + "onnx/vision_model.onnx", 371992072, "f5cb16728a704703f05516ded628397e11dbca4de2eb5db04b0c0bcee988aa7a"),
    "siglip2-text.onnx": (SIGLIP + "onnx/text_model_quantized.onnx", 283438275, "6f59b39d880c413042314b79302b74d0dd93b273caf8fbfdb1eb2df61a7fefd4"),
    "siglip2-tokenizer.json": (SIGLIP + "tokenizer.json", 34363039, "cb9140fae3ac5122c972d37adf83e1248471a38147ad76f8215c8872c6fd8322"),
    "joytag.onnx": (HF + "fancyfeast/joytag/resolve/6b7f16331a6ccf0fdce37d5a9564715f6e772b22/model.onnx", 366116154, "f85b7130e6e549b5b0822537007b7482e8c4c8e754c8d9a5bee08e27050e1097"),
    "joytag-tags.txt": (HF + "fancyfeast/joytag/resolve/6b7f16331a6ccf0fdce37d5a9564715f6e772b22/top_tags.txt", 76752, "32b1963a234af848643b2bbf47d8eff1f1c7889406810c57b980f41b2b9e01d0"),
    # InsightFace buffalo_l: free for non-commercial use only
    "face-det.onnx": (HF + "immich-app/buffalo_l/resolve/d09715916a0778919a770c343533641e250b8699/detection/model.onnx", 16923827, "5838f7fe053675b1c7a08b633df49e7af5495cee0493c7dcf6697200b85b5b91"),
    "face-rec.onnx": (HF + "immich-app/buffalo_l/resolve/d09715916a0778919a770c343533641e250b8699/recognition/model.onnx", 174383860, "4c06341c33c2ca1f86781dab0e829f88ad5b64be9fba56e56bc9ebdefc619e43"),
}
QWEN = HF + "unsloth/Qwen3.5-2B-GGUF/resolve/f6d5376be1edb4d416d56da11e5397a961aca8ae/"
DESCRIBE = {   # optional: the model that writes descriptions
    "describe.gguf": (QWEN + "Qwen3.5-2B-Q4_K_M.gguf", 1280835840, "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223"),
    "describe-mm.gguf": (QWEN + "mmproj-F16.gguf", 668227264, "7035e9cb8d7c6a9681d07eef9a364783e86ea4cd73faab2eabb4f43a101830c7"),
}
LLAMA = ("https://github.com/ggml-org/llama.cpp/releases/download/b13802/llama-b13802-bin-ubuntu-vulkan-x64.tar.gz", 33065409,
         "0397331f08943293e052157815f885820354086c6df97aa9b7b1a61e98db152b")


def fetch(path, url, size, sha):
    """Download once, resume if it breaks off, accept only the exact file."""
    if os.path.exists(path) and os.path.getsize(path) == size:
        return False
    part = path + ".part"
    for attempt in range(6):
        have = os.path.getsize(part) if os.path.exists(part) else 0
        if have > size:
            os.remove(part)
            have = 0
        if have < size:
            req = urllib.request.Request(url, headers={"User-Agent": "tag-review", "Range": "bytes=%d-" % have})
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


def prepare(model_dir):
    """Get all models and split JoyTag into fingerprint and head."""
    for name, (url, size, sha) in FILES.items():
        if name == "joytag.onnx" and all(os.path.exists(os.path.join(model_dir, f)) for f in ("joytag-feat.onnx", "joytag-head.npz")):
            continue
        if fetch(os.path.join(model_dir, name), url, size, sha):
            log.info("downloaded %s", name)
    if not os.path.exists(os.path.join(model_dir, "joytag-head.npz")):
        split_joytag(model_dir)


def prepare_describer(model_dir, llama_dir):
    """The optional describing model and the program that runs it (llama.cpp with Vulkan, x86-64 only)."""
    if platform.machine() not in ("x86_64", "AMD64"):
        raise SystemExit("descriptions need a 64-bit PC processor (x86-64)")
    for name, (url, size, sha) in DESCRIBE.items():
        if fetch(os.path.join(model_dir, name), url, size, sha):
            log.info("downloaded %s", name)
    if not os.path.exists(os.path.join(llama_dir, "llama-server")):
        pack = os.path.join(model_dir, "llama.tar.gz")
        fetch(pack, *LLAMA)
        os.makedirs(llama_dir, exist_ok=True)
        with tarfile.open(pack) as t:
            for m in t.getmembers():                                   # everything into one folder, without the folder of the archive
                m.name = os.path.basename(m.name)
                if m.name and (m.isfile() or m.issym()):
                    t.extract(m, llama_dir, filter="data")
        os.remove(pack)
        log.info("unpacked llama.cpp")


def split_joytag(model_dir):
    """Give the graph its last hidden layer as output; the labels are then one matrix product away."""
    import onnx
    from onnx import helper, numpy_helper
    src = os.path.join(model_dir, "joytag.onnx")
    m = onnx.load(src)
    last = m.graph.node[-1]
    if last.op_type != "Gemm":
        raise RuntimeError("unexpected JoyTag file")
    init = {i.name: i for i in m.graph.initializer}
    W, b = (numpy_helper.to_array(init[n]).astype(np.float32) for n in last.input[1:3])
    while len(m.graph.output):
        m.graph.output.pop()
    m.graph.output.append(helper.make_tensor_value_info(last.input[0], onnx.TensorProto.FLOAT, None))
    m.graph.node.remove(last)
    for n in last.input[1:3]:
        m.graph.initializer.remove(init[n])
    onnx.save(m, os.path.join(model_dir, "joytag-feat.onnx.part"))
    os.replace(os.path.join(model_dir, "joytag-feat.onnx.part"), os.path.join(model_dir, "joytag-feat.onnx"))
    np.savez(os.path.join(model_dir, "joytag-head.npz"), W=W, b=b)      # W: labels x 768
    os.remove(src)


def labels(model_dir):
    """JoyTag's labels: (names, W, b)."""
    with open(os.path.join(model_dir, "joytag-tags.txt"), encoding="utf-8") as fh:
        names = [x.strip() for x in fh if x.strip()]
    z = np.load(os.path.join(model_dir, "joytag-head.npz"))
    return names, z["W"], z["b"]


# ------------------------------------------------------------------ preprocessing
_JM, _JS = np.array([0.48145466, 0.4578275, 0.40821073], np.float32), np.array([0.26862954, 0.26130258, 0.27577711], np.float32)


def siglip_input(im):
    from PIL import Image
    return (np.asarray(im.resize((256, 256), Image.BICUBIC), np.float32) / 127.5 - 1).transpose(2, 0, 1)


def joytag_input(im):
    from PIL import Image
    m = max(im.size)
    c = Image.new("RGB", (m, m), (255, 255, 255))
    c.paste(im, ((m - im.width) // 2, (m - im.height) // 2))
    return ((np.asarray(c.resize((448, 448), Image.BICUBIC), np.float32) / 255 - _JM) / _JS).transpose(2, 0, 1)


class TextModel:
    """SigLIP 2's text side. Loaded on first use, dropped again by the service when idle."""

    def __init__(self, model_dir):
        self.dir, self.s, self.tk, self.lock = model_dir, None, None, threading.Lock()

    def encode(self, texts):
        import onnxruntime as ort
        from tokenizers import Tokenizer
        with self.lock:
            if self.s is None:
                o = ort.SessionOptions()
                o.log_severity_level = 3
                self.s = ort.InferenceSession(os.path.join(self.dir, "siglip2-text.onnx"), o, providers=["CPUExecutionProvider"])
                self.tk = Tokenizer.from_file(os.path.join(self.dir, "siglip2-tokenizer.json"))
                self.tk.no_padding()
                self.tk.no_truncation()
            out = []
            for t in texts:
                ids = self.tk.encode(t.lower()).ids
                ids = (ids if len(ids) <= 64 else ids[:63] + [1])
                x = np.array([ids + [0] * (64 - len(ids))], np.int64)
                names = [v.name for v in self.s.get_outputs()]
                v = self.s.run(["pooler_output"] if "pooler_output" in names else names[-1:], {"input_ids": x})[0].reshape(-1)
                out.append(v / np.linalg.norm(v))
            return np.stack(out).astype(np.float32)

    def drop(self):
        with self.lock:
            self.s = self.tk = None
