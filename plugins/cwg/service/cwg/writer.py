"""Texts from a language model that runs at home. Off until the user switches it on.

Ollama, or any server with the interface of OpenAI (LM Studio, llama.cpp, text-generation-webui ...). Only addresses of the own network
are possible. The service asks the model directly; one that only answers inside Stash's container is asked through Stash (task.py).
What comes back are ideas. They become captions when the user accepts them.
"""

import asyncio
import ipaddress
import json
import re
import socket
import time
from urllib.parse import urlsplit

import aiohttp
from aiohttp.abc import AbstractResolver

from .captions import clean
from .rules import text_reason
from .text import plain

KINDS = {"ollama": ("/api/tags", "/api/chat"), "openai": ("/v1/models", "/v1/chat/completions")}       # which models there are, and where to ask
LENGTHS = {"short": "at most 8 words", "medium": "10 to 25 words", "long": "40 to 90 words", "story": "a little story in 3 to 5 parts of one or two sentences, with a line that only says --- between two parts"}
CHANGES = {"shorter": "Say the same in fewer words.", "other": "Say the same in other words.", "like": "Write new texts in the same style and mood.", "translate": "Translate it into the language named above. Keep its mood, its lines and its marks (# * ---).",
           "story": "Turn it into " + LENGTHS["story"] + "."}
AT_ONCE, MOST = 5, 60
RULES = """You write short texts that are set on pictures of a private collection.
- Everybody in the pictures is an adult. Never write about age, youth, school or family.
- No names, no hashtags, no emojis, no numbering, no explanations.
- Speak to the reader or describe a mood. Do not describe, judge or insult the person in the picture.
- Every text stands on its own and differs from the others.
- You may put *stars* around one to three important words, or begin with a headline: "# HEADLINE", then a new line.
Answer with JSON only: {"texts": ["first text", "second text"]}"""


def home(address):
    """Is this an address of the own network?"""
    ip = ipaddress.ip_address(str(address).split("%")[0])
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not (ip.is_global or ip.is_multicast or ip.is_unspecified)


def checked(url):
    """An address as it may be stored: http://host:port"""
    u = urlsplit(str(url or "").strip().rstrip("/"))
    if u.scheme != "http" or not u.hostname or u.username or u.query or u.path not in ("", "/v1", "/api"):
        raise ValueError("the address of the language model looks like http://192.168.1.5:11434")
    try:
        if not home(u.hostname):
            raise ValueError("only a language model in your own network can be used")
    except ValueError as exc:
        if "own network" in str(exc):
            raise
    return "http://%s%s" % ("[%s]" % u.hostname if ":" in u.hostname else u.hostname, ":%d" % u.port if u.port else "")


class Outside(OSError):
    """A name that leads out of the own network."""


class Home(AbstractResolver):
    """Looks up names, and refuses every answer outside of the own network."""

    async def resolve(self, host, port=0, family=socket.AF_INET):
        out = []
        for fam, _, proto, _, at in await asyncio.get_running_loop().getaddrinfo(host, port, type=socket.SOCK_STREAM):
            if not home(at[0]):
                raise Outside("%s is not in your own network" % host)
            out.append({"hostname": host, "host": at[0], "port": port, "family": fam, "proto": proto, "flags": socket.AI_NUMERICHOST})
        return out

    async def close(self):
        pass


def texts(answer):
    """The texts in an answer, whatever the model has put around them."""
    s = re.sub(r"(?s)<think>.*?</think>", "", str(answer or "")).strip()
    for a, b in (("{", "}"), ("[", "]")):
        if a in s and b in s:
            try:
                j = json.loads(s[s.index(a):s.rindex(b) + 1], strict=False)
            except ValueError:
                continue
            j = next((v for v in j.values() if isinstance(v, list)), list(j.values())) if isinstance(j, dict) else j
            out = [x if isinstance(x, str) else next((v for v in x.values() if isinstance(v, str)), "") if isinstance(x, dict) else "" for x in j]
            return [tidy(x) for x in out if tidy(x)]
    if s.startswith(("{", "[")):                         # broken off in the middle: what is complete counts
        return [tidy(json.loads('"%s"' % m, strict=False)) for m in re.findall(r'"((?:[^"\\]|\\.)+)"\s*[,\]]', s)]
    return [tidy(x) for x in (re.sub(r"^\s*(?:[-*•]|\d+[.)])\s+", "", v) for v in s.split("\n")) if tidy(x) and not x.rstrip().endswith(":")]


def tidy(t):
    t = re.sub(r"\*\*+", "*", str(t).replace("\\n", "\n")).strip()
    t = t[1:-1].strip() if len(t) > 2 and (t[0], t[-1]) in (('"', '"'), ("“", "”"), ("„", "“"), ("'", "'")) else t
    return re.sub(r"(?:\s*#\w+)+\s*$", "", t)            # hashtags at the end


def key(t):
    return re.sub(r"\W+", "", plain(t)).casefold()


