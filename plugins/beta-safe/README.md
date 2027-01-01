# Beta Safe for Stash

Censors pictures in Stash with [NudeNet](https://github.com/notAI-tech/NudeNet). A small **shield icon** in the navbar toggles it (grey = off, pink = on, yellow = on, but the helper is missing). Originals are never modified.

Covered while Beta Safe is on:

| | |
|---|---|
| image thumbnails, full images, lightbox, wall view | censored by the active preset |
| scene covers | censored by the active preset |
| performer images, gallery covers, group covers (and the page backgrounds made from them) | censored (each can be switched off) |
| scene hover previews, scrubber sprites, marker previews | hidden / blurred (can be allowed) |
| scene videos | hidden behind a *Reveal video* button |

## How it works

```
Browser ──► Beta Safe helper (:9998) ──► Stash (:9999)
             │ Beta Safe ON + picture URL → censored copy (never the original)
             └ everything else            → passed through unchanged
```

The **helper** is a small Python service next to Stash (systemd, no Docker). It:
- runs NudeNet once per picture and stores the boxes,
- renders censored versions on demand (a few ms per thumbnail) and caches them,
- sits in front of Stash as a transparent proxy.

Because every picture URL goes through the helper, all of Stash's pages are covered without patching them one by one. If a picture has not been analysed yet, it is analysed on the spot. If that takes too long, a pixelated placeholder is shown instead. **The original is never sent while Beta Safe is on.**

## Installation

1. Install the plugin: Stash → *Settings → Plugins → Available Plugins* → source `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml` → **Beta Safe**.
2. Install the helper **once** on the Stash server:
   ```
   sudo bash ~/.stash/plugins/beta-safe/setup.sh
   ```
   `~/.stash` is Stash's default config folder (of the user Stash runs as). If yours is somewhere else, use `<your Stash config folder>/plugins/beta-safe/setup.sh`.
   The setup script does the following:
   - installs `python3-venv` if it is missing
   - creates `/var/lib/beta-safe`, which holds the venv, the model, the database and the cache
   - downloads the NudeNet 320n model (640m has to be copied by hand, see *Detection*)
   - installs `beta-safe.service`

   The service starts and stops together with `stash.service`. Options: `--port`, `--user`, `--stash-service`, `--stash-config` (see the head of `setup.sh`).
3. If Stash has a **login**, make sure an API key exists (*Settings → Security → API Key*). The helper reads it from `config.yml` by itself.
4. From now on, open Stash on **`http://<server>:9998`** and click the shield icon in the navbar. Status, presets and settings are under *Settings → Plugins → Beta Safe* (a right-click on the shield opens the same as a page, `/beta-safe`).

**Plugin updates** through the Stash plugin manager need no sudo. The helper notices the new version within about 20 s and restarts itself. Changed Python packages are installed automatically.

**Uninstall** the helper with `sudo bash ~/.stash/plugins/beta-safe/setup.sh --uninstall` (`--purge` also deletes `/var/lib/beta-safe`).

**Logs:** `journalctl -u beta-safe -f`

## Presets

Each preset sets, per NudeNet class (exposed or covered breast, genitalia, buttocks, anus, faces, feet, belly, armpits):
- the **effect**: blur, pixelate, bar, **zoom** (the area bulges out as if under a magnifying lens; strength = how much, give it 50 % padding or more), **sticker** (a sticker covers the area: upload your own PNGs under *Body Quiz → Stickers & effects → Censor stickers*, otherwise a pink heart; strength = blur under the transparent parts) or none
- the **strength**
- the **padding**, i.e. how much the box is enlarged
- the **minimum score**

A preset also has a **shape** (soft ellipse or rectangle) and a **"nothing detected"** fallback. The fallback can blur or hide the whole picture when NudeNet finds nothing, for when you would rather be safe.

One preset is **active**, and Beta Safe shows that one. Changing presets does not re-run NudeNet. Pictures are simply re-rendered on the next view, or all at once with *Pre-render active preset*.

The page has a **preview**: enter an image id and try the unsaved settings on it.

## Detection

- New and changed images, scenes, performers, galleries and groups are picked up automatically every 10 minutes and detected in the background. You can also start this manually: Tasks page → *Detect new media*. With *Automatically detect new and changed media* switched off, nothing runs in the background; queued items move to the backlog and only the batch tasks detect them. On a fresh install the whole library goes into the backlog, not into the background queue.
- Everything older sits in a **backlog**, which only the batch tasks work on, so you decide when and how much runs:

  | Task (Settings → Tasks → Plugin tasks) | What it does |
  |---|---|
  | Add all media to the backlog | lists everything in Stash; items without detections go into the backlog |
  | Detect next batch | detects the next *Batch size* backlog items, Body Quiz pictures first |
  | Detect game pictures only | the same, but only images with tagged performers |
  | Pre-render next batch | renders censored thumbnails for the active preset (optional) |
  | Stop detection / pre-render | stops running batches; their rest goes back into the backlog |
  | Re-detect everything | puts everything back into the backlog (after a model switch); old boxes stay in use until replaced |
  | Rebuild Body Quiz index | re-reads image sizes, performers and tags and recomputes the game candidates |

  *Batch size* is a plugin setting (0 = everything). **Stopping the task in Stash stops the batch**: the helper cancels a batch when its task hasn't checked in for 15 s. The status card on the Beta Safe page shows the backlog and the current rate (items per second).
- Detection runs with the lowest CPU priority on 2 worker processes (adjustable). A pause window (e.g. 18:00–23:00) keeps the background detection of new media quiet in the evening. Batches you start from the Tasks page run in the pause window too.
- **640m** is the default model. It is about 10× slower than 320n, roughly 0.3–0.5 s per picture and worker on an older 4-core desktop CPU, but finds small parts (feet, armpits) far more reliably, which Body Quiz needs. GitHub only serves it to logged-in users, so download `640m.onnx` from the [NudeNet releases](https://github.com/notAI-tech/NudeNet/releases) yourself and copy it to `/var/lib/beta-safe/models/`. Until it is there the helper falls back to **320n** (shown as a model warning on the status card). Measure first: *Detect next batch* with e.g. 500 and read the rate.
- 320n (fast) is still available on the Beta Safe page. Measured on an i5-8365U: 30 ms per picture and worker, plus 8 ms to render a censored thumbnail.

## Body Quiz

A game behind the **Game** tab in the navbar (route `/body-quiz`; laid out for wide screens, 16:9 and 21:9, and for phones): body parts cut out of your pictures by NudeNet's boxes, and you name the performer. It works whether Beta Safe is on or off, but needs Stash opened on port 9998 like the rest of the plugin.

- **Which pictures:** an image counts for a part only when it's clear whose part it is. Breasts, pussy, cock and male chest need exactly one tagged performer of that gender; feet, armpits, ass, anus and belly need exactly one tagged performer (or, as an option, one per gender). Pictures where NudeNet sees more faces than tagged performers are skipped. The *Play* page shows how many pictures and performers each preset can use.
- **Modes:** Who's this? (choices or typed name, with or without autocomplete), Match-up, Find theirs, Training (Leitner flashcards for weak spots), Zoom-out, Odd one out, Same or not?, and the Strip round. Time attack and Sudden death can wrap the quiz modes.
- **Presets** hold every setting: parts, filters (performers, tags, actors per picture, picture and part resolution, score, rating, no repeats), display (part only or the full picture in spotlight, nine cutout shapes, context, jitter), difficulty (choices, distractors, hints), timers, streak options (on fire, shields, survival ladder, lives, comeback bonus, milestones) and what happens when right or wrong (message, reveal, performer card, clip, sound, effects). *Practice* presets are not recorded.
- **Players:** local profiles without passwords. Per preset: personal bests and a leaderboard. Global: XP and level, achievements, per-performer mastery (bronze/silver/gold), accuracy per part and the most confused pairs.
- **On the TV, with the phone in your hand:** with the plugin [Remote Control](../remote), the phone shows the pictures and the answers of each question as buttons. On other pages it has the button that reveals a hidden video.
- **Answers are checked by the helper.** Picture URLs are one-time tokens, so the page never reveals who it is. ♥ on a picture adds the Stash tag `Quiz ♥`.
- **Effects and stickers:** confetti, spray, balloons, fireworks and more when right; rain, cracked glass, shake and more when wrong. Small transparent pictures uploaded on *Stickers & effects* (or dropped into `/var/lib/beta-safe/stickers/{right,wrong,both}/`) fly across the screen. The *Censor stickers* set (`stickers/censor/`) is for Beta Safe's *Sticker* effect.
- **Strip round:** a story of one performer moves up a ladder of pictures and clips with every right answer (more nude) and down with every wrong one (more clothed). Reaching the top or bottom ends the game, with an optional win/lose finale clip. Stories can be built three ways:
  - in the story editor: *Body Quiz → Strip stories → **+ New story***. Name it and pick the performer; their pictures and scenes appear in a list. Click a level (0 is the start, +1, +2 … more explicit, −1 … more clothed), then click pictures or scenes to add them (a scene as its preview, a part with start/end seconds, or a marker). *+ level up / + level down* adds levels, *win finale* and *lose finale* take the end clips. **Save**, then **▶ Play** in the list. For other rules (choices, timer, steps per answer) make a preset with mode *Strip round* on the *Presets* tab and pick the story there;
  - from folders: `…/stories/<story name>/<level>/` with levels `+1`, `+2`, …, `0`, `-1`, …, `win`, `lose`; scan them in Stash, then *Import folder stories*;
  - generated: *Generate* sorts a performer's pictures by how explicit NudeNet finds them.

## Notes and limits

- Performers, galleries and groups without a picture of their own show Stash's silhouette unchanged. A picture you add later is checked before it is shown.
- Opening Stash directly on port 9999 bypasses the helper. With Beta Safe on, the plugin then blurs all pictures with CSS as a safety net, and the switch offers to move you to port 9998. Beta Safe is a viewing mode, not access control.
- Video frames are not censored. Videos are only hidden until you reveal them.
- Animated or video "images" (GIF, WebM) are shown as their censored thumbnail.
- If Stash has no login, the helper refuses requests from public IP addresses, the same as Stash does.

## Development

```
plugins/beta-safe/
  beta-safe.yml          plugin manifest (UI + Tasks-page triggers)
  task.py                Stash task → helper job (stdlib only)
  setup.sh               one-time root setup (venv, model, systemd unit)
  ui/                    beta-safe.js / beta-safe.css (navbar icon, settings, video gate)
                         body-quiz.js / body-quiz.css (the game, story editor, effects)
  helper/run.sh          systemd entry: syncs requirements, starts the helper
  helper/beta_safe_helper/
    server.py            aiohttp proxy, media interception, REST API (/beta-safe-api/…)
    engine.py            detection queue, poller, render cache, batch jobs
    detector.py          NudeNet v3 on onnxruntime (numpy, no OpenCV)
    render.py            Pillow effects, game cutouts
    stash.py             Stash GraphQL / media / login check
    db.py                SQLite (media + detections, presets, settings, game tables)
    quiz_index.py        image/performer index and game candidates
    game.py              Body Quiz: presets, rounds, scoring, players, stats
    story.py             strip round stories
tests/test_body_quiz.py  (repo root) pytest for the game, no Stash needed
```

Run the helper by hand:

```
BETA_SAFE_DATA=/tmp/bs BETA_SAFE_STASH_CONFIG=~/.stash/config.yml sh helper/run.sh
```

The venv must already exist in `$BETA_SAFE_DATA/venv`.
