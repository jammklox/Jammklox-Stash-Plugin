"""Short descriptions with a small vision language model (llama.cpp's llama-server, own process).

The model alone overlooks a lot. It gets the labels JoyTag is sure about as notes, which made a 2B
model better than models twice its size in the tests.
"""

import asyncio
import base64
import io
import os
import re

import numpy as np
from PIL import Image

PORT = 9995
SURE = 0.7
PROMPT = ("Describe this adult %s for a search index in two or three short, factual sentences. Say how many people there are, hair color, "
          "clothes or nudity (name the visible body parts), pose, any sexual act, the place and notable objects. "
          "Do not guess age, names or feelings. No introduction.")
PLAIN = {"fellatio": "oral sex on a penis", "pussy": "visible vagina", "ass": "visible butt", "thighhighs": "stockings", "penis": "visible penis",
         "nipples": "visible nipples", "1girl": "one woman", "2girls": "two women", "3girls": "three women", "2boys": "two men",
         "completely_nude": "fully naked", "cum": "semen", "sex_from_behind": "sex from behind", "cowgirl_position": "woman on top",
         "missionary": "missionary position", "vaginal": "vaginal sex", "anal": "anal sex", "yuri": "women having sex with each other",
         "paizuri": "penis between breasts", "cunnilingus": "licking a vagina", "twintails": "pigtails", "swimsuit": "swimsuit"}
NOT = re.compile(r"photo|real|solo|censor|watermark|signature|breast|looking|blush|smile|bangs|hetero|text|artist|web|lips|nose|1boy|simple|background|"
                 r"child|young|baby|loli|school|girl_|day$|closed|open_mouth|teeth|english|original|borrowed|cosplay|character|series|comic|parted|"
                 r"dated|medium|commentary|absurd|highres|cover|virtual|teen")


def notes(names, prob, limit=12):
    """JoyTag's sure labels in plain words."""
    o = [i for i in np.argsort(-prob) if prob[i] >= SURE and i < len(names) and not NOT.search(names[i]) and "(" not in names[i]]
    return ", ".join(PLAIN.get(names[i], names[i].replace("_", " ")) for i in o[:limit])


def clean(text):
    """Remove leftovers of thinking or an introduction, cut a sentence that broke off."""
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    text = re.sub(r"\s+", " ", re.sub(r"^\s*(here is|here's|sure|description)[^:.]{0,60}[:.]\s*", "", text, flags=re.I)).strip().strip('"*')
    if text and text[-1] not in ".!?" and "." in text:
        text = text[:text.rindex(".") + 1]
    return text


class Describer:
    slots = 3

    def __init__(self, cfg, http):
        self.cfg, self.http, self.proc = cfg, http, None
        self.exe = os.path.join(cfg.llama, "llama-server")
        self.model, self.mm = (os.path.join(cfg.model_dir, f) for f in ("describe.gguf", "describe-mm.gguf"))

    def available(self):
        return all(os.path.exists(p) for p in (self.exe, self.model, self.mm))

    async def start(self, gpu=True, threads=3):
        if self.proc and self.proc.returncode is None:
            return
        cmd = [self.exe, "-m", self.model, "--mmproj", self.mm, "--host", "127.0.0.1", "--port", str(PORT), "--jinja", "--no-webui",
               "-np", str(self.slots), "-c", str(2048 * self.slots), "-t", str(threads)]
        cmd += ["-ngl", "99", "-fa", "on"] if gpu else ["-ngl", "0", "--no-mmproj-offload"]
        env = dict(os.environ, LD_LIBRARY_PATH=self.cfg.llama, RADV_PERFTEST="nogttspill")
        self.log = open(os.path.join(self.cfg.data_dir, "describe.log"), "wb")
        self.proc = await asyncio.create_subprocess_exec(*cmd, env=env, stdout=self.log, stderr=self.log, preexec_fn=lambda: os.nice(10))
        for _ in range(240):
            if self.proc.returncode is not None:
                break
            try:
                async with self.http.get("http://127.0.0.1:%d/health" % PORT) as r:
                    if r.status == 200:
                        return
            except Exception:  # noqa: BLE001  - not up yet
                pass
            await asyncio.sleep(0.5)
        await self.stop()
        raise RuntimeError("the describing model did not start, see describe.log")

    async def stop(self):
        if self.proc and self.proc.returncode is None:
            self.proc.terminate()
            try:
                await asyncio.wait_for(self.proc.wait(), 10)
            except TimeoutError:
                self.proc.kill()
        self.proc = None

    async def ask(self, jpeg, facts, scene=False):
        def small():
            im = Image.open(io.BytesIO(jpeg)).convert("RGB")
            im.thumbnail((448, 448))
            b = io.BytesIO()
            im.save(b, "JPEG", quality=88)
            return base64.b64encode(b.getvalue()).decode()
        text = PROMPT % ("video, of which you see one frame," if scene else "picture")
        if facts:
            text += " Another program is sure about these facts, work them in: %s." % facts
        body = {"messages": [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + await asyncio.to_thread(small)}},
                                                          {"type": "text", "text": text}]}],
                "max_tokens": 120, "temperature": 0.2, "repeat_penalty": 1.05, "cache_prompt": False, "chat_template_kwargs": {"enable_thinking": False}}
        async with self.http.post("http://127.0.0.1:%d/v1/chat/completions" % PORT, json=body) as r:
            d = await r.json(content_type=None)
            if r.status != 200:
                raise RuntimeError(str(d)[:200])
        return clean(d["choices"][0]["message"]["content"] or "")
