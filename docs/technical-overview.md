# Technical overview – plugins in this repo

A map for debugging and adding features. The user-facing docs are the `README.md` files. Stash quirks are in [stash-plugin-lessons-learned.md](stash-plugin-lessons-learned.md). CWG has notes of its own: [cwg.md](cwg.md).

```
build_site.sh               zips plugins/*/ + writes index.yml (GitHub Pages, .github/workflows/deploy.yml)
plugins/erome-nudostar-importer/
plugins/cwg/                see cwg.md
plugins/beta-safe/
plugins/image-duplicate-checker/
plugins/stack-hub/
plugins/stashai-local/
plugins/tag-review/
plugins/aspect-ratio-filter/
plugins/stroker/
plugins/remote/
docs/
```

---

## 1. Erome & NudoStar Importer (`erome-nudostar-importer`)

**What it does:**
- Browse erome albums, users and searches, plus NudoStar models, inside Stash.
- Select files, review the metadata, download, scan, and apply the metadata.
- A watchlist counts new content.

Python stdlib only, `interface: raw`.

### Flow

```
UI (ui/importer.js, route /erome-nudostar)
  └─ runPluginOperation(mode=...)  ──► main.py handle(mode)       (synchronous, no job queue)
        preview / preview_many / review / enqueue / enqueue_many / queue_* / watch_* / migrate_* / mappings_*
  └─ runPluginTask("Process import queue") ──► importer.process_queue
        download files → metadataScan → queue runPluginTask("Finalize imports")
  └─ "Finalize imports" ──► importer.finalize: match scanned files, set gallery/scene/
        performer/studio/tags/title/date/URL, add marker tag, write history
Tasks page: Check watchlist (count only), Download new watchlist content (optional bulk)
```

### Files

| File | Role |
|---|---|
| `main.py` | entry point. Reads stdin, builds `Stash`, `Store` and `Config`, dispatches on `args.mode` |
| `importer.py` | `Config` (settings, path checks), `preview_url`, `review`, `build_payload`, `process_queue`, `finalize_entry` / `finalize` |
| `watchlist.py` | `check` (counts per entry) and `download` (bulk without review). Batches are sized by `watchlistBatch` |
| `migrate.py` | import of an old scraper `accounts_v2.db` and of Firefox bookmarks (HTML / JSON / places.sqlite) into the watchlist |
| `store.py` | SQLite in `<config>/plugin_data/erome-nudostar-importer`. Tables: `watchlist`, `queue`, `history` (imported keys), `mappings` (tag/performer decisions) |
| `stash_api.py` | GraphQL client: session cookie from `server_connection`, settings, find/create entities |
| `sites/base.py` | HTTP client (delay, retries) and `SiteError` |
| `sites/erome.py`, `sites/nudostar.py` | HTML parsers. **These break first when a site changes its markup** |
| `plog.py` | Stash log and progress protocol on stderr |
| `i18n.py` | message language: `tr(en, de)`. `main` sets it from Stash's interface language (`stash_api.environment()` reads `configuration.interface.language`) |
| `ui/importer.js`, `ui/importer.css` | plain-JS UI in the look of stash-ppics: card grid, spotlight viewer (`openSpotlight`, modes `select` / `classify`), selection drawer, 4-step review wizard, progress cards |

### Languages (0.5.0)

- English, or German when Stash's interface language starts with `de`. Both sides read the language from Stash's own setting, nothing to configure in the plugin.
- UI: every visible text is `T("English", "Deutsch")`. `loadLanguage()` asks `/graphql` on every mount and re-renders if the language changed; the last value is cached in localStorage (`ennu-lang`) so the first render is already right. Lists that hold labels (`TABS`, `FILTERS`, `STEPS`, `STATUS_LABEL`, `STATUS_TEXT`, `QSTEPS`) are functions, so they follow a language change.
- Python: messages returned to the UI or stored in the queue/list use `tr(en, de)`. Stored messages keep the language they were written in. Log lines are English only.
- Adding a language means extending `T()` / `tr()` with a third text, or switching both to a lookup table.

### Per-file metadata (0.3.0)

- The review wizard's step "Per file" (and the spotlight in `classify` mode) lets the user untick performers/tags per file.
- `enqueue` sends `exclude = {item_key: {"performers": [names], "tags": [names]}}`; `build_payload` keeps it (`clean_exclude`, only selected items).
- `finalize_entry` resolves every name to a Stash id once and gives each image/scene "all minus its exclusions" (`file_ids`). The gallery always gets everything; studio and the marker tag are never excluded.

### Several erome albums at once (0.4.0)

- In an erome listing (user, search, explore) the ✓ on a card marks the album; the selection (`S.albumSel`, `S.albumOrder`) survives paging within the same listing. "Next: select files" calls `preview_many` (`importer.preview_albums`): it loads every album, tags each item with `album_id` / `album_title` and returns `type: "multi"` with one draft per album plus `failed` for albums that could not be loaded.
- The gallery grid shows one group head per album (All / Only new / None). The review merges the drafts (`multiDraft`): entities remember their source albums, and files of other albums start excluded for album-specific tags/performers (shown as "from n of m albums").
- With more than one uploader the studio becomes `{per_album: true}` ("Uploader per album"): `main._enqueue_entry` resolves it per album to the uploader's studio. `remember_mappings` skips it.
- Submit uses `enqueue_many`: one queue entry (= one gallery) per album, each with only the entities that apply to its files (`multiPayload`), and one "Process import queue" task for all of them.

### Entity picker (0.4.0)

- Every place to add or map a performer, studio or tag is an `entityPicker`: empty focus shows "Recently used" (localStorage `ennu-recent-<kind>`) and "Often used in Stash" (top by scene + image count); typing searches names and aliases, ranks exact > prefix > usage, and offers "Create “x”". Keys: ↑ ↓ Enter Esc.
- The picker queries Stash's `/graphql` directly from the browser (`findEntities`), not through a plugin operation: that would start Python for each keystroke.

### Download progress (0.3.0)

- `HttpClient.download(progress=cb)` reports bytes per 256 KB chunk. `importer._Progress` writes JSON into `queue.progress` (column added by `Store` on start) every ~1.5 s and logs 25 % steps for files ≥ 20 MB.
- The UI polls `queue_list` every 2.5 s while something is active and shows file, MB, speed, ETA and the step (waiting → download → scan & metadata → done).
- In the browser, erome/NudoStar thumbnails and full-size images load with `referrerpolicy="no-referrer"`. erome **videos return 403 without erome's own Referer**, so the spotlight only shows the poster plus a link.

### Debugging

- Errors show up in the Stash log (*Settings → Logs*, prefix `[Plugin / Erome & NudoStar Importer]`) and in the plugin's *Queue* tab.
- Parser test inside the plugin folder: `python3 -c "from sites import base, erome; print(erome.fetch_album(base.HttpClient(), 'ID'))"`
- Remember the job order: a task must not wait for a scan it queued.

---

## 2. Beta Safe (`beta-safe`)

**What it does:** censors pictures with NudeNet while the `beta_safe=1` cookie is set. Originals are never touched.

It has two parts:

| Part | Runs as | Code |
|---|---|---|
| Stash plugin | inside Stash (UI) plus short task processes | `beta-safe.yml`, `task.py`, `ui/` |
| Helper | systemd `beta-safe.service` as the Stash user, port 9998 | `helper/run.sh`, `helper/beta_safe_helper/` |

### Request flow

```
Browser ─► helper :9998 (server.py dispatch)
   /beta-safe-api/*                       → REST for the UI / task.py (auth checked against Stash)
   websocket                              → proxy_ws → Stash
   media route AND cookie beta_safe=1     → Server.media()  (after stash.authorized())
        image thumbnail / image / preview, scene screenshot, performer, gallery cover, group
              → engine.censored(kind, id, full) → cached JPEG or fresh render; placeholder on timeout
        sprites, marker screenshots, gallery previews → obscured (whole picture pixelated + blurred)
        scene/marker previews → 204;  scene streams → 403 unless id in cookie beta_safe_reveal
   everything else                        → proxy() streaming pass-through (Host kept; media
                                             responses get Cache-Control: private, no-cache)
```

