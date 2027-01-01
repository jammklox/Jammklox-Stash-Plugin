# Jammklox Stash Plugin

Plugins for [Stash](https://stashapp.cc/). One plugin source holds all of them:

Stash → **Settings → Plugins → Available Plugins → Add Source**, URL `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml`

| Plugin | What it does |
|---|---|
| [Erome & NudoStar Importer](#erome--nudostar-importer) | browse erome / NudoStar inside Stash and import selected files with metadata |
| [Beta Safe](plugins/beta-safe/README.md) | censors thumbnails and images with NudeNet, switchable with a navbar toggle (needs a one-time `sudo bash setup.sh` for its helper service) |
| [Image Duplicate Checker](plugins/image-duplicate-checker/README.md) | finds duplicate and near-duplicate images by phash, merges their metadata into the best copy and deletes the rest – like Stash's scene duplicate checker, fast enough for hundreds of thousands of images |
| [Stack Hub](plugins/stack-hub/README.md) | one page for the services around Stash (qBittorrent, Whisparr, Prowlarr, VPN, disks, backups), plus a "Tools" menu for plugin links |
| [Stash AI (local)](plugins/stashai-local/README.md) | suggests tags and markers from a scene's sprites, with a model server in your own network (fork of the community plugin) |
| [Tag Review](plugins/tag-review/README.md) | suggests tags, performers, scene markers, galleries and descriptions; you confirm them in a grid, one by one, by swiping on the phone or on a map of your library; with an inbox for new imports, naming of unknown people and a check of old tags; adds a color filter to Stash's Images and Scenes pages; makes funscripts for chosen scenes at night; learns from your answers (needs a one-time `sudo bash setup.sh` for its service) |
| [CWG](plugins/cwg/README.md) | caption and wallpaper generator: cuts people out of your own pictures, layers and recolors them and sets text on them, without any AI-generated image content; suggestions that learn your taste, an editor with layers, stored cutouts, mosaics of hundreds of pictures, matching sets, stories as a slideshow or film, wallpapers that move, and a new wallpaper every day for PC and phone (needs a one-time `sudo bash setup.sh` for its service) |
| [Aspect Ratio Filter](plugins/aspect-ratio-filter/README.md) | adds "Aspect ratio" to the filters on the left of Stash's Images and Scenes pages: presets in both directions, own ratios, exact, with a deviation, wider or narrower; no setup, no scan |
| [Stroker](plugins/stroker/README.md) | drives an OSSM and an OSR2+ from the browser: funscripts, strokes to the beat of the music, own patterns and programs, with limits for stroke, speed and acceleration, and the phone as remote control |
| [Remote Control](plugins/remote/README.md) | turns the phone into a remote control for Stash on the TV or computer: videos, Stash TV, pictures as a slideshow, Tag Review, Body Quiz, the duplicate checker and every other page, with search, suggestions and "play next" on the phone while the TV keeps playing; no app, no setup |

## Erome & NudoStar Importer

Browse **erome.com** albums and **nudostar.tv** models inside [Stash](https://stashapp.cc/), pick the images/videos you want, review the metadata and only then download them in full quality – with gallery, performers, studio and tags. A list of models / users / albums (importable from an old NudoStar scraper database and Firefox bookmarks) shows how much of each is already imported. Nothing is downloaded without you selecting it, unless you explicitly run the optional bulk task.

Tested with Stash v0.32.0. Needs only Python 3 (standard library, no `pip install`).

The plugin speaks English, or German if Stash's language (*Settings → Interface → Language*) is German.

### Installation

1. Stash → **Settings → Plugins → Available Plugins → Add Source**
   - Name: `Jammklox Stash Plugin` (any name works)
   - Source URL: `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml`
2. Reload, install **Erome & NudoStar Importer**.
3. Settings → Plugins → *Erome & NudoStar Importer*:
   - **Download folder (images)** – absolute path inside a Stash library that scans images, e.g. `/data/stash/images/importer`
   - **Download folder (videos)** – absolute path inside a library that scans videos (empty = image folder)
4. Open **Erome / NudoStar** in the top navigation (or go to `/erome-nudostar`).

If Stash cannot run the plugin, set *Settings → System → Python executable path* to `/usr/bin/python3`.

### What gets imported

| Source | Stash |
|---|---|
| erome album title | gallery / scene title |
| erome hashtags | tags (review: use existing, create, map to another tag, ignore – decisions can be remembered) |
| erome uploader | studio (default), performer or nothing – setting + per album in the review |
| erome upload date | date |
| erome images | images in a gallery `erome/<user>/<album id> <title>/` |
| erome videos | scenes in `<video folder>/erome/<user>/…`, linked to the album gallery |
| NudoStar model name / aliases | performer incl. aliases |
| NudoStar images | gallery `nudostar/<model>/`, files `slug_0001.jpg` (same naming as the classic scraper) |
| every import | marker tag `Erome/NudoStar Import` (configurable) and the source URL on gallery, images and scenes |

NudoStar has no tags or categories, so only performer data is available there.

Missing performers, studios and tags are never created silently in the manual flow – you confirm them in the review.

### Workflow

1. **Open** an erome album / user / search URL, a NudoStar model URL or model name – or click an entry in *My list*. You see small preview thumbnails; already imported files are marked.
2. **Select** single files (or all / only new), click *Review metadata* and set performers, studio, tags, title, date.
3. **Import** – only now the selected files are downloaded in full quality (original images, highest video resolution). It runs as Stash task: **Process import queue** (only this import) → Stash scan → **Finalize imports** (metadata). Progress: Stash job list and the *Queue* tab.
4. **My list** – NudoStar models, erome users and bookmarked erome albums with *imported / total* and *new*. *Update counts* (task **Check watchlist**) and ↻ only count – they never download. Each run counts the least recently checked entries first (setting *Watchlist entries per run*, default 500).

Optional: the task **Download new watchlist content** downloads everything not yet imported for the next batch of list entries with automatic metadata and **without review**. Only run or schedule it if you want that.

### Migration (old scraper / bookmarks)

Tab *Migration & settings* accepts:

Importing only fills *My list* – nothing is downloaded.

- `accounts_v2.db` / `accounts.db` of the classic NudoStar scraper (`accounts(acc, folder, num, newnum)`): every account becomes a list entry, keeping the folder name. Every image not yet imported into Stash counts as new (i.e. from #1); the old `num` is only shown as information.
- Firefox bookmarks: *Bookmarks → Manage bookmarks → Import and Backup → Export bookmarks to HTML* (or *Backup* as JSON), or `places.sqlite` copied while Firefox is closed. NudoStar model links, erome user links and erome album links become list entries.

Option *erome users: mark existing albums as known* makes only future albums count as new.

Tip: copy existing NudoStar folders to `<image folder>/nudostar/<folder>/` before the first run – existing files are not downloaded again.

### Settings

| Setting | Default | |
|---|---|---|
| Download folder (images) | – | required |
| Download folder (videos) | image folder | must be in a library that scans videos |
| Skip erome videos | off | |
| erome uploader becomes | `studio` | `studio`, `performer`, `none` |
| Import marker tag | `Erome/NudoStar Import` | `none` disables it |
| Auto-create unknown tags | off | only for the optional bulk task (no review) |
| Delay between requests (ms) | 300 | |
| Watchlist entries per run | 500 | entries per *Check* / bulk run, `-1` = all |
| Data folder | `<stash config>/plugin_data/erome-nudostar-importer` | watchlist, queue, history, mappings (SQLite) |

### Development

```
plugins/erome-nudostar-importer/
  main.py          entry point (raw interface, mode dispatch)
  importer.py      review, queue, download, scan, finalize
  watchlist.py     watchlist runs
  migrate.py       accounts DB / bookmarks import
  store.py         SQLite store
  stash_api.py     GraphQL client
  i18n.py          English / German messages (tr)
  sites/           erome.py, nudostar.py, base.py (HTTP)
  ui/              importer.js, importer.css
```

Quick parser test: `python3 -c "from sites import base, erome; print(erome.fetch_album(base.HttpClient(), 'ALBUMID'))"` inside the plugin folder.

`build_site.sh` builds the plugin source (`index.yml` + zip); the GitHub Action publishes it to GitHub Pages on every push to `main`.

Site markup can change at any time – parsers live in `sites/` and are easy to adjust.
