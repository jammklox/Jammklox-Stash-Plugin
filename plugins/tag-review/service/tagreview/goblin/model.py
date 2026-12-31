"""The models of GoblinScript (github.com/ofs69/GoblinScript, MIT): download, and conversion of the big one.

The published encoder needs an Nvidia card or a new AMD card: its attention takes one packed input, its first layer is a 3D
convolution, it reads bytes and calculates in 16-bit floats. The same weights in the form that is made here run on any card
with a Vulkan driver, and on the processor: three inputs for the attention, a 2D convolution, 32-bit floats. The result is
the same up to the rounding of 16-bit floats.
"""

import json
import logging
import os
import shutil
import zipfile

import numpy as np

from ..models import fetch

log = logging.getLogger("tag-review")
BUNDLE = ("https://github.com/ofs69/GoblinScript/releases/download/bundle/bundle.zip", 282576611,
          "cac14a92d846989da2ea16ea19662cff52ea593ac0912c5fc4d541edb0c2073a")
PACK = "v0.5.1"                                      # which of the small models: the best one in the author's comparison
RES, CLIP, GRID, DIM = 384, 32, 24, 64               # what the encoder sees (frames of 384 x 384, 32 at a time) and gives (16 x 64 x 24 x 24)


def folder(model_dir):
    return os.path.join(model_dir, "goblin")


def ready(model_dir):
    return os.path.exists(os.path.join(folder(model_dir), "ready.json"))


def prepare(model_dir):
    """Download the bundle, convert the encoder, keep only what is needed."""
    out = folder(model_dir)
    if ready(model_dir):
        return out
    os.makedirs(out, exist_ok=True)
    pack = os.path.join(out, "bundle.zip")
    if fetch(pack, *BUNDLE):
        log.info("downloaded the funscript models")
    with zipfile.ZipFile(pack) as z:
        for name in z.namelist():
            part = name.split("/")
            if name.endswith("/") or ".." in part or part[0] == "packs" and part[1] != PACK:
                continue
            path = os.path.join(out, *part)
            os.makedirs(os.path.dirname(path), exist_ok=True)
            with z.open(name) as a, open(path + ".part", "wb") as b:
                shutil.copyfileobj(a, b, 1 << 20)
            os.replace(path + ".part", path)
    src = os.path.join(out, "vjepa_pca.onnx")
    convert(src, os.path.join(out, "encoder.onnx"))
    os.remove(src)
    os.remove(pack)
    with open(os.path.join(out, "ready.json"), "w", encoding="utf-8") as fh:
        json.dump({"bundle": BUNDLE[2]}, fh)
    log.info("funscript models are ready")
    return out


def manifest(model_dir):
    with open(os.path.join(folder(model_dir), "manifest.json"), encoding="utf-8") as fh:
        return json.load(fh)


def convert(src, dst):
    """The published encoder -> the one described above. Input x: what frames() makes of 32 frames."""
    import onnx
    from onnx import TensorProto as T, helper, numpy_helper
    m = onnx.load(src)
    g = m.graph
    nodes, init = list(g.node), {i.name: i for i in g.initializer}
    made = {o: n for n in nodes for o in n.output}
    at = next(i for i, n in enumerate(nodes) if n.op_type == "Conv")
    conv, view = nodes[at], nodes[at + 1]
    W = numpy_helper.to_array(init[conv.input[1]])                      # 768 filters x 3 colors x 2 frames x 16 x 16
    if W.shape != (768, 3, 2, 16, 16) or view.op_type != "Reshape" or view.input[0] != conv.output[0]:
        raise RuntimeError("unexpected encoder file")
    init[conv.input[1]].CopyFrom(numpy_helper.from_array(W.reshape(768, 6, 16, 16), conv.input[1]))
    g.initializer.append(numpy_helper.from_array(np.array([1, CLIP // 2 * GRID * GRID, 768], np.int64), "flat"))
    view.input[0] = "patches_t"
    body = [helper.make_node("Conv", ["x", conv.input[1], conv.input[2]], ["patches"], name="patches", kernel_shape=[16, 16], strides=[16, 16]),
            helper.make_node("Transpose", ["patches"], ["patches_t"], name="patches_t", perm=[1, 0, 2, 3])]
    attentions = 0
    for n in nodes[at + 1:]:
        if n.op_type == "MultiHeadAttention":
            pack, attentions = made[n.input[0]], attentions + 1
            if pack.op_type != "Concat" or len(pack.input) != 3:
                raise RuntimeError("unexpected encoder file")
            body.remove(pack)
            parts = ["%s_%s" % (n.output[0], k) for k in "qkv"]
            body += [helper.make_node("Reshape", [a, "flat"], [b], name=b) for a, b in zip(pack.input, parts)]
            a = {x.name: helper.get_attribute_value(x) for x in n.attribute}
            n = helper.make_node("MultiHeadAttention", parts, list(n.output), name=n.name, domain="com.microsoft", num_heads=a["num_heads"], scale=a["scale"])
        body.append(n)
    if attentions != 12:
        raise RuntimeError("unexpected encoder file")
    need, head = {i for n in body for i in n.input}, []                 # tables that do not depend on the frames stand before the convolution
    for n in reversed(nodes[:at]):
        if any(o in need for o in n.output):
            head.insert(0, n)
            need.update(n.input)
    del g.node[:], g.input[:], g.value_info[:]
    g.node.extend(head + body)
    for n in g.node:
        for a in n.attribute:
            if n.op_type == "Cast" and a.name == "to" and a.i == T.FLOAT16:
                a.i = T.FLOAT
    keep = [i for i in g.initializer if i.name in need]
    for i in keep:
        if i.data_type == T.FLOAT16:
            i.CopyFrom(numpy_helper.from_array(numpy_helper.to_array(i).astype(np.float32), i.name))
    keep = [onnx.TensorProto.FromString(i.SerializeToString()) for i in keep]
    del g.initializer[:]
    g.initializer.extend(keep)
    g.input.append(helper.make_tensor_value_info("x", T.FLOAT, [CLIP // 2, 6, RES, RES]))
    onnx.save(m, dst + ".part")
    os.replace(dst + ".part", dst)


MEAN, STD = np.array([0.485, 0.456, 0.406], np.float32) * 255, np.array([0.229, 0.224, 0.225], np.float32) * 255


def frames(rgb):
    """32 frames (32 x 384 x 384 x 3 bytes) -> the encoder's input."""
    v = ((rgb.astype(np.float32) - MEAN) / STD).transpose(0, 3, 1, 2)
    return np.stack([v[0::2], v[1::2]], 2).reshape(CLIP // 2, 6, RES, RES)