**The original is never returned in Beta Safe mode.** If detection takes longer than 8 s, an obscured placeholder is served instead.

### Detection pipeline (`engine.py`)

- **Media kinds and their source pictures** (`stash.SOURCES`):

  | Kind | Source picture |
  |---|---|
  | `image` | thumbnail |
  | `scene` | screenshot |
  | `performer` | image |
  | `gallery` | cover |
  | `group_front`, `group_back` | front / back image |

- **`_poll_loop`:**
  - Runs every `poll_minutes`. It calls `sync_changed()`, which uses GraphQL `find*` with `updated_at > watermark` (stored as `meta.wm_<group>`).
  - The results go through `db.bulk_seen`: new or changed items become `pending`.
  - The same loop calls `index.sync()` (`quiz_index.py`) for Body Quiz, see below.
- **Backlog and batches:**
  - `status='backlog'` means "known, not detected with the current model". *Add all media to the backlog* (`detect_all`) lists everything; *Re-detect everything* sets every row back to `backlog` with `model='-'` and keeps the old `dets` until new ones exist.
  - Batch jobs (`detect_batch`, `detect_candidates`, `prerender`) move up to `limit` backlog rows to `pending` with `priority=2` and a `batch` id; game candidates go first.
  - `task.py` pings `POST jobs/<mode>/ping` every 2 s. `engine._stopped()` cancels a task-started batch when no ping came for `HEARTBEAT` (15 s) and moves its pending rows back to `backlog`. This is needed because **Stash kills raw task processes without a signal** when you stop the job (verified), so `task.py` can't say goodbye itself. *Stop detection / pre-render* (`stop`) does the same at once.
  - The progress reported to Stash is `done / limit` of the batch.
- **`_detect_loop`:**
  - Takes pending rows, newest first (`priority` first), with `workers` items in flight at a time. In the pause window only `priority >= 2` rows (task batches) run.
  - `detect_item()` fetches the source and hashes it (`source_sha`). Detection is skipped if the sha and the model are unchanged.
  - Otherwise `worker.detect` runs in the `ProcessPoolExecutor` (nice 19), and the result is stored in `media.dets` as normalised boxes with score ≥ 0.2.
  - When Stash can't be reached, items stay pending. Real errors set `status='error'`, and errors are retried on every helper start.
- **Inline detection:**
  - When a browser asks for an item without detections, it is detected right away.
  - Background work holds at most `workers` pool slots, so an inline request waits for one job at most.
- **Render cache path:** `cache/<kind>/<thumb|full>/<id//1000>/<id>_<presetHash>_<detKey>.jpg`, where `detKey = sha1(source_sha|model)`.
  - Editing a preset changes its hash. The old files are deleted, and the cleanup job removes the files of unknown hashes and trims to `cache_max_gb`.
- **`detector.py`:** NudeNet v3 YOLOv8 export.
  - Preprocessing: pad to a square at the bottom/right, resize to 320 (640 for the 640m model), RGB/255, CHW.
  - Postprocessing: output `(1, 22, N)`, per-row max class score, class-agnostic NMS at IoU 0.45.
  - Labels are in `presets.LABELS`, in class-index order.
- **`render.py`:**
  - Every effect is relative to its box (blur radius, pixelate block count, bulge), so thumbnail and full image look the same.
  - `zoom`: lens bulge with numpy (source radius `r·((1−s)+s·r)`, 1.3–4× in the middle, seamless at the edge). `sticker`: blur underneath, then a sticker from `stickers/censor/` (or a built-in heart), picked and rotated from a seed of label + box, so thumbnail and full image match. The engine adds the folder and a fingerprint of its files to such presets (`_with_stickers`); the fingerprint is part of the cache key, so new stickers show without cleaning the cache.
  - The ellipse mask is feathered.
  - When no rule matches, the preset's `fallback` applies: `none`, `light` or `full`.

### Storage (`/var/lib/beta-safe/`)

```
venv/            (+ .req-sha: run.sh re-installs requirements when requirements.txt changes)
models/320n.onnx (from the PyPI wheel; 640m.onnx by hand – default model, falls back to 320n if missing)
beta-safe.db     media(kind,id,status,priority,batch,stash_updated,source_sha,model,width,height,dets,...),
                 presets(id,data,hash), settings(key,value JSON), meta(watermarks)
                 Body Quiz: img_index, img_perf, img_tag, performers, candidates,
                 players, game_presets, games, answers, mastery, achievements, stories, story_steps
cache/
stickers/{right,wrong,both}/   Body Quiz stickers (≤256 px PNG/WebP/GIF)
stickers/censor/               Beta Safe "sticker" effect (≤1024 px)
```

- The bootstrap configuration comes from environment variables set in the systemd unit: `BETA_SAFE_DATA`, `BETA_SAFE_PORT` and `BETA_SAFE_STASH_CONFIG`.
- The Stash URL and API key are read from Stash's `config.yml` (`config.py`).
- Runtime settings live in the DB. Their defaults and the default presets are in `presets.py`.

### Lifecycle

- `setup.sh` (root, once):
  - installs `python3-venv`,
  - creates the venv and the data directory owned by the Stash user,
  - gets the model with `run.sh --prepare`,
  - writes `/etc/systemd/system/beta-safe.service` with `PartOf` and `WantedBy` set to `stash.service`,
  - enables and starts the service.

  `--uninstall` and `--purge` remove it again.
- `server._watch_update` checks the version in `beta-safe.yml` every 20 s. When it changes, the helper sends itself SIGTERM, and systemd restarts it with the new code. That is how plugin updates take effect.
- `task.py` (Tasks page) POSTs `/beta-safe-api/jobs/<mode>` with the task's session cookie. It then follows `status.jobs[mode]` and reports the progress to Stash. Batch modes send `{"limit": batchSize, "task": true}` and ping the job every 2 s (see *Backlog and batches*).
- `run.sh --prepare` always makes sure 320n exists and then tries the configured model without failing, so a fresh install with the 640m default still starts.

### UI (`ui/beta-safe.js`)

- **Navbar** (`MainNavBar.UtilityItems`): one shield icon that sets the cookie and reloads (right-click opens `/beta-safe`). Below 1200 px Stash moves the icons of this area into the menu; CSS keeps the shield in the bar. Body Quiz is a **Game** tab among the other menu entries (`MainNavBar.MenuItems`).
- **Settings** (`patch.instead("PluginSettings")` for `pluginID === "beta-safe"`): the same page component as `/beta-safe`, with the tabs Status, Presets and Settings, above Stash's own rows for the plugin.
- **Settings page:** cards for status (`/status`), presets (editor plus `POST /preview` for unsaved settings) and settings. Built with a small DOM helper `h()`. Note that `append(el, child)` takes **one** child or an array.
- **`ScenePlayer` gate** (`patch.instead`): shows the censored cover until "Reveal". The original player is rendered as its own component (see lessons learned).
- **Body classes:**
  - `bs-on` hides hover videos with CSS.
  - `bs-nohelper` applies a blur safety net when the page doesn't come from the helper (no `/beta-safe-api/status`).

### Body Quiz (`quiz_index.py`, `game.py`, `story.py`, `ui/body-quiz.js`)

