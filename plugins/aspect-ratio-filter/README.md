# Aspect Ratio Filter

Adds **Aspect ratio** to the filters on the left of Stash's *Images* and *Scenes* pages. No new page, no scan, no service, no setup: Stash already knows the width and height of every file.

Install it from the plugin source (*Settings → Plugins → Available Plugins*), reload the page, open *Images* or *Scenes* and unfold **Aspect ratio** in the sidebar. Tested with Stash v0.32.0. English, or German if Stash's language is German.

## What it can do

| | |
|---|---|
| **Presets** | 32:9, 21:9, 19.5:9 (phone screens), 2:1, 16:9, 16:10, 3:2, 4:3, 5:4, 1:1. For images also 3:1 (panorama) and 7:5 (prints, nearly A4), for scenes 2.39:1 and 1.85:1 (cinema). The small number is how many your whole library has with the current setting |
| **Landscape / Portrait / Both** | turns everything around: 16:9 becomes 9:16. *Both* finds the shape no matter which way it is turned |
| **The picture** | drag the corner to any shape, it snaps to the presets. The bars around it show which shapes your library has, blue is what matches. With the keyboard: ← → next preset, ↑ ↓ a little wider or narrower |
| **Other** | type any ratio: `2.35`, `2.35:1`, `16/9` or a size like `1920x804` |
| **Exact** | to the pixel. 1366×768 counts as 16:9, because it cannot be closer. 21:9 is only a name: the screens sold under it have 2560×1080 and 3440×1440, so these count as well |
| **± %** | with a deviation of 1 to 25 %. 3 % is a good start: it forgives a few cropped pixels, and still keeps 3:2 and 16:10 apart |
| **Wider / Narrower** | everything beyond a ratio, if you like with the ratio itself |
| **+ Ratio** | several at once: *One of them*, *All* (a range: wider than 4:3 **and** narrower than 16:9) or *None* (everything else) |

Click a chosen preset again to remove it. The filter works together with all others, with the search, every sort order, saved filters, the default filter and the address of the page (bookmarks, "back"). It also works together with the color filter of [Tag Review](../tag-review/README.md).

## How fast is it?

Measured with 240,000 images and 23,000 scenes on a laptop, one page of 40:

| | first time | next pages |
|---|---|---|
| any ratio, any order | 0.4 – 1.1 s | 0.3 – 0.5 s |
| together with a performer | 0.1 s | 0.1 s |
| together with a condition that 20,000 to 48,000 images match | 1 – 2 s | 0.1 – 0.3 s |
| together with a condition that most images match ("not organized") | 2.5 s | 0.5 s |

## Good to know

- **It never changes anything.** The choice is stored as a "custom field" condition with the name *Aspect ratio*, so the label above the list says "Aspect ratio (custom field) includes 16:9 ±3%". No picture gets such a field.
- A saved filter with an aspect ratio finds nothing where this plugin is missing: when it is switched off, in other apps, or in the lists of Tag Review.
- Rotated photos and videos count the way you see them. If an item has several files, the first one counts, like in the list. Files without a known size never match.
- While a ratio is chosen, the sections *Performers*, *Tags* and *Studios* offer all names that fit the other filters, also some without a picture of that ratio.
- Videos with non-square pixels (old DVD rips) count with their stored size, because Stash does not know more.
