# CWG – technical notes

Caption and Wallpaper Generator (`plugins/cwg`). User docs: [plugins/cwg/README.md](../plugins/cwg/README.md). Notes on Stash itself are in [stash-plugin-lessons-learned.md](stash-plugin-lessons-learned.md).

```
page in Stash (route /cwg) ──/api/<name>──► service :9994 (aiohttp, systemd) ──GraphQL, originals──► Stash
                                             ├─ beta-safe.db, tag-review.db, prints.f16: read only
                                             ├─ worker process: RTMO, MobileSAM, MODNet (ends after 3 minutes without work)
                                             └─ "Add to Stash" ──runPluginOperation──► task.py inside Stash ──► file ──► metadataScan ──► imageUpdate
```

A design is a **recipe**: JSON with layers, colors and a background, without a single number in pixels. `render.py` turns it into a picture of any size. The suggestions, the editor, the gallery and the finished file all use that same function.

## Files

| `service/cwg/` | |
|---|---|
| `server.py` | HTTP: login, origin, which route shows pixels. One method `do_<name>` per route |
| `service.py` | settings, look at Stash every 15 minutes, cutouts at night, previews and suggestions kept in memory |
| `rules.py` | which pictures may never be used, as pure functions. Also the words that are refused in texts |
| `sources.py` | the index of usable pictures, `check()` right before use, finding by performer, part, pose, tag … |
| `neighbors.py`, `filters.py` | reads Beta Safe and Tag Review; Stash's saved filters (from Tag Review) |
| `cuts.py`, `worker.py`, `pipe.py`, `models.py`, `masks.py` | cutouts: store, child process, its protocol, download of the models, from the models' answers to one clean mask per person |
| `maker.py`, `layouts.py`, `colors.py` | the generator: what goes where, which pictures, which colors, can the text be read |
| `recipe.py` | checks a recipe that comes from outside. Only known fields get through |
| `render.py`, `shapes.py`, `text.py`, `media.py` | drawing, patterns and shapes, line breaks and letters, originals from Stash |
| `captions.py`, `gallery.py`, `stash.py`, `store.py` | texts, saved designs and the way into Stash, GraphQL, SQLite |

| `ui/` | |
|---|---|
| `cwg.js` | comes last in the yml: calls to the service, fields, dialogs, tabs. The others add a function to `window.CwgParts` and get its helpers as `kit` |
| `create.js`, `editor.js`, `cuts.js`, `captions.js`, `gallery.js` | one tab each. `gallery.js` also has the settings |

## Rules that must stay

- **Everything that shows pixels goes through `Sources.check()`.** The index is judged at every sync, but somebody may tag a picture right now. So `check()` asks Stash about exactly these pictures, and the answer counts for a minute. Lists show only what `allowed()` lets through. A new route that returns a picture also belongs into `server.IMAGES`, otherwise it gets past Beta Safe.
- **No private list, no pictures.** If Tag Review was ever there and its list cannot be read, `Sources.trouble` is set and nothing is allowed. Bad news count at once. Good news count only when every picture has been judged again, because the index was judged without the list in the meantime.
- **A blocked picture leaves nothing behind.** `Service.out()` drops its original, cutouts, previews and suggestions. Saved designs stay, but are neither listed nor drawn. If the picture comes back, missing cutouts are made again (`Gallery.draw`).
- **`pics.out`** is the reason from the index. One with a `!` in front was found by `check()`. Such a picture is asked about again at every sync, since the reason (a tag of the performer, the title of a gallery) can go away without a new date of the picture.
- **Recipes come from outside.** `recipe.check()` is the only way in, also for suggestions sent back by the page.
- **Different people keep a visible outline** (`recipe.stickers`), also in front of a photo of somebody else. Who cannot be named counts as somebody different.
- **Nothing is invented.** Allowed for a source picture: cut, mirror, turn, resize, change colors. A test compares the inside of a cutout with the original.
- **CWG writes to Stash only after a click.** `task.py` runs with Stash's rights, so it trusts nobody: the folder has to be inside a library (asked from Stash, links followed), the name has to be one of CWG's, the content a picture, and a file that exists is never replaced.

## Cutouts

1. RTMO-s finds people and 17 points of each body.
2. MobileSAM gets these points (and those of the others as "not this one") and says what belongs to the body.
3. MODNet gives fine edges for everybody together. It is believed only where MobileSAM agrees, or close to a head (hair).
4. `masks.fuse()` puts this together, gives every pixel to one person at most and removes crumbs.