- **Index** (`QuizIndex.sync`, every poll): `stash.list_image_index` / `list_performer_index` fill `img_index` (original width/height, rating, performer count), `img_perf`, `img_tag` and `performers` (name, aliases, gender and look fields for distractors), with watermarks `meta.wm_idx_*`. *Rebuild Body Quiz index* re-reads everything.
- **Candidates** (`build_candidates`, pure function, unit-tested): for every image with dets and performers, decides which part (`presets.PARTS`, grouped NudeNet labels) belongs to which performer. Gendered labels need exactly one tagged performer of that gender, neutral labels exactly one performer (or one per gender if `neutral_multi`). More NudeNet faces of a gender than tagged performers sets `untagged`. Several boxes of one part become one union box when the union is ≤ 2.5× their summed area, otherwise a composite. `part_px = min(box_w·w, box_h·h)` in original pixels, so resolution filters are plain SQL. `detect_item` rebuilds an image's candidates after every detection.
- **Game flow** (`GameManager`, routes under `/beta-safe-api/game/`):
  - `start` → `Pool.load` (SQL on `candidates` + filters) → `Session`; `next_round` builds a round per type (`_r_who`, `_r_match`, `_r_find`, `_r_odd`, `_r_same`, `_r_train`, `_r_story`).
  - The public round contains only opaque tokens `game/img/<tok>`; the answer stays in the session. `answer` scores (`score_points`: base × difficulty + speed + streak), updates streak/shields/lives, Leitner `mastery`, the `answers` log, and unlocks `reveal/<tok>` for that round.
  - `end` / last round → `_finish_record`: XP, level, personal best, rank, achievements. Practice presets write nothing.
  - Pictures are rendered in the process pool (`worker.render_game` → `render.render_part` / `render_spotlight`, shapes in `GAME_SHAPES`); spotlight always hides faces. Zoom level is decided server-side from the round's elapsed time.
- **Stories** (`StoryManager`): `stories` + `story_steps(level, kind image|scene|preview, media_id, start, end)`. `move` steps the level per answer and sets `win`/`lose` at the ends; `_show` picks random media for the level (falling back towards 0 when a level, or a finale, is empty). Story scenes are streamed after the UI adds their id to the `beta_safe_reveal` cookie. Folder import uses `stash.media_under_path("/stories/")` and every file path of an item (Stash merges identical files into one item).
- **UI:** route `/body-quiz` with tabs Play / Presets / Stats / Leaderboard / Strip stories / Stickers & effects. Same `h()` helper as `beta-safe.js`; effects are a canvas particle engine (`FX`) plus WebAudio sounds (`Sound`), no libraries.

### Debugging

| Symptom | Look at |
|---|---|
| Body Quiz: "not enough pictures" | Play page pool info; `select part, count(*) from candidates group by part`; are performers tagged and gendered? Detected with 640m? Run *Rebuild Body Quiz index* |
| port 9998 unreachable | `systemctl status beta-safe`, `journalctl -u beta-safe -n 100` |
| everything pixelated / placeholders | model problem (status card), Stash API key missing (*no API key* warning), detection queue busy |
| item looks wrong | `sqlite3 /var/lib/beta-safe/beta-safe.db "select * from media where kind='image' and id=123"`, then try presets with the preview box on the Beta Safe page |
| login loops / 401 | `stash.authorized` (session cookie `session`), `login_disabled` |
| stale picture after edit | cache key = preset hash + source sha. Run *Clean up cache*, or delete `/var/lib/beta-safe/cache/<kind>` |

Running the helper by hand: `BETA_SAFE_DATA=/var/lib/beta-safe BETA_SAFE_STASH_CONFIG=~/.stash/config.yml sh helper/run.sh`. Stop the service first, because the port is taken otherwise.

### Not built yet (from the original spec)

- per-image full-resolution variants with a variant picker and "pin" in the image viewer
- multi-select "Censor selected" with a preset or ad-hoc settings
- sticker overlays (censoring with stickers; Body Quiz only uses them as effects)
- tiled or full-resolution re-detect, and running 640m on the first full-size open (GitHub issue: tiled re-detect of small boxes for game candidates)
- tag- or performer-based rule overrides
- Body Quiz: "Quiz this performer" and mastery badge on the performer page, "Quiz with this filter" for saved filters (GitHub issue)

---

## 3. Image Duplicate Checker (`image-duplicate-checker`)

**What it does:** groups images whose phashes are within a Hamming distance, then merges metadata into the kept copy and deletes the rest. Python stdlib only, `interface: raw`. User docs: [plugins/image-duplicate-checker/README.md](../plugins/image-duplicate-checker/README.md).

### Flow

```
UI (ui/image-duplicates.js, route /image-duplicates)
  └─ runPluginTask("Find duplicate images", args_map {mode: scan, distance, skip_same_gallery, path})
        main.scan: stash_api.iter_image_hashes (findImages, 4000 per page, ImageFile phash/size/w/h/zip)
        → grouping.find_groups → store results.json; progress in status.json (+ Stash progress)
  └─ polls runPluginOperation(mode=env) every 2 s and findJob(job id) while a search runs
  └─ runPluginOperation(mode=groups, page, per_page, sort) → open groups with per-image info
        [width, height, size, in_zip, phash, file_count]; details (paths, tags, galleries) come from
        /graphql in the browser
  └─ merge / delete / ignore / dismiss → mark the group done in results.json
```

### Files

