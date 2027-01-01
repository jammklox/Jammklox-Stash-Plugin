# CWG – technical notes

Caption and Wallpaper Generator (`plugins/cwg`). User docs: [plugins/cwg/README.md](../plugins/cwg/README.md). Notes on Stash itself are in [stash-plugin-lessons-learned.md](stash-plugin-lessons-learned.md).

```
page in Stash (route /cwg) ──/api/<name>──► service :9994 (aiohttp, systemd) ──GraphQL, originals──► Stash
PC, phone ──/day/<secret>/<screen>.jpg────►  ├─ beta-safe.db, tag-review.db, prints.f16: read only
                                             ├─ worker process: RTMO, MobileSAM, MODNet (ends after 3 minutes without work)
                                             ├─ film process: one for every film, with low priority
                                             ├─ language model in the own network (optional), or through Stash: task.py, mode "ask"
                                             └─ "Add to Stash" ──runPluginOperation──► task.py inside Stash ──► file ──► metadataScan ──► imageUpdate
```

A design is a **recipe**: JSON with layers, colors and a background, without a single number in pixels. `render.py` turns it into a picture of any size. The suggestions, the editor, the gallery, films and the finished file all use that same function.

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
| `taste.py` | what the user likes, from clicks, stars, the O counter and chosen tags |
| `mimic.py` | the style of a picture as numbers |
| `mosaic.py` | small copies of the library (`tiles.db`) and which one goes where |
| `recipe.py` | checks a recipe that comes from outside. Only known fields get through |
| `render.py`, `shapes.py`, `text.py`, `media.py` | drawing, patterns and shapes, line breaks and letters, originals from Stash |
| `motion.py`, `films.py`, `filmer.py` | planes and how they move, films and the preview, the process that writes the MP4 |
| `daily.py` | the wallpaper of the day |
| `writer.py` | ideas for texts from a language model |
| `jobs.py` | work that takes longer than a page should wait: progress, stop |
| `captions.py`, `gallery.py`, `stash.py`, `store.py` | texts, saved designs, sets and the way into Stash, GraphQL, SQLite |

| `ui/` | |
|---|---|
| `cwg.js` | comes last in the yml: calls to the service, fields, dialogs, tabs, the button on Stash's pictures. The others add a function to `window.CwgParts` and get its helpers as `kit` |
| `create.js`, `editor.js`, `cuts.js`, `captions.js`, `gallery.js`, `daily.js` | one tab each. `gallery.js` also has the settings |
| `play.js` | the player for stories, the dialog "Animate", the film dialog |

## Rules that must stay

- **Everything that shows pixels goes through `Sources.check()`.** The index is judged at every sync, but somebody may tag a picture right now. So `check()` asks Stash about exactly these pictures, and the answer counts for a minute. Lists show only what `allowed()` lets through. A new route that returns a picture also belongs into `server.IMAGES`, otherwise it gets past Beta Safe.
- **No private list, no pictures.** If Tag Review was ever there and its list cannot be read, `Sources.trouble` is set and nothing is allowed. Bad news count at once. Good news count only when every picture has been judged again, because the index was judged without the list in the meantime.
- **A blocked picture leaves nothing behind.** `Service.out()` drops its original, cutouts, previews, suggestions, small copy, films and wallpapers of the day. Saved designs stay, but are neither listed nor drawn. If the picture comes back, missing cutouts are made again (`Gallery.draw`). Only a mosaic goes on without one of its small pictures: another one takes the place.
- **`pics.out`** is the reason from the index. One with a `!` in front was found by `check()`. Such a picture is asked about again at every sync, since the reason (a tag of the performer, the title of a gallery) can go away without a new date of the picture.
- **Recipes come from outside.** `recipe.check()` is the only way in, also for suggestions sent back by the page. It drops every field it does not know, without a word. So whoever adds a field also adds it there, and tests the way from the page into the gallery and back.
- **Different people keep a visible outline** (`recipe.stickers`), also in front of a photo of somebody else. Who cannot be named counts as somebody different.
- **Nothing is invented.** Allowed for a source picture: cut, mirror, turn, resize, change colors. A test compares the inside of a cutout with the original.
- **CWG writes to Stash only after a click.** `task.py` runs with Stash's rights, so it trusts nobody: the folder has to be inside a library (asked from Stash, links followed), the name has to be one of CWG's, the content a picture, and a file that exists is never replaced.
- **`/day/` is the only address without a login.** It is off by default, compares the secret word with `hmac.compare_digest`, refuses addresses from the internet, and gives out nothing but one finished JPEG.
- **The language model is in the own network.** `writer.checked()` and the resolver `Home` refuse everything else, also a name that leads outside. `task.py` checks again, because it runs inside Stash's network, and lets only the two paths through that such a server needs. Pictures and names of performers are never sent.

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
- **Which of MobileSAM's four answers?** The score it gives itself is no help for parts. With 64 random choices of 1 to 4 clicks, the answer with the best score was useless 23 to 34 times, the first answer once at most. So clicks take the first one. For a box alone (the suggestion in "Collect exact parts"), the box plus a click in its middle, and again the first answer, was right 80 of 80 times with boxes that were off by up to 15 %. Only whole people take the best of the three large answers.