- Stored is only the mask, 1,280 pixels on the long side, about 25 KB. `render.body()` fits it to the edges of the original when it draws, so a cutout has the full resolution.
- `who`: 0, 1, 2 … from big to small, 99 = everybody together, from 100 on = made by hand. `looked` says that somebody has tried, also if nobody was found.
- `neat` (0 to 1) falls with loose pieces, wide soft areas, frayed edges, and with every part of the outline that runs along somebody else (`touching`). The generator takes what has `masks.CLEAN` or more.
- `rev` changes with every correction and is part of the addresses of previews, so the browser never shows an old one.
- The worker may die: it is started again, and once more for the same picture. Then that picture fails, not the service.

## Generator

A layout is a generator function in `layouts.py`. It asks for pictures with `yield`, looks at what it got, and returns the layers:

```python
@layout("halo", "wallpaper", cuts=1)
def halo(k):
    g, = yield [Want("cut", 0.7, 0.86)]         # a body for a place of this size; photos work the same way
    ...                                         # g.faces, g.cut["points"] and g.looks() tell what is where
    return [{"t": "shape", "shape": "circle", ...}, k.person(g, x, y, w, h)]
```

- `Maker._photo()` and `_body()` give every picture points: resolution, how much is cut off, is the chosen part visible, rating, used lately, a near copy of something in the design. Then they add a bit of chance (`WARM`) and take the best one that Stash still allows.
- **The same four numbers (layout, pictures, colors, text) give the same design.** So chance always comes from `random.Random(seed)`, in the same order. Draw new random values after the old ones.
- `Maker.letters()` paints the design without its text, looks at what is really behind each text, and changes color, shade or plate until the contrast is high enough. A text layer with `spots` goes to the calmest of these places (layout *over*, own texts on wallpapers).
- To add something: a layout with `@layout` plus its name in `NAMES` (`cwg.js`) and its drawing in `create.js`; a color scheme in `colors.SCHEMES`; a pattern in `shapes.PATTERNS`; a look in `render.tone()`; a font in `text.BUILT_IN` with its license. Everything needs a name in both languages.

## Drawing: small traps

- FreeType refuses letters smaller than one pixel. Tiny previews need a lower limit for the size.
- `max(0, min(x, pw - cw))`, in this order: `pw - cw` can be -1e-13.
- Neon letters shine only on dark ground, elsewhere they are pale. `readable()` switches the effect off there.
- A word that ends with a non-breaking space must stay with the next one: the line breaking is our own, Pillow has none.
- A text can consist of marks only (`*****`). Then there are no lines, and `block.lines[-1]` fails.

## Page

- Every visible text is `T("English", "Deutsch")`.
- Stash's content policy has no `blob:` for pictures. What comes from a POST is therefore drawn into a canvas (`createImageBitmap`), everything else has an address of its own.
- The editor changes the recipe at once, moves the frame right away, and asks for a small picture while something moves and a large one afterwards.

## Speed

Measured on a desktop computer with 3 threads, pictures of 12 to 24 megapixels: a cutout 1.7 to 2.4 s, a suggestion with finished cutouts 20 to 40 ms, a preview 0.1 s, a finished picture 0.3 to 0.7 s in Full HD and 0.6 to 2 s in 4K. `setup.sh` measures a cutout on the real machine and prints it.

## Debugging

- `journalctl -u cwg -f`, `curl -H "ApiKey: …" localhost:9994/api/state`.
- Data in `/var/lib/cwg`: `cwg.db`, `cuts/<last three digits>/<picture>_<who>.png`, `models`, `fonts`, `venv`.
- Without systemd: `CWG_DATA=… CWG_PORT=… CWG_STASH_URL=… CWG_STASH_CONFIG=… sh service/run.sh`. `CWG_BETA_SAFE_DB` and `CWG_TAG_REVIEW` point to other copies of the neighbors' data, `CWG_BIND=127.0.0.1` keeps it local.
- After the yml got a new entry under `ui: javascript:`, Stash needs `reloadPlugins`.

## Tests

`python -m pytest tests/test_cwg.py -q` (needs numpy, Pillow, aiohttp and fonttools, takes a minute). A simulated Stash with painted figures, a stand-in for the models and, for one test, a real child process that crashes. Among others: every route with a blocked picture, also by number and when the tag comes later; login, origin and public addresses; the private list missing, broken and during a sync; every layout in five shapes with difficult texts; the outline rule; preview against export; `task.py` the way Stash starts it.

Not covered: the three models (checked by eye with public NASA pictures) and the page (checked in a browser against a throwaway Stash).