| File | Role |
|---|---|
| `main.py` | entry point, `scan`, `groups_page`, `suggested_keep` (most pixels, then biggest file, then lowest id), `savings` (files of zip images don't count) |
| `grouping.py` | `find_groups(items, distance, galleries, skip_same_gallery, ignored)`. Identical hashes are collapsed first; `close_pairs` uses multi-index hashing: m blocks, radius `d // m` per block, `choose_blocks` picks m from a cost estimate (weights measured in CPython 3.12). Union-find over image ids, so all files of one image are one node |
| `merge.py` | `merge_payload` (pure): union of tags/performers/URLs, manual galleries only (`manual_galleries`), max rating, organized OR, fill empty title/code/details/photographer/date/studio, O-count sum. `merge` = `imageUpdate` + `imageIncrementO` × n (capped at 1000) + `imagesDestroy(delete_file, delete_generated, destroy_file_entry)` |
| `store.py` | `results.json` (groups, info, `done` group keys, `removed` ids), `status.json` (state running/done/error; `stale` after 120 s without update, because Stash kills stopped tasks without a signal), `ignored.json` (sets of ids; a group is dropped if it lies completely inside one) |
| `stash_api.py` | GraphQL client, `iter_image_hashes`, `generate_phashes` |
| `ui/image-duplicates.js` | page, group cards, compare overlay (keys ← → K X Esc), one-by-one mode (`#review`, state in `R`), auto-select rules, `T(en, de)` language like the importer, nav entry via `MainNavBar.MenuItems` |

### Group keys and selection

- A group key is its sorted image ids joined by commas. After any action the group is marked done, even if images were left unticked. Deleted ids are also removed from every other group.
- The UI never ticks zip images automatically (Stash can't delete their files).
- Auto-keep (`autoSelect`): `RULES` give each image a score (higher = keep). The order is the first rule, the second stage ("then, if equal"), then the fixed fallbacks resolution, size and oldest. `quality` ("least loss") = full-resolution tier (within 2 % of the group's most pixels), then format rank (lossless 2, lossy 1, GIF 0), then bits per pixel. Both rules are kept in localStorage (`idc-keepRule`, `idc-keepRule2`).
- The info text under a picture opens `/images/<id>` in a new tab (`window.open`), so the selections on the page are kept.

### One-by-one mode

- `S.review` is on while the address has `#review`. Then `render()` draws only `renderReview()`. The browser's back button ends the mode (`onPopState`).
- `R.queue` holds the next groups. Every decision takes its group off the server's list, so `fillQueue` always reads from page 1 and leaves out what is in `R.handled`.
- A decision goes to `R.pending` with all its arguments and is sent after `UNDO_MS`. `R.chain` sends one call at a time, because each one rewrites `results.json`. If a call fails, the group comes back **behind** the one on the screen.
- `render()` does nothing while a finger is down or a card flies away (`R.drag`, `R.flying`) and is made up for afterwards.
- `R.imgs` keeps the `<img>` elements over renders, so switching doesn't flicker. The pictures of the next group are loaded early.
- Groups with less than two images left (deleted outside the plugin) are dismissed when they are loaded (`fetchGroups`).

### Debugging

- Stash log prefix `[Plugin / Image Duplicate Checker]`: loaded image counts, timings and every merge/delete.
- Data folder `<config>/plugin_data/image-duplicate-checker/`. Deleting `results.json` resets the page, and deleting `ignored.json` forgets the "not duplicates" decisions.
- Grouping without Stash: `python tests/test_image_duplicates.py` (`DUP_BENCH_N=240000` for a benchmark).

## 4. Stack Hub (`stack-hub`)

Read-only status page `/stack-hub` for the services around Stash. Stdlib only.

| File | Content |
|---|---|
| `main.py` | modes `status`, `setup`, `setup_save` (raw interface, one process per call) |
| `sources.py` | one reader per service, all at the same time, 6 s timeout; `problems()` builds the list at the top. Redirects are not followed, so a key never reaches another host |
| `access.py` | addresses and keys in `plugin_data/stack-hub/access.json` (mode 600, file lock, atomic write). The browser only learns which values are set. A new address drops the stored key |
| `host/collector.py`, `host/install.sh` | root systemd timer (15 min) that writes `host.json`: SMART, containers, backup age, failed units, restart needed, optional ntfy push |
| `ui/stack-hub.js` | page, setup, `Tools` menu (`MainNavBar.MenuItems`) |

- **A wrong qBittorrent password is tried only once** (`rejected` flag): qBittorrent bans an address after 5 failed logins, and the page polls every 20 s.
- **Tools menu:** the links stay in the DOM and are hidden with `:has(> a[href=…])`, so other plugins need no change. The choice is the plugin setting `toolLinks`. `configurePlugin` replaces the whole map, so read it first.
- **The collector is copied to `/usr/local/lib/stack-hub`** (root-owned): Stash's user can write to the plugin folder, and must not decide what runs as root. The result is written with the rights of the folder's owner. After an update of the collector, run `install.sh` again.
- **Tests:** `tests/test_stack_hub.py` with the fake services in `tests/fake_stack.py`.

## 5. Stash AI, local fork (`stashai-local`)

- `stashai-local.js` is the compiled plugin from stashapp/CommunityScripts (AGPL-3.0). Only two places differ, both marked "Changed from the original": the server address (`http://<host of the page>:7860`) and `gradioCall`. To take over a new upstream version, apply these two changes again.
- `server/server.py`: `POST /tags` and `/markers`, one inference at a time (lock), batches of 8, answers readable only for pages of the same host (`Origin` check). The model comes from a pinned revision with a hash check in the `Dockerfile` and is never committed (no licence stated).
- Tests: `tests/test_stashai_server.py` (fake model).

## 6. Tag Review (`tag-review`)

**What it does:** suggests tags and performers for every picture and scene, learns from the answers, optional descriptions. On top of that: an inbox for new imports, naming unknown people, scene markers, galleries from loose pictures, a check of old tags, a map of the library, answering by swiping, and funscripts for chosen scenes. User docs: [plugins/tag-review/README.md](../plugins/tag-review/README.md). The heavy part is an own service, because it keeps scores for the whole library in memory (a plugin process per call could not).

```
browser (route /tag-review) ──POST /api/<name>──► service :9996 (aiohttp, systemd) ──GraphQL──► Stash
                                                   ├─ worker process: SigLIP 2, JoyTag, faces (processor or Vulkan card)
                                                   └─ llama-server on 127.0.0.1:9995 (only while descriptions are written: by a scan, or for the page and 3 minutes after)
```

| File (`service/tagreview/`) | Role |
|---|---|
| `server.py` | HTTP. Every request needs a valid Stash login (`session` cookie or `ApiKey`, asked at Stash and cached for 60 s). Pages of other hosts are refused (`Origin`), and so are public addresses while Stash has no login. Ends itself when the plugin version on disk changes |
| `service.py` | sync with Stash (by `updated_at`), `decide()` = the only place that writes tags and names, undo, learning loop, search, details |
| `brain.py` | everything in memory: fingerprints (memmap), scores per tag (`uint16`, 60000 = 100 %), filters, orders, stacks. Hundreds of tags are scored in one pass over the fingerprints (`_plan`, `_logits`, `_score`) |
| `learn.py` | per tag: a Bayesian logistic regression on top of the first guess, strength chosen by cross-validation over folders, softened by its own uncertainty, then calibration; `quality()` = the margin on the page |
| `recipes.py` | what a tag looks for (JoyTag labels, a sentence, NudeNet classes), and `why_never()`: tags that are not suggested. The word lists are data and are shown under Rules: `WORDS` can be switched off word by word (setting `words_off`) and extended (`words_own`), and single tags can be allowed (`allowed`, tag ids). `FIXED` (minors, youth; also checked in aliases and sentences) is shown but cannot be changed. `Brain.judge()` decides again after every rename, `Brain.set_rules()` after every change of the words |
| `people.py` | faces: reference = profile picture and confirmed faces; candidates; groups of unknown faces. Compares again only what changed, `people.npz` keeps the result for the next start |
| `scan.py` | amount, order, time window, "nobody is viewing", crash recovery, resume. Engines: `LookEngine` (worker) and `TextEngine` (descriptions) |
| `worker.py` | child process. JSON lines in, `<II` lengths + JSON + float16 arrays out. Checks at the start that the card gives the same results as the processor |
| `describe.py` | prompt with JoyTag's sure labels and the ticked tags as notes, starts and stops llama-server. Page and scan share one process. `present()` removes sentences about what is *not* there ("No nudity is present"): the model writes them however it is asked, and they would spoil the search |
| `filters.py` | Stash's saved filters: turns the form in which the pages save them into what the server wants, asks Stash for the ids, keeps them as masks over the rows |
| `stats.py` | all numbers of the Statistics tab in one pass, kept for a minute |
| `store.py` | SQLite (`answers`, `not_all`, `actions` for undo, `faces`, `descs`, `closeups` …), `feats.py`: `prints.f16`, 1536 half floats per picture or frame |
| `made.py` | creates markers, galleries, performers and their pictures, and takes them away again |
| `near.py` | which items look alike: one short fingerprint per item (192 numbers), neighbour search, `Work` = a long calculation with progress |

Since 0.3 every tab has a module of its own. `POST /api/inbox.page` calls `do_page()` in `inbox.py`; `server.MODULES` lists the modules that can be reached like this. All of them take `filter: [keys]` for "Only what matches".

| Tab | Service | Page (`ui/`) |
|---|---|---|
| Inbox | `inbox.py` | `inbox.js` |
| Swipe | `swipe.py` | `swipe.js` |
| People | `persons.py` (on top of `people.py`) | `people.js` |
| Markers | `markers.py` | `markers.js`, `player.js` (video player with a lane per tag) |
| Galleries | `galleries.py`, `grouping.py` (what is one set?) | `galleries.js` |
| Check | `check.py` | `check.js` |
| Map | `atlas.py`, `layout.py` (from fingerprints to places) | `map.js` |
| Statistics | `stats.py` | `stats.js` |
| Funscripts | `funscript.py`, `funworker.py`, `goblin/`, `../../task.py` | `funscripts.js` |
| all others | `service.py`, `brain.py` | `tag-review.js` |

Stash sends all page files as one script, in the order of the yml. Each part adds a function to `window.TagReviewParts`. `tag-review.js` comes last, calls it with its helpers (`kit`) and gets back `{page, load, hide, key, …}`.

### Rules that must stay

- **Only `decide()`, `undo()` and `details()` write to Stash**, all on a click. A scan never does. The only other thing that leaves the service is a finished [funscript](#funscripts).
- **An action records only what it changed itself** (Stash is asked before every save), so undo never removes an older tag.
- **What is created is created by `decide(make=…)`**, together with the tags and names of the same click, and is noted piece by piece. Undo takes away exactly that. A marker that was moved, a gallery that got more pictures or a performer that is used elsewhere by now stays.
- **Undo asks first when the last step was not made in this browser tab.** Otherwise the key U on a freshly opened page silently takes back something from yesterday.
- **A sync never overwrites a fresher save.** While Stash is being asked, somebody may save something. `Service.wrote` remembers when each item was written, and an answer of Stash that was asked for before that is ignored.
- **One change per item** (`stash.change()`): tags and names of a picture go to Stash together, because plugins with an `Image.Update.Post` hook start a program per change (0.1 s and more each).
- **Long saves are jobs** (`start_job()`): "accept the rest", big undos and all descriptions run in parts in the background, `state.job` tells the page how far they are. Every part is complete in itself, so stopping or a crash leaves nothing half done.
- **In single mode only listed tags count as "no".** With hundreds of tags switched on nobody checks them all.
- **A save is all or nothing.** What `decide()` is about to write is noted first (`half` in table `meta`). If Stash fails in the middle or the power goes out, the part that arrived is taken back, at the latest at the next sync.
- **A description is part of its save.** `decide(texts=…)` sends it in the same change as the tags, and one `undo()` takes back all of it. The page says which text it has seen (`was`); if Stash holds another one by now, the tags are saved and the text is not. Undo leaves a text alone that somebody has changed since then.
- **What a filter matches is asked once** and stays until the user asks again (`Filters.sets`). Otherwise a picture would drop out of "without tags" after its first tag, before the second one was checked. A scan asks again at the start of each phase. A filter that was deleted in Stash is an error, never "everything".
- **"Not ticked" with several tags goes to `not_all`**, never to `answers`. Other suggestions of a picture are never confirmed on the way. "Accept the rest" (`src='rest'`) never trains.
- **Items with a "leave out" tag** get no fingerprint, face or description, and performers on them are `private`: no reference, never a candidate. This also holds for items that had been scanned before they got the tag. New lists go through `Persons.visible()`. A map tile is kept under the items it shows, so a tile with a picture that has become private is never used again.
- **Genders** (`people.GENDERS`, settings `mute` and `hide`): `mute` = never asked about, `hide` = pictures not shown. Every list of performers goes through `People.asks()`, faces of muted ones are dropped in `People.faces()`. Their references stay, otherwise their faces would turn up as unknown people. `Service.shown()` is the mask of what may be shown; `Server.only()` adds it to the chosen filters and `Persons.visible()` uses it as well. The scanner does not use it.
- **Pictures that the service makes itself** (video frames, map tiles) are refused while Beta Safe's cookie is set, because they would bypass its censoring. The page then shows dots instead.
- **Faces beside names** (`mug()` in `tag-review.js`) come from `Persons.looks()`: the profile picture and the place of the face in it (`perfs.ref_box`, noted by the scanner together with the reference), otherwise a good scanned face. The page cuts it out itself, so the pictures come from Stash and Beta Safe can censor them. `ref_box` is NULL after the update from 0.4; only a scan fills these in (`missing_references(True)`), so that new profile pictures do not wait behind them.
- **JoyTag is split** (`models.split_joytag`): the scan stores its last layer (768 numbers), the 5,813 labels are one matrix product away. A new tag needs no new scan.

### Honest percentages

People answer the surest pictures first, so the answers are nearly all "yes", and a plain model becomes sure of everything. Three things in `learn.py` prevent that; each one has a test that fails without it (`test_margin_is_honest`):

- `soften()`: the logit is divided by its own uncertainty (MacKay's formula). `variance()` gets that from the 8 directions that explain most of the answers, so it costs 8 more multiplications per item.
- `quality()`: where answers are missing, the prediction counts like 4 answers, and this part of the error **adds up** over the 5 % steps instead of averaging out.
- `worth()`: ten answers from one folder count less than ten from ten folders.

Checked with 130 simulated tags on real fingerprints: the margin promises 90 %. Before, the truth was inside it in 42 to 79 % of the cases, now in 82 to 98 % (91 % on average, depending on what was answered and which range is shown).

### Saved filters

`convert()` mirrors the criterion classes of Stash's page (`ui/v2.5/src/models/list-filter/criteria`). It reads the type of every condition by introspection, so conditions of a newer Stash work as long as their type is known. It was compared with Stash 0.32.0 itself: 55 very different filters of all kinds of pages were opened in a browser, and the request of Stash's page and the pictures it showed were compared with ours.

Filters for performers, galleries, studios, tags, groups and markers are asked in two steps: first the performers, then the pictures that have them. Stash could do it in one (`performers_filter`), but 0.32 then finds nothing with some conditions, for example a birth year.

### Statistics

- "Right" is `quality()`, the same number as in Batch. "Finds yours" looks only at tags somebody had set without seeing the AI's opinion (`has` without an answer), and at faces that do not serve as references themselves.
- "Before" and "now" compare the same answers: judged by the first guess (`alone`), and by models that had not seen the answer in question (`seen`, from the cross-validation).
- Speed is the time between two saves in Batch, breaks of more than 3 minutes left out.
- The three chart colors (tags, performers, descriptions) were checked for color blindness and contrast on the card's background. Every chart has a table view, and every mark a tooltip that also opens with the keyboard.

### New imports and close looks

`scan.hurry()` puts items in front of everything else: new imports (`rush`), scenes that somebody opens in the Markers tab (`close`), and performers whose picture in Stash is new (`refs`). A running or paused scan takes them first. Without a scan they get a short run of their own (`_errand()`). After a close look the models stay loaded for 2 minutes, because the next one usually follows. While a run is being put away, `hurry()` cannot start another one, so every run checks at its very end whether something came in (`_again()`).

- The sync runs every minute while somebody uses Stash, otherwise every 10 minutes. Then new items are scanned at once, at most 3,000 per sync.
- New is what was created in Stash after `settings.inbox_from`. The very first start of the service sets it to "now", and "Empty the inbox" moves it forward. As long as it is not set, nothing is new.
- A close look takes a frame every 2 seconds, at most 240 per scene. That is 0.1 to 0.7 MB, and the last 400 scenes are kept. With a graphics card from 2015, 240 frames of a 36-minute scene take just under a minute. The next scene in the queue is looked at in advance.

### Map

`layout.py` needs only numpy: t-SNE with stronger attraction (Böhm, Berens, Kobak 2022), where the repulsion goes through a density grid and FFT (Linderman et al. 2019). Then every item gets a cell of its own (`cells()`), so nothing overlaps and a tile of 8 × 8 pictures can be made ahead.

- 260,000 items take about 2 minutes and 600 MB, also on a four-core processor from 2014: 12 s for the neighbours, 107 s for the places, 6 s for the cells. It runs in an executor of its own, `long()`.
- With real galleries, 78 % of the ten nearest cells are from the same gallery.
- Only SigLIP's half of the fingerprint is used. Of the ten most similar pictures, 79 % are from the same gallery. JoyTag's half finds 46 %, both together 72 to 77 %.
- New items get a place next to the most similar one, up to 15 % of the map. After that the page offers a new map.
- The page gets the places once (`atlas.map`, 4 bytes per item) and then one byte per item for the color or the filter (`atlas.paint`). The whole map is one canvas: dots from afar, tiles from 28 pixels per cell on.
- "Arrange only these" makes a map of its own for a filter. The last four are kept.

### Galleries from loose pictures

By looks alone a set cannot be found in a large library: among 200,000 others some always look as similar as the next picture of the same shoot. What was taken together was mostly saved together, though. So `grouping.py` compares every picture with its 40 neighbours in the folder, by number and by name, and two groups only become one if they are alike on average and don't show two different faces.

Measured with 5,194 pictures of 304 real galleries, lined up as if they were in one folder: 96 % of the proposed sets are entirely from one gallery, and on average 88 % of a gallery are in one set. In small libraries everything looks more alike. `lift()` measures that and raises the limits.

### The page

- **`hide()` is called on every redraw**, not only when the tab changes. Never stop a timer there that waits for news.
- **Room on the screen:** up to 576 px width, Stash moves its menu bar to the bottom. `place()` measures it and sets `--top` and `--bottom`. Everything that sticks to an edge uses these two.
- **Colors:** orange is what Stash has, blue what the AI thinks. This holds in every tab.
- **Swipes** are sent in the background. What has not been sent yet survives a reload (`localStorage`). Several swipes in a row are one step in the history.

### Color filter in Stash's own lists

```
ui/color-filter.js   section in the sidebar ──► Stash's filter: custom_fields [{field: "Color", modifier: INCLUDES, value: ["#d62828 ±40", "≥20%", "most first"]}]
                     window.fetch, only FindImages / FindImagesMetadata / FindScenes with that condition:
                        POST :9996/api/colors.find {kind, find, object, fresh} ──► {count, ids of this page}
                        then Stash's own query with image_ids / scene_ids instead of the filter, and the real count put in
service/colors.py    scan: thumbnail or sprite ──► histogram (one byte for each of 619 groups of similar colors) in colors.u8, state in table colors
```

- **Why custom_fields:** Stash's page keeps such a condition in the address, the labels and saved filters without knowing what it means. One entry with several colors = one of them, several entries = all of them.
- **Stash takes an empty `image_ids` for "everything".** No match is therefore answered by the wrapper itself. If the service does not answer, the list shows the error, never a wrong result.
- **Order:** `Stash.ordered()` gets all ids that match the other conditions, in Stash's order, and `Colors.orders` keeps them for 15 minutes. After a change on the page (`fresh: 1`) the lists that may have changed are asked again, after deleting something (`2`) all of them. If an id no longer exists, Stash refuses the whole page, and the wrapper asks once more with `fresh: 2`.
- **Colors** are compared in OKLab, with the saturation relative to the brightness and compressed, so that red in the shade is still red and skin is not. `space()` and `reach()` exist in Python and in JS (for the bright part of the wheel): change both. Another way to count needs a new `VERSION`, then everything is looked at again.
- **The scan** has two processes (nice 19) that exist only while there is something to do. An item is looked at again when its path, size or length changes. Scenes without a sprite (cover only) and broken pictures are tried again once a day.
- A range from 0 to 100 % deviation was chosen with 1,500 pictures of a real library: at 40 % red matches 1.4 %, blue 0.7 %; a wider range would soon match nearly everything.

### Funscripts

```
funscript.py   queue (table funscripts), night hours, filter ──► one process per scene: funworker.py
                 copy    30 fps, 480 to 576 lines (VR: a flat 16:9 picture out of one eye)                 ffmpeg
                 cuts    TransNetV2                                                                        processor
                 scout   samples of the whole video: which part of the picture for which part of the video  card
                 read    V-JEPA 2.1 ViT-B: 36,864 bytes for every frame. 112.5 passes per minute of video  card, nearly all of the time
                 write   GoblinScript's small models, then its rules turn their curves into strokes         processor
               ──► runPluginOperation ──► task.py inside Stash ──► <video>.funscript ──► metadataScan + heatmap
```

- **Models and rules are GoblinScript's** (pack `v0.5.1`, MIT). `goblin/` is a port of the parts that are needed, everything else (window sizes, crops, brightness, copy) follows the original because the models were trained and measured that way. Do not "improve" single steps.
- **The encoder is converted once** (`goblin/model.py`): the original file has a packed attention, a 3D convolution and 16-bit floats, which older cards cannot run over Vulkan. The same weights are written down with three inputs for the attention, a 2D convolution and 32-bit floats. Compared with the original on the processor: correlation 0.99998, 6 % of the output bytes differ, by one step. A pass takes at most 2.3 GB of the card's memory (measured with lavapipe).
- **The card is checked for this model of its own**, every time it is loaded: a test picture has to give the same as on the processor (`SAME = 0.9999`; the processor's answer is kept in `check.npy`). There is no fallback to the processor: a pass would take over a minute there.
- **Everything finished is kept** in `/var/lib/tag-review/funscripts/<scene>/` (list at the top of `funworker.py`), so the worker can be ended at any moment. Four stops at different places gave the same strokes as one run without. When it is done only `tracks.npz` and `script.json` stay, a few MB per hour of video.
- **Who gets the card:** in its hours `Funscripts.wants` is true and a scan pauses (`wait = "funscript"`). Whoever needs the card for a moment (new imports, a close look, a description) calls `room()`, the worker ends after its current pass, and goes on when all guests have left.
- **Whose fault is it?** A broken video fails, the next one follows. Trouble with the card, with Stash or a missing `ffmpeg` keeps the scene in the queue and is tried again later. Three crashes in a row without progress count as the video's fault.
- **`task.py` writes the file**, because the service may write into its own folder only and Stash can write to the videos. It gets the scene's number, never a path. Our scripts carry a checksum of their strokes, so an edited one counts as somebody else's and is never touched.
- **A request must not have a field called `filter`** unless it means "only what matches": `Server.only()` reads it for every module. The filters for the nights are therefore called `fill`.
- Stash's pages: "Create funscripts…" is a portal into the menu of the scene list, the tab on the scene's page comes from `patch.before` on `ScenePage.Tabs` and `ScenePage.TabContent`.
- Tests: `tests/test_funscript.py`. The strokes are compared with those of the original Python code (`funscript_style.json`), the queue runs with a stand-in for the worker (`fake_funworker.py`). `TAG_REVIEW_FUNSCRIPT_DEVICE=cpu` lets the real worker run without a card.

### Speed: nobody waits

Measured with 260,000 items and 250,000 faces: a page takes 10 to 40 ms, also while the AI is learning. The statistics take 0.3 s for 120 tags, a filter 2 ms once Stash has answered (Stash itself: 1.7 s for 177,000 ids). That only works because of three rules:

- **Four executors** in `service.py`: `fast()` for pages, `slow()` for learning and scan results (one thread), `write()` for decisions (one thread), `long()` for the map and the sets (one thread). Never send a decision through `slow()`, it would wait until the learning is done.
- **Calculate outside the lock**, take it only to swap in the result. A loop that takes the lock again and again starves the pages just as badly (measured: 24 s).
- **Lock order: `store` before `brain` or `people`**, never the other way round, or two threads block each other for good.

### Scan and crashes

If the worker dies, everything that was in work is tried again one by one. An item that kills it twice alone is marked as failed. Four deaths without a success in between mean that the card is to blame: the processor goes on. Ten mean that nothing works: the scan ends with a message, and no file is blamed.

### Debugging

- `journalctl -u tag-review -f`; `curl -H "ApiKey: …" localhost:9996/api/state`.
- Data in `/var/lib/tag-review`. Deleting `prints.f16` and `tag-review.db` starts from zero (the answers are gone too).
- `TAG_REVIEW_BIND=127.0.0.1 TAG_REVIEW_DATA=… sh service/run.sh` runs it without systemd.
- `TAG_REVIEW_LLAMA=…` points to another folder with a `llama-server`, for example one that always gives the same answer.
- Tests: `tests/test_tag_review.py` (rules, learning, names, login check, broken saves, undo, descriptions, saved filters, statistics, sync, scan, long saves, and every tab of 0.3, all with a simulated Stash and scanner; needs numpy, aiohttp, Pillow and onnxruntime, takes about 12 s).

## 7. Aspect Ratio Filter (`aspect-ratio-filter`)

**What it does:** a section "Aspect ratio" in the sidebar of Stash's Images and Scenes pages. One script and one stylesheet, no Python, no service, no data of its own. User docs: [plugins/aspect-ratio-filter/README.md](../plugins/aspect-ratio-filter/README.md).

```
section in the sidebar ──► Stash's filter: custom_fields [{field: "Aspect ratio", modifier: INCLUDES, value: ["16:9 ±3%"]}]
window.fetch, only FindImages / FindImagesMetadata / FindScenes with that condition:
   1. other conditions or a search text?  Stash's own query for their ids, sorted by id, 5,000 per page, 3 at a time   (listed)
   2. mutation querySQL: count and sums; the ids of this page, in Stash's order                                        (list, order, ruleSql)
   3. Stash's own query with image_ids / scene_ids instead of the filter, and the real count put in
```

- **The idea is that of the color filter** (section 6), with two differences: the answer comes from Stash's database instead of a service, and only one page is ever sorted. Asking Stash for all ids in the order of the path takes 34 s for 240,000 pictures, `querySQL` with `limit 40` takes 0.16 s.
- **How a choice is written:** `16:9 exact`, `16:9 ±3%`, `wider than 16:9`, `16:9 or wider` (and `narrower`), with ` ⇄` for both directions. One condition with several values = one of them, several conditions = all of them, `EXCLUDES` = none of them. `entry()` reads it, `text()` writes it. Saved filters contain these texts, so old forms must stay readable.
- **Only numbers from `name()` and names from fixed lists get into the SQL.** The filter comes from the address of the page, so somebody else may have written it.
- **`fits()` and `sqlFits()` are the same rule**, once for the numbers on the page and once for the list. Change both.
- **`order()` repeats the orders of Stash** (`pkg/sqlite/image.go`, `scene.go`). An order it does not know (new in Stash, or `perceptual_similarity`) still works, only slower: then Stash sorts the ids in step 1. After an update of Stash, run the test, it compares every order with Stash itself.
- **More than half of the library matches the other conditions:** then `listed()` asks for `NOT` of them, which is the shorter list. That is only right if both counts add up to the total. With empty fields they don't (no rating is neither above nor below 3 stars), and then the long list is used.
- **`listen()` runs twice**, when the script is loaded and when the page is drawn for the first time. The last one that takes over `window.fetch` is asked first, and that has to be this plugin: the color filter would hand our condition to its service. If a color is chosen, its service also decides the order ("most first").
- **Other requests of the sidebar** ("performers with such pictures") get the filter without our condition (`clean`), otherwise Stash would find nobody.
- **One change at a time** (`send`): see "Two filter changes at once" in the lessons learned.
- **Tests:** `tests/test_aspect_ratio_filter.py` with a real Stash and a browser: rules against a second calculation, all orders against Stash, other conditions, and the page itself.

---

## 8. Stroker (`stroker`)

**What it does:** drives an OSSM (official firmware, streaming mode over Bluetooth) and an OSR2+ (TCode v0.3 over USB, Bluetooth or Wi-Fi) straight from the browser. No service. User docs: [plugins/stroker/README.md](../plugins/stroker/README.md).

```
video clock (player) ─┐                                   ┌─► devices.js: OSSM   one command per stroke   "stream:<place>:<ms>"
script / beat / own ──┴─► engine.js, every 8 ms ─ plan() ─┤
strokes (motion.js)       limits(), aim()                 └─► devices.js: TCode  60 small steps a second  "L0…I24 R1…I24"
buttons, keys, phone ──► E.do(name, value)      E.state() ──► stroker.js (panel, page, tab, player button), remote.js (phone)
```

### Files

| File | |
|---|---|
| `ui/motion.js` | only arithmetic, no browser: reading scripts, limits, shorter or fewer strokes, patterns, finding the beat. Positions 0 = in … 1 = out, speeds in travels per second |
| `ui/devices.js` | the connections and the two languages. A driver has the same few functions for every machine, see its first lines |
| `ui/engine.js` | settings, video clock, scripts, planning, stop. It lives as long as the page, also when one goes from scene to scene |
| `ui/remote.js` | phone as remote control |
| `ui/stroker.js`, `ui/stroker.css` | everything visible. It only shows `E.state()` and calls `E.do()`, and with a remote connection the state and commands of the other browser |
| `main.py` | what a browser cannot do: list and read the scripts next to a video, save one, read the loudness of the sound with ffmpeg, write one line into the log |

### Rules that must stay

- **Nothing moves before Start, and nothing starts again by itself** after a stop, a lost connection or a finished program.
- **A stop goes past everything.** `driver.stop()` throws away what is still waiting. The OSSM gets speed 0, a TCode machine `DSTOP`.
- **Limits apply twice:** in `limits()` for the plan, and for the OSSM in the machine itself (depth, stroke, speed, sensation).
- **A TCode machine does not say where it is.** After connecting and after a stop, the first movement is one slow command (`meet`).
- **After a start or a jump** (`d.sync` is false), `aim()` looks for the first point of the script that can be reached slowly.
- **The video's clock is not believed blindly** (`look`). Firefox refreshes it only every 33 to 40 ms, and after a busy moment it is old for a while. Only new values correct our own clock, by 6 % each, and it is a jump only if they stay away for 150 ms.

### What the OSSM firmware needs (researchanddesire/OSSM, `streaming.cpp`)

- It pops the next command when the last stroke is over (or at once if the direction stays the same). A command that comes early therefore starts early, and the machine runs further ahead of the script with every stroke. So a stroke is sent only `latency + 10 ms` before the last one ends. It is also a little quicker than planned (3 %, at most 20 ms). The machine then waits a moment at the turning point, and a command that came late is made up for within a few strokes.
- It plans a triangle per stroke: speeding up in the first half, slowing down in the second. The top speed is up to twice the average, and only `set:speed` limits it. That is why the slow start also lowers `set:speed` (`pace`).
- At speed 0 it throws commands away, and a new speed counts only after the next round of its display loop. After a stop, the driver waits for the report "speed 0" before it sends a new speed, and for that speed before it sends a movement (`low`, `can`). Without this, the first command got lost and the page had a wrong position.
- `go:streaming` works only from `menu.idle`. On the way there can be homing or `streaming.preflight` (knob to zero).
- Web Bluetooth allows one request at a time, so everything goes through one queue (`pump`).

### Remote control

Both browsers only know Stash. `loggingSubscribe` sends every log line of Stash to a page at once, also trace lines that are in no log file. The query `findSceneByHash(input: {checksum: "stk1:<word>:<message>"})` changes nothing, but its text appears in such a line. With that, the two browsers agree on a WebRTC data channel (no STUN server, only the local network). Where that fails, the commands go through the log, which Stash sends at most once a second when it is busy. Start, stop, pause and "I'm close" also become the name of a plugin task, because Stash announces new tasks at once (50 ms). Every message has an id and counts only once, however it arrives.

`<word>` is a random word in the plugin's settings. It makes sure that a log line with text from a stranger is never a command.

### Settings

In Stash's plugin configuration as JSON texts: `profiles`, `options`, `programs`, and `word`. `merged()` writes only what this page has changed, because the OSSM can be in one browser and the OSR2+ in another. Settings of one scene are in its custom field `stroker`, for example `offset=-120 range=10-90 speed=80 source=beat`.

### Tests

- `node tests/test_stroker_motion.js`: the arithmetic.
- `python tests/test_stroker.py URL [part …]`: a real Stash, real browsers and simulated machines (`tests/stroker_fakes.js`). The simulated OSSM is a port of the firmware's states, queue and planning. The test measures where the machines were at every moment and compares that with the script, the beat and the limits.
- The part `ports` uses the browsers' real Web Bluetooth and Web Serial with an emulated device below them.
- Not covered: real machines. Real fullscreen and the browsers' own questions were checked by hand in Opera, Edge and Firefox (see "Real windows" in the lessons learned), because browsers without a window refuse them.

---

## 9. Remote Control (`remote`)

**What it does:** the phone controls Stash in the browser of the TV or computer. No service and no connection of its own, everything goes through Stash. User docs: [plugins/remote/README.md](../plugins/remote/README.md).

```
phone: index.html ── phone.js ── link.js ─┐                       ┌─ link.js ── screen.js ── parts.js ──► page in the frame
         data.js (search, suggestions)    └─ name of a task ─► Stash ─► jobsSubscribe ─┘   (tv.html: the frame holds Stash or Stash TV)
            └──────────── GraphQL ──────────────► Stash                     state of the page, when it changes ──► back the same way
```

### Files

| File | |
|---|---|
| `relay.js` | the task that carries a message. It runs inside Stash (`interface: js`) and does nothing |
| `ui/base.js` | shared by all three places: texts in two languages, drawing (`h`, `paint`), icons, GraphQL, the secret word, new files after an update |
| `ui/link.js` | sends and receives messages |
| `ui/screen.js` | the side of the TV: what is on (`S.state()`), commands (`S.do(name, value)`), sleep timer, black screen |
| `ui/parts.js` | what can be on and how it is operated, one part each: dialogs, pages that describe themselves, image viewer, scene with its queue, Stash TV, any other video, any other page. The first part that knows a command does it |
| `ui/overlay.js`, `ui/agent.css` | what the phone makes visible on the TV: short texts, pointer, frame, black |
| `ui/agent.js` | inside of Stash: opens pages without a reload, knows the queue, opens the image viewer, menu entry, "Play on the TV", the quiet page `/remote` |
| `ui/tv.html`, `tv.js`, `tv.css`, `qr.js` | the page for the TV: a frame that fills it, the start with the QR code |
| `ui/index.html`, `phone.js`, `phone.css`, `data.js`, `app.json` | the page for the phone. `view()` builds the whole page from the state, `R.paint()` changes only what differs |

Stash loads the files of the yml (`base` to `agent`). The two pages of their own load what they need from `/plugin/remote/assets/`.

### Messages

- A message is the name of a task: `rmt1:<word>:{"i": id, "f": from, "m": [{"k": kind, "d": data, "t": to}]}`. `<word>` is a random word in the plugin's settings, which only somebody who is logged in can read. Every message has an id and counts once.
- They leave over the WebSocket on which the page also listens. If no answer comes within 250 ms, or the phone was just asleep, the same message goes as a normal request as well. A browser sometimes holds normal requests back, for example while it loads pictures (it has only six connections to a server). In a test under load, one of them left 0.8 s late.
- One message at a time, so they arrive in order. What comes up meanwhile goes along with the next one. Of a slider only the newest value counts (`one`).
- **A stop of a machine does not wait** (`L.now`): it leaves at once, and once more in its turn, so that it is also the last word. Without a network it is tried for 30 seconds.
- Kinds: `hi` / `tv` (who is there), `on` / `off` (a phone is there, every 8 s), `st` (what is on), `stk` (the state of Stroker), `do` (a command), `gone`.
- The TV sends its state when something other than the time changes, or the time is not where it should be, and every 9 s. The phone counts the seconds by itself.
- A task that has to wait behind a long one is taken out of the queue after 300 ms, because its name has already done the work. Before that, the page asks whether it really waits behind somebody else's task.

### Rules that must stay

- **Never `confirm()` or `alert()` on the TV.** Nobody could close it from the phone. Put the question into the button (`sure`), then the phone asks it.
- **One real click on the page for the TV is all a browser gets.** That is why Stash runs in a frame: the page with the click stays, so sound and full screen stay as well. Browsers see clicks from the phone as made by a script.
- **The video must not notice anything** of a change in the queue, of a search or of a rating. The queue stands in the address, and `history.replace` changes it while the video plays on.
- **A plain page of Stash becomes a TV only if somebody has switched that on** (`rmt-tabs` in this browser), and only the tab that is visible or plays.
- **Passwords are never sent.** The phone asks for them to be typed at the TV.
- **Whatever covers the page must show on the phone and must close from there.** Stash shows its release notes over the page after every update. They have a single button and ignore Escape.
- **The phone's own lists ask Stash directly.** The TV has no part in them, so it can stay on its page.

### The page of another plugin on the phone

A plugin describes its page, and needs nothing else. It works in any order of loading, and does nothing if Remote Control is not installed:

```js
(window.StashRemoteParts = window.StashRemoteParts || []).push({
  see: function () { return description or null; },    // null: this page is not open. Asked several times a second, so only read, never load or measure
  do: function (name, value) { }                       // a button was pressed
});
```

| In the description | |
|---|---|
| `id` | changes with every new question, so the phone slides the old one away |
| `name`, `count` | the line at the top, left and right |
| `title`, `text`, `note` | large, small, in a box |
| `pic` or `pics: […]` | picture to swipe, or up to four next to each other. Each is an address or `{pic, or, label, tone}`. `or` is a second address, for the case that the first one does not load |
| `swipe: {right, left, up, down}` | each `{do, v, label}`. The arrows of the Pad do the same |
| `tap`, `main`, `back` | `{do, v}` for a tap on the picture, OK and Back on the Pad. With several pictures, `v` of a tap is the number of the picture, from 0 |
| `video: true` | play, time bar and volume of the video on the page |
| `tiles: [{do, v, pic, or, label, on, off, tone}]` | pictures to tap |
| `list: [{do, v, label, note, on}]` | things to tick. With `one: true` only one of them counts |
| `ask: {do, live, label, value, suggest, list, number, long}` | a text field. `live` gets every letter, `suggest: [{label, v}]` are suggestions below it, `list: [[value, text]]` makes it a choice |
| `rows: [[button]]`, `foot: [button]` | buttons, `foot` stays at the lower edge. A button is `{do, v, label, icon, tone, off, sure, small}`: `tone` is `main`, `good`, `bad` or `quiet`, `sure` a question to ask first, `small` shows only the icon |
| `{hint, icon, do, v, label}` | instead of all that: one line with a button, above whatever else is on |

Addresses of pictures may be relative (then they come from the phone's Stash) or absolute (the host name of the TV is replaced by the phone's). Icons: the names in `ICONS` in `base.js`.

Examples: `phoneCard` in `tag-review.js`, `body-quiz.js` and `image-duplicates.js`, `phone` in `swipe.js`, and the hint at the end of `beta-safe.js`.

### Stash TV

It runs unchanged. Its own events for gamepads (`stash-tv-gamepad-action`) do most things. `S.hook` listens to its requests to know what comes next. There is only "next" and "back", and Stash TV can lose one if several come at once, so a jump to a later video looks where it has come to rest and goes on from there. It has no queue that could be changed, so scenes put in between are kept in `S.later`, and at the end of the video Stash TV is opened again with them in front.

### Stroker

The phone shows Stroker's own remote page in a frame and gives it another way to the machine: `Stroker.remote.view` with `state`, `do` and `position`.

### Tests

`python tests/test_remote.py URL [part …]`: a real Stash, one browser as the TV and another one as the phone, in any combination of Firefox, Opera, Edge and Chrome. Its first lines explain what it needs. `tests/remote_fakes.js` answers for the services of Tag Review and Beta Safe. Checked by hand in real windows on an invisible desktop: full screen that stays while the pages change (Firefox), and the start without a click in kiosk mode (Firefox, Edge). Not covered: a real phone.

### Debugging

- `StashRemote.screen.state()` in the console of the page for the TV shows what the phone gets. `StashRemote.screen.do("next")` is the same as a press on the phone. `StashRemote.screen.debug = true` shows errors in the parts, which are otherwise silent.
- `StashRemote.link.trouble` says why there is no connection.
- Messages are visible in *Settings → Tasks* and in `{ jobQueue { description } }`, usually only for some milliseconds.
