"""Which pictures may never be used. There is no switch for the first two lists.

  minors      words about minors or youth, an age under 18, or a performer who was under 18 when the picture was taken
  unaware     pictures that were taken or spread without the person's knowledge
  private     what Tag Review keeps private, and the tags the user leaves out here
  mine        what CWG has made itself

A reason is a short key; the page has the text for it. why() is a pure function, so the same rules hold for the index (at every
sync) and for a single picture right before it is used.
"""

import re

# The list of Tag Review (FIXED in its recipes.py) and some German words. A * stands for any ending.
GERMAN = ("minderjährig*", "minderjaehrig*", "schulmädchen*", "schulmaedchen*", "schuljunge*", "schulkind*", "schuluniform*", "kleinkind*", "kinder", "kindern", "kindergarten*", "grundschul*", "jugendliche*", "teenie*",
          "kleines mädchen", "kleine mädchen", "kleinen mädchen", "kleiner junge")
MINORS = ("teen*", "preteen*", "young*", "school*", "highschool*", "loli*", "shota*", "child*", "kid*", "toddler*", "baby*", "babies*", "minor*", "underage*",
          "jailbait", "barely legal", "little girl*", "little boy*", *GERMAN)
UNAWARE = ("candid", "candids", "spy", "spying", "spycam*", "spy cam*", "voyeur*", "leaked", "leak", "leaks", "hidden cam*", "upskirt*", "downblouse*", "creepshot*", "revenge porn",
           "non consensual", "nonconsensual", "stolen", "hacked", "deepfake*", "deep fake*", "nudify*", "unaware")
# In the names of folders and files only words that are never part of somebody's name.
MINORS_PATH = ("teen", "teens", "teenager*", "teenage", "preteen*", "schoolgirl*", "schoolboy*", "loli*", "shota*", "child", "children", "underage*", "jailbait", "barely legal", *GERMAN)
UNAWARE_PATH = ("candid", "candids", "spycam*", "spy cam*", "voyeur*", "leaked", "leaks", "hidden cam*", "upskirt*", "downblouse*", "creepshot*", "revenge porn", "deepfake*", "nudify*", "nudified")

# In captions "baby" or "young" are harmless, these are not.
MINORS_TEXT = ("teen", "teens", "teenage*", "preteen*", "schoolgirl*", "schoolboy*", "school girl*", "school boy*", "high school*", "highschool*", "middle school*", "elementary school*", "preschool*", "loli*", "shota*", "child",
               "children", "kid", "kids", "minor", "minors", "toddler*", "underage*", "jailbait", "barely legal", "little girl*", "little boy*", *GERMAN)

REASONS = ("minors", "unaware", "private", "left_out", "mine", "clip")


def pattern(words, more=""):
    p = [re.escape(w).replace(r"\*", r"\w*").replace(r"\ ", r"[ -]?") for w in words] + ([more] if more else [])
    return re.compile(r"\b(?:" + "|".join(p) + r")(?!\w)" if p else r"(?!)", re.I)


AGE = r"\d+[ -]?(?:(?:year|yr|yo)s?|jahre?|j(?:ä|ae)hrig\w*)\b.*"      # an age in years: as strict as Tag Review, whatever the number
YOUNG = r"(?:[1-9]|1[0-7]|ten|eleven|twelve|(?:thir|four|fif|six|seven)teen|(?:drei|vier|fünf|fuenf|sech|sieb)zehn)"
YOUNG_AGE = YOUNG + r"[ -]?(?:yo|y/o|(?:years?|yrs?)[ -]?old|jahre? (?:alt|jung)|j(?:ä|ae)hrig\w*)\b"
# "She is only 17." but not "You are 10 times better."
I_AM = (r"(?:(?:i['’]?m|(?:you|they)['’]?re|we['’]re|s?he['’]?s)|(?:i|you|they|we|she|he) (?:am|are|is|was|were|turned)|(?:ich|du|sie|er|wir) (?:bin|bist|ist|sind|war|warst|waren|wurde|werde|wird))"
        r"(?: (?:only|just|barely|now|still|erst|gerade|nur|noch|jetzt))* " + YOUNG + r"(?=\s*(?:$|[!?;)\n]|[.,:](?!\d)|and\b|but\b|und\b|aber\b))")