## Generator

A layout is a generator function in `layouts.py`. It asks for pictures with `yield`, looks at what it got, and returns the layers:

```python
@layout("halo", "wallpaper", cuts=1)
def halo(k):
    g, = yield [Want("cut", 0.7, 0.86)]         # a body for a place of this size; photos work the same way
    ...                                         # g.faces, g.cut["points"] and g.looks() tell what is where
    return [{"t": "shape", "shape": "circle", ...}, k.person(g, x, y, w, h)]
```

- `Maker._photo()` and `_body()` give every picture points: resolution, how much is cut off, is the chosen part visible, rating, taste, used lately, a near copy of something in the design. Then they add a bit of chance (`WARM`) and take the best one that Stash still allows.
- **The same four numbers (layout, pictures, colors, text) give the same design.** So chance always comes from `random.Random(seed)`, in the same order. Draw new random values after the old ones. The numbers are stored with the design (`made.seeds`), for variations later on. Designs from 0.1.0 have none.
- `take`: pictures that have to be in it. `keep`: what comes back from an older design (layout, pictures, palette, style, text). Sets, variations and the phone that goes with the PC are made with these two.
- `Maker.letters()` paints the design without its text, looks at what is really behind each text, and changes color, shade or plate until the contrast is high enough. A text layer with `spots` goes to the calmest of these places (layout *over*, own texts on wallpapers).
- To add something: a layout with `@layout` plus its name in `NAMES` (`cwg.js`) and its drawing in `create.js`; a color scheme in `colors.SCHEMES`; a pattern in `shapes.PATTERNS`; a look in `render.tone()`; a font in `text.BUILT_IN` with its license. Everything needs a name in both languages.

### Taste

`taste.py` only counts. For every tag, performer, part and pose: how much more often is it in liked pictures than by chance? For layouts, colors, looks and fonts: a factor from hearts and thumbs. Of each design only the last opinion counts. One suggestion in five ignores everything (`OPEN`), otherwise the choice would become narrower and narrower. The number for pictures decides which one, so the same numbers still give the same design as long as nothing new was learned.

It counts everything again after a click or a change in Stash, in a thread. `_library()` lets SQLite write the numbers of a picture into one text and numpy read them, because fetching 4 million rows one by one took more than twice as long and blocked the other threads.

### Mosaic

`tiles.db` has a small JPEG (short side 160) of every picture that was ever a candidate, and its colors in 3 × 3 fields for three shapes of tiles. `match()` lets the most striking places choose first, mirrored pictures count as candidates too, and no picture comes twice close to itself. `choose()` takes pictures that have a copy, plus a few hundred new ones: with a random choice out of 200,000, every mosaic would have to read thousands of pictures. The recipe contains the number of every tile. They are not in `design_pics`, and `render.pictures()` names only the large picture; the tiles are in `render.tiles()`.

### Copied style

`mimic.study()` measures a palette, a curve of brightness, tints, grain, vignette, a frame and the number of panels. Only these numbers are stored (`manners`). `render._like()` brings another picture closer to them.

## Things that move

