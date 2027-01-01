# Image Duplicate Checker

Finds duplicate and near-duplicate **images** in [Stash](https://stashapp.cc/) by their perceptual hash (phash), the way Stash's own *Scene Duplicate Checker* does for scenes. For every group you pick the copy to keep. Its metadata gets merged in from the others, and the others are deleted.

Tested with Stash v0.32.0. Needs only Python 3 (standard library, no `pip install`). English, or German if Stash's interface language is German.

## Before the first search

Stash has to compute image phashes once:
*Settings → Tasks → Generate → "Image perceptual hashes"*.

On a large library this takes hours. Images that have no phash yet are skipped, and the result page offers a button to generate the missing ones.

## Use

1. Open **Image duplicates** in the top navigation (or go to `/image-duplicates`).
2. Choose the distance and click **Search duplicates**.

   | Distance | Finds |
   |---|---|
   | 0 | identical phash: the same picture as another file, resized or converted |
   | 4 | close (recommended): recompressed, slightly edited copies |
   | 8 and more | looser matches, more false matches (photo series, similar shots) |

   - *Only paths containing* limits the search to part of the library.
   - *Don't pair images of the same gallery* stops photo series from being matched with themselves.
3. The search runs as a Stash task, so you can leave the page. Each group shows every image with:
   - resolution, file size, format and path
   - galleries, tags, performers, rating and O-count
   - **Δ** = how many bits it differs from the kept image
4. Per group:
   - **Keep** (radio): the copy that stays. It is chosen automatically by two rules in the toolbar. *Keep automatically* comes first, and *then, if equal* decides ties, e.g. two copies with the same resolution:
     - highest resolution
     - **least loss**: full resolution first (a copy with more than 2 % fewer pixels has lost the most), then a lossless format (PNG, BMP, TIFF) over a lossy one (JPEG, WebP …; GIF last), then the least compressed file (most bits per pixel, shown when you hover over the file size)
     - largest file, most metadata, oldest or newest in Stash
   - Click the text under a picture (resolution, path, …) to open the image's Stash page in a new tab. Gallery names open the gallery.
   - **Remove** (checkbox): the copies to delete.
   - **Merge & remove**: copies the metadata of the removed images into the kept one, then deletes them.
   - **Remove only**: deletes without copying metadata.
   - **Not duplicates**: never shows exactly these images as a group again. If a new image joins them, the group comes back.
   - **Skip**: hides the group until the next search.
   - Click a picture to compare at full size, side by side with the kept one. Keys: `← →` browse, `K` keep this, `X` toggle remove, `Esc` close.
5. **Review one by one** (top right) shows a single group on the whole screen, see below.
6. **Merge all on this page** does *Merge & remove* for every group on the page with its current selection, after one confirmation.

### One by one (phone and PC)

**Review one by one** goes through the groups one at a time, on the full screen. It is made for swiping on the phone and has keys for the PC. The address `/image-duplicates#review` opens it directly.

| Swipe | Button | Key | |
|---|---|---|---|
| right | Merge | `M` | copies the metadata into the kept image, then deletes the copies marked REMOVE |
| left | Skip | `S` | hides the group until the next search |
| up | Not duplicates | `N` | never shows these images as a group again |
| | Remove only | `D` | deletes without copying metadata |
| | Undo | `U` | takes the last decision back |

- **There is no question before deleting, but an undo.** A decision is sent to Stash 6 seconds later. Until then nothing is changed or deleted, and *Undo* brings the group back. Going back to the list sends everything that still waits at once. If you close the browser tab before that, the waiting groups stay open.
- **Tap a picture** (`Space`) to see it alone, tap again to switch between the two copies. Pinch or use the mouse wheel to zoom. The zoom stays when you switch, so you compare the same spot.
- **Keep this** (`K`) keeps the other copy. Tap **REMOVE** (`X`) to leave a copy untouched.
- **Groups with more than two images** have a row of small pictures. Tap one to compare it with the kept image (`← →`). A swipe always decides the whole group.
- The gear has the sort order, the keep rules, *Delete files from disk* and *What to merge*. They are the same settings as in the list.
- **On the TV, with the phone in your hand:** the plugin [Remote Control](../remote) shows both pictures on the phone, with the same swipes, buttons and the undo.
- On phones the browser goes to full screen where it can (not on iPhones). The button at the top switches it off for good.

### What a merge copies (toolbar → *What to merge*)

| Option | Effect on the kept image |
|---|---|
| Tags, performers | union of all |
| Galleries | joins the **manual** galleries of the removed images. Folder- and zip-based galleries follow the files on disk, and Stash does not allow adding images to them |
| URLs | union |
| Highest rating | the highest rating of the group |
| Organized | set if any image was organized |
| Title, date, studio, details … | only filled in where the kept image has none |
| O-counts | the O-counts of the removed images are added |

### Deleting

- *Delete files from disk* (on by default) deletes the files like Stash's own delete dialog, including Stash's trash setting.
- Turned off, the images are only removed from Stash, and the next library scan adds them again.
- **Files inside zip archives are never deleted by Stash.** Such images carry a **ZIP** badge and are never ticked automatically. Removing one only takes it out of Stash.
- An image with several identical files (Stash merges byte-identical files into one image) loses all of its files when it is removed.

## Settings

| Setting | Default | |
|---|---|---|
| Default search distance | 4 | for the task on the Tasks page and as the preset on the page |
| Don't pair images of the same gallery | off | same |
| Data folder | `<stash config>/plugin_data/image-duplicate-checker` | search result, "not duplicates" list |

The task **Find duplicate images** on the Tasks page runs a search with these settings, so it can also be scheduled.

## Speed

Comparing every image with every other one is far too slow for big libraries: 240,000 images make about 29 billion pairs. The plugin uses *multi-index hashing* instead:
- The 64 hash bits are split into blocks.
- Only images that agree (almost) completely in one block are compared.
- Two images within the distance always share such a block, so nothing is missed.

Measured with 240,000 phashes on a desktop CPU:

| Distance | Comparing |
|---|---|
| 0 | ~1 s |
| 4 | ~9 s |
| 6–8 | ~1 min |
| 10 | ~5 min |

On top of that comes the time Stash needs to return all image hashes. The page shows both durations after a search.

## Files

```
main.py        entry point: modes scan (task), env, groups, merge, delete, ignore, dismiss, generate
grouping.py    phash grouping (multi-index hashing + union-find), no Stash needed
merge.py       metadata merge (merge_payload is a pure function) and delete
stash_api.py   GraphQL client
store.py       results.json, status.json, ignored.json in the data folder
ui/            image-duplicates.js, image-duplicates.css (route /image-duplicates)
```

Tests: `python tests/test_image_duplicates.py` from the repo root. They check the grouping against brute force for distances 0–16, plus the merge rules.