class Writer:
    def __init__(self, store, stash, captions, jobs, settings):
        self.store, self.stash, self.captions, self.jobs, self.settings = store, stash, captions, jobs, settings

    # ------------------------------------------------------------------ the model
    async def _ask(self, s, path, body=None):
        url = checked(s["url"]) + path
        if s["via"] == "stash":
            r = await self.stash.operation({"mode": "ask", "url": url, "body": json.dumps(body) if body else ""})
            status, text = int(r["status"]), r["text"]
        else:
            try:
                async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(resolver=Home()), cookie_jar=aiohttp.DummyCookieJar(), timeout=aiohttp.ClientTimeout(total=900, connect=8), headers={"User-Agent": "cwg"}) as http:
                    async with http.request("POST" if body else "GET", url, json=body, allow_redirects=False) as res:
                        status, text = res.status, await res.text()
            except (aiohttp.ClientError, TimeoutError, OSError) as exc:
                if isinstance(getattr(exc, "os_error", exc), Outside):
                    raise ValueError("only a language model in your own network can be used") from exc
                raise ValueError("the language model does not answer: %s" % (exc or type(exc).__name__)) from exc
        try:
            j = json.loads(text)
        except ValueError:
            j = None
        if status != 200 or not isinstance(j, dict):
            e = j.get("error") if isinstance(j, dict) else None
            raise ValueError("the language model answered HTTP %d: %s" % (status, str(e.get("message") if isinstance(e, dict) else e or text)[:200]))
        return j

    async def models(self, s):
        """The names of the models at this address."""
        j = await self._ask(s, KINDS[s["kind"]][0])
        return [str(m.get("name") or m.get("id")) for m in j.get("models") or j.get("data") or ()][:200]

    async def _answer(self, s, question, n):
        talk = [{"role": "system", "content": RULES}, {"role": "user", "content": question}]
        if s["kind"] == "ollama":
            shape = {"type": "object", "properties": {"texts": {"type": "array", "items": {"type": "string"}}}, "required": ["texts"]}
            j = await self._ask(s, "/api/chat", {"model": s["model"], "messages": talk, "stream": False, "format": shape, "keep_alive": "5m", "options": {"temperature": 0.95, "num_predict": 260 * n}})
            return (j.get("message") or {}).get("content")
        j = await self._ask(s, "/v1/chat/completions", {"model": s["model"], "messages": talk, "temperature": 0.95, "max_tokens": 260 * n})
        return ((j.get("choices") or [{}])[0].get("message") or {}).get("content")

    # ------------------------------------------------------------------ ideas
    def question(self, q, n, seen):
        """What the model is asked. q: {cat, lang, length, wish, like, text, change}"""
        name = next((c["name"] for c in self.captions.cats() if c["key"] == q.get("cat")), "anything")
        out = ["Write %d texts." % n if n > 1 else "Write one text.", "Language: %s." % (str(q.get("lang") or "English")[:40])]
        if q.get("text"):
            out.append("This is the text to work with:\n%s\n" % q["text"])
            out.append(CHANGES.get(q.get("change"), CHANGES["other"]))
        else:
            out.append("Topic: %s." % name)
            out.append("Length of each text: %s." % LENGTHS.get(q.get("length"), LENGTHS["medium"]))
        if q.get("wish"):
            out.append("The user wishes: %s" % str(q["wish"])[:800])
        if q.get("like") and not q.get("text"):
            rows = self.store.q("SELECT text FROM captions WHERE cat=? AND (pack IS NULL OR pack<>'samples') ORDER BY fav DESC, random() LIMIT 4", (q.get("cat"),))
            if rows:
                out.append("Examples of the style the user likes. Do not repeat them:\n" + "\n".join("- " + json.dumps(r[0][:400], ensure_ascii=False) for r in rows))
        if seen:
            out.append("These are there already, write others:\n" + "\n".join("- " + plain(t)[:80].replace("\n", " ") for t in seen[-12:]))
        return "\n".join(out)

    def begin(self, q):
        """Starts to collect ideas. q: see question(), and n"""
        s = dict(self.settings["writer"])
        if not s["on"] or not s["model"]:
            raise ValueError("choose a language model in the settings first")
        if text_reason("\n".join(str(q.get(k) or "") for k in ("wish", "text"))):
            raise ValueError("texts about minors are not possible here")
        want, cat = max(1, min(MOST, int(q.get("n") or 10))), self.captions.cat(q.get("cat") or "own")

        async def work(job):
            job.step(0, want)
            names = [n.casefold() for n, in self.store.q("SELECT name FROM perfs") if " " in n.strip()]
            have, mine, empty = {key(t) for t, in self.store.q("SELECT text FROM captions UNION ALL SELECT text FROM ideas")}, [], 0
            while len(mine) < want and empty < 3:
                n, new = min(AT_ONCE if q.get("length") != "story" else 2, want - len(mine)), 0
                for t in texts(await self._answer(s, self.question(q, n, mine), n)):
                    try:
                        t = clean(t)
                    except ValueError:                    # empty, much too long, or about minors
                        continue
                    low = plain(t).casefold()
                    if len(t) > 2000 or key(t) in have or any(x in low for x in names) or len(mine) >= want:
                        continue
                    have.add(key(t))
                    mine.append(t)
                    self.store.x("INSERT INTO ideas (text, cat, tags, at) VALUES (?, ?, ?, ?)", (t, cat, str(q.get("tags") or "")[:200], time.time()))
                    new += 1
                empty = 0 if new else empty + 1
                job.step(len(mine))
            if not mine:
                raise ValueError("the model has written nothing that can be used")
            return {"n": len(mine)}
        return self.jobs.start("writer", work, cat)

    def ideas(self):
        return [{"id": i, "text": t, "cat": c, "tags": [x for x in g.split(",") if x]} for i, t, c, g in self.store.q("SELECT id, text, cat, tags FROM ideas ORDER BY id DESC LIMIT 300")]

    def take(self, rows):
        """Ideas become captions: [{id, text, cat}], perhaps changed by the user."""
        out = self.captions.add([{"text": r["text"], "cat": r.get("cat") or "own", "tags": [*(r.get("tags") or ()), "ai"]} for r in rows], "ai")
        self.drop([r["id"] for r in rows])
        return out

    def drop(self, ids):
        self.store.many("DELETE FROM ideas WHERE id=?", [(int(i),) for i in ids])