- `motion.planes()` turns a recipe into a few planes: ground, pictures, every body, text. Each is painted once on black and once on white; the difference is how opaque it is. So blur, glow and shadows need no code of their own.
- A body that is also in the photo behind it steps out of it: behind it the photo gets the blurred colors around the hole (`closing a hole` in the tests). Nothing is invented there.
- `frames()` moves the planes on a closed path. The preview in `play.js` and the HTML file use the same formula. Change all three together.
- `filmer.py` writes the MP4 in a process of its own, with PyAV and `nice 15`. In a thread of the service everything else became 3 to 10 times slower. It answers with lines of JSON; if it is killed, only this film fails.
- A story takes its timing from `gallery.groups()`: as long as the text takes to read.
- Stash's policy allows films only from Stash itself or as `blob:`. So the page fetches the film and plays the blob.

## Every day

A screen has a *slot*, for example `2027-01-01T18` for "every 6 hours". The first request in a new slot makes the picture, and `tidy()` makes it in advance. `days` remembers the last 40, so that saved designs do not repeat. A screen with `with` takes the pictures, colors and style of another one. `_forget()` also empties the screens that go with it.

The script for Windows runs with `conhost.exe --headless`, otherwise a window flashes up every hour. It compares the new file with the old one and touches the wallpaper only when it has changed.

## Work in the background

`Jobs` has one line per kind (film, mosaic, texts), so a film does not hold up a mosaic. `job.step()` raises `Stopped` when nobody wants the result any more; call it often. The page asks `job` while it waits, and `state` names everything that is running. `start(…, sign)` does not begin work with the same sign a second time while it waits or runs, so a double click makes one film.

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
- `S.st` (the state with the settings) is replaced every five seconds. Never keep an element or a loaded picture on one of its objects; use a map with the key instead.
- A dialog takes the focus and gives it back. Otherwise the space bar presses the button behind it once more.
- What stores something goes through `kit.once`: a second click while the first one is being stored gets the same answer. In the cutout window `waiting`, `looking` and `saving` lock the tools. A key that is held down acts once; only moving, sizes and undo repeat (`onKey`).
- The editor compares before it takes a design for saved: what was changed while the answer was on its way is still "not saved".

## Speed

Measured on a desktop computer with 3 to 4 threads, pictures of 12 to 24 megapixels:

| | |
|---|---|
| a cutout | 1.7 to 2.4 s (`setup.sh` measures it on the real machine and prints it) |
| a suggestion with finished cutouts, a preview | 20 to 40 ms, 0.1 s |
| a finished picture | 0.3 to 0.7 s in Full HD, 0.6 to 2 s in 4K |
| small copies for mosaics | about 120 per second. Much slower if Stash has no thumbnails yet |
| a moving wallpaper, 4 s in 1280 × 720 | 11 s |
| a story of three pictures, 10 s in 1280 × 720 | 24 to 40 s |
| learning the taste from 236,000 pictures with 4 million tags | 6 s after a change in Stash, half a second after a click |

## Debugging

- `journalctl -u cwg -f`, `curl -H "ApiKey: …" localhost:9994/api/state`.
- Data in `/var/lib/cwg`: `cwg.db`, `models`, `fonts`, `venv`. Large files are there as well or in the folder from `setup.sh --store` (`CWG_STORE`): `cuts/<last three digits>/<picture>_<who>.png`, `films/<number>.mp4`, `tiles.db`. `tiles.db` may be deleted while the service is stopped.
- Without systemd: `CWG_DATA=… CWG_PORT=… CWG_STASH_URL=… CWG_STASH_CONFIG=… sh service/run.sh`. `CWG_BETA_SAFE_DB` and `CWG_TAG_REVIEW` point to other copies of the neighbors' data, `CWG_BIND=127.0.0.1` keeps it local.
- After the yml got a new entry under `ui: javascript:`, Stash needs `reloadPlugins`.

## Tests

`python -m pytest tests/test_cwg.py tests/test_cwg_more.py -q` (needs numpy, Pillow, aiohttp, fonttools and av; with `-n 4` from pytest-xdist it takes two minutes). A simulated Stash with painted figures, a stand-in for the models and, for one test, a real child process that crashes. Among others: every route with a blocked picture, also by number and when the tag comes later; login, origin and public addresses; the private list missing, broken and during a sync; every layout in five shapes with difficult texts; the outline rule; preview against export; `task.py` the way Stash starts it. `test_cwg_more.py` has what came with 0.2.0: taste, copied styles, mosaics, planes against the picture, films, sets, wallpapers of the day, the language model and its addresses.

Not covered: the three models (checked by eye with public NASA pictures, and with the measurement above) and the page (checked in a browser against a throwaway Stash).