BAD_TAG, BAD_PATH = pattern(MINORS, AGE), pattern(MINORS_PATH, YOUNG_AGE)
BAD_TEXT = pattern(MINORS_TEXT, YOUNG_AGE + "|" + I_AM)
SECRET_TAG, SECRET_PATH = pattern(UNAWARE), pattern(UNAWARE_PATH)


def words_of(path):
    """"/x/My_candidPics2/a.jpg" -> "x My candid Pics 2 a jpg", so that whole words can be found."""
    s = re.sub(r"[^\w]+|_", " ", path or "")
    return re.sub(r"(?<=[a-z])(?=[A-Z])|(?<=[A-Za-z])(?=\d)", " ", s)


def tag_reason(name, aliases=()):
    for n in (name, *(aliases or ())):
        for v in (n, re.sub(r"[_\-/]+", " ", n)):
            if BAD_TAG.search(v):
                return "minors"
    for n in (name, *(aliases or ())):
        if SECRET_TAG.search(re.sub(r"[_/]+", " ", n)):
            return "unaware"
    return None


def path_reason(path):
    w = words_of(path)
    return "minors" if BAD_PATH.search(w) else "unaware" if SECRET_PATH.search(w) else None


def text_reason(text):
    """For captions: "minors" if it is about them, otherwise None."""
    return "minors" if BAD_TEXT.search(re.sub(r"[*_\\]+", "", text or "")) else None


def blocked_tags(tags, own=()):
    """tags: [(id, name, aliases, [parents])]. What is below a blocked tag is blocked as well. Returns {id: reason}."""
    own = {str(x).strip().lower() for x in own if str(x).strip()}
    out, kids = {}, {}
    for i, name, aliases, parents in tags:
        r = tag_reason(name, aliases) or ("left_out" if name.strip().lower() in own or own & {a.strip().lower() for a in aliases or ()} else None)
        if r:
            out[i] = r
        for p in parents or ():
            kids.setdefault(p, []).append(i)
    todo = list(out)
    while todo:
        p = todo.pop()
        for k in kids.get(p, ()):
            if k not in out:
                out[k] = out[p]
                todo.append(k)
    return out


def underage(born, date, today):
    """Was somebody born then under 18 on that day? Dates as 2001-02-03 or shorter; without a day the doubtful case counts as underage."""
    def parts(s, late):
        m = re.match(r"^(\d{4})(?:-(\d\d))?(?:-(\d\d))?", s or "")
        return m and (int(m[1]), int(m[2] or (12 if late else 1)), int(m[3] or (31 if late else 1)))
    b = parts(born, True)
    if not b:
        return False
    d = min(x for x in (parts(date, False), parts(today, False)) if x)
    return (d[0] - b[0] - ((d[1], d[2]) < (b[1], b[2]))) < 18


class Rules:
    """Everything that is needed to judge a picture."""

    def __init__(self, tags=None, perfs=None, private=(), mine=(), folder="", today="9999-12-31"):
        self.tags, self.perfs = tags or {}, perfs or {}           # blocked ones: {id: reason}
        self.born = {}                                            # performer -> date of birth
        self.private, self.mine = set(private), set(mine)         # ids of pictures
        self.folder, self.today = folder.rstrip("/"), today       # where "Add to Stash" writes

    def why(self, pic):
        """pic: {id, path, date, clip, tags, perfs, gallery_tags, titles}. None: it may be used."""
        for t in (*pic.get("tags", ()), *pic.get("gallery_tags", ())):
            if self.tags.get(t) in ("minors", "unaware"):
                return self.tags[t]
        if any(underage(self.born.get(p), pic.get("date"), self.today) for p in pic.get("perfs", ())):
            return "minors"
        r = next((self.perfs[p] for p in pic.get("perfs", ()) if self.perfs.get(p) in ("minors", "unaware")), None)
        r = r or next((x for x in map(path_reason, (pic.get("path"), *pic.get("titles", ()))) if x), None)
        if r:
            return r
        if pic["id"] in self.private or any(self.perfs.get(p) for p in pic.get("perfs", ())):
            return "private"
        if any(t in self.tags for t in (*pic.get("tags", ()), *pic.get("gallery_tags", ()))):
            return "left_out"
        if pic["id"] in self.mine or self.folder and (pic.get("path") or "").replace("\\", "/").startswith(self.folder + "/"):
            return "mine"
        return "clip" if pic.get("clip") else None
