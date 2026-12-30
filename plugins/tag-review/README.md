# Tag Review for Stash

Suggests tags, performers and descriptions for your pictures and scenes, and makes confirming them quick. The page **Tag Review** in Stash's menu has two ways to work:

- **Batch**: choose one or more tags and/or a performer, get a grid of pictures, untick what does not fit, press Enter.
- **Single**: one picture or scene at a time, with every suggested tag from most to least likely, the performer and a description.

A **Statistics** page shows what the AI finds, how often it is right and what it has learned from you.

It runs completely on your own machine. **Nothing in Stash changes without your click**, and every saved page can be undone, also days later.

## How it works

```
Browser (Stash page "Tag Review") ──► Tag Review service (:9996) ──► Stash (:9999)
                                       │ looks at every picture once and keeps a small fingerprint
                                       └ learns from your answers, one small model per tag
```

1. **Scan.** Three free models look at each thumbnail, and at up to 24 frames of each scene. They store a fingerprint of the content (about 3 KB) and of the faces. This is the slow part, and it is needed only once per item.
2. **Guess.** For every tag you switch on, the service combines the labels the models know with a sentence such as "a photo taken at the beach". Results of the [Beta Safe](../beta-safe) plugin (NudeNet) are used too if they exist.
3. **Learn.** Your answers train a small model for this tag within seconds. New tags need no new scan.
4. **How sure?** Percentages are adjusted to your answers: of 100 pictures marked "90 %", about 90 should be right. The page shows the expected share of right suggestions, its margin and the number of answers behind it. The less your answers say about a kind of picture, the closer its percentage stays to 50 %. In tests with 130 tags whose truth was known, the real share was inside the margin about 9 times out of 10. Even before the first answer, suggestions of 75 % or more were right in about 9 of 10 pictures and 8 of 10 scenes (636 tags, judged by a larger model).

## Installation

1. Install the plugin: Stash → *Settings → Plugins → Available Plugins* → source `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml` → **Tag Review**.
2. Install the service **once** on the machine that runs Stash:
   ```
   sudo bash ~/.stash/plugins/tag-review/setup.sh
   ```
   `~/.stash` is Stash's default config folder. Add `--describe` if you also want written descriptions (2 GB more). Other options are at the top of `setup.sh`.
3. If the machine has a firewall, open TCP port **9996** for the computers that use Stash.
4. If Stash has a **login**, create an API key (*Settings → Security*). The service reads it from `config.yml`. The page itself uses your normal Stash login.
5. Open **Tag Review → Tags**, switch on some tags (or all of them with one click), then start a scan under **Scan & rules**. A first scan of 5,000 pictures is enough to try it.

After an update of the plugin in Stash, the service notices the new version and restarts itself.

Needs Linux with systemd and Python 3.11 or newer. A processor with AVX2 (Intel from 2013, AMD from 2015) is recommended. A graphics card with Vulkan (also an old AMD one) makes scanning several times faster. The service tests at the start whether the card gives the same results as the processor, and uses it only then.

## Batch

- Several tags and a performer are combined with **AND**: a picture is shown if all of them are likely enough. The list of performers opens on a click, those with the most open suggestions come first.
- **Only what matches** limits the page to one of Stash's filters, see [Saved filters](#saved-filters).
- Pictures the AI finds likely (50 % or more) start ticked, the others do not. *They start* changes that.
- **Ticked** pictures get all chosen tags. **Unticked** ones get nothing. With one tag this counts as "no". With several it only means "not all of these", so nothing is concluded about a single tag. Other suggestions for these pictures always stay open.
- The **name** at the bottom of a tile can be corrected right there: three candidates, *Show more*, search, *not this person*, or remove a wrong name from Stash.
- Nearly identical pictures of one folder are shown as one stack (**×12**) and decided together. Click the number to take single pictures out.
- *Accept the rest …* tags everything that is left in the chosen range. It first shows how many pictures that are and how many mistakes to expect, and offers to check a random page before. It runs in the background, can be stopped, and is one step for *Undo*. The AI does not learn from it.
- **Nothing in this range?** The AI knows about half of the usual tags by sight. The others it only knows as a sentence, and there it is careful at first. *Show the likeliest ones* is the way in: tick what fits on a page or two, and it has learned what you mean.

| Key | |
|---|---|
| Enter | save the page |
| A | all / none |
| Shift + click | tick or untick a whole row of pictures |
| Ctrl + click | open in Stash |
| U | undo |

## Single

Choose what comes next: most to gain, most unsure, quick wins, biggest stacks, rare tags, unknown faces, newest, most viewed or random.

*Select* sets what is ticked at the start: everything **within** a percentage range, **none** or **all**. It stays that way for the next pictures and also applies to the performer in the top row. If no name is ticked there, three candidates and *Show more* appear.

The 10 to 20 likeliest tags are listed, *Show more* adds others. *Tags in the list* sets another number: 10 to 100, or all. A listed tag that you leave unticked counts as "no" (you can change that to "stays open" at the bottom). What was not listed always stays open, and so do tags below 4 %.

Long tag names are shown in full. The line between picture and tags can be dragged; a double click puts it back.

The **description** stands above the tags. It goes into Stash's *Details* field when you save, if it is ticked:

- *Ticked at the start*: if Stash has no text yet (default), always, or never.
- Click a sentence to leave it out. *Edit* opens the text for typing. *New text*, *Shorter* and *Longer* ask the AI again, and it is told which tags you have ticked.
- If Stash already has a text, you see it and choose: add the new one below, or replace it. If that field has changed in Stash since you opened the picture, it is left alone and the page says so.
- *Write one for every picture I open* prepares the text in advance, also for the next picture. While a scan is using the graphics card, there are no new texts.

| Key | |
|---|---|
| Enter | save and next |
| → | skip |
| 1–9 | switch a tag |
| W / N / A | select within / none / all |
| D | tick or untick the description |
| E | edit the description (Ctrl + Enter: done, Esc: cancel) |
| U | undo |

## Saved filters

Batch, Single and the scan can be limited with **Only what matches**. You can choose

- the quick ones: *without tags*, *without performer*, *in no gallery*, *without studio*, *not organized*,
- every filter you have saved in Stash, for pictures and scenes, and also for performers, galleries, studios, tags, groups and markers ("all pictures of performers who match this").

Several filters are combined with **AND**. A filter that was saved for pictures leaves out the scenes, unless you also choose one for scenes. Stash itself decides what matches, so a filter means the same as on Stash's own pages. A condition that this version of Stash does not know is named and left out.

The list is kept as it was when you chose the filter. A picture that gets its first tag therefore stays in *without tags* until you have checked the other tags as well. *Ask again* brings the list up to date.

## Scan

- **Only what matches:** scan only what fits a filter, for example everything without tags.
- **How many:** any number, e.g. 5,000, or all. **Which first:** newest, untagged, most viewed, random, oldest.
- **Until** a time, e.g. 09:00, or every day between two times.
- **Only while nobody is viewing Stash:** the scan pauses as soon as somebody uses Stash in a browser and goes on some minutes after the last click.
- A scan goes on by itself after a restart. Files that cannot be read are counted and skipped.

A processor from 2014 manages about 1 picture per second, a graphics card from 2015 about 3 to 4, or 26 scenes per minute.

## Tags

One line per tag: is it on, how many suggestions are open, how right they are, and what the AI looks for (labels and a sentence, both can be changed). *Switch on all …* switches on everything that is shown in the list, for example all tags you have used at least 20 times. Hundreds of tags at once are fine: 650 tags for 260,000 items take about a minute, once. *Rows on a page* sets how many tags are shown at a time (50 to 1,000, or all).

## Statistics

- **On top:** how much is scanned, how much you have decided, what went into Stash, how often the AI was right when it was sure, its longest run without a mistake, and how long the open suggestions would take at your speed.
- **Tags and performers:** how often the AI finds each one, how many are open, how right it is (with the margin of error), your answers, and how many of the tags you had set yourself it finds on its own. Click a column to sort, click a name to review it.
- **Charts:** can you trust the percentages, what your answers have taught the AI, how complete your library is, your last 30 days, and the unknown faces that turn up most often. Click a face to give it a name. Every chart can also be read as a table.

## Descriptions (optional)

A small language model (Qwen3.5 2B, run by llama.cpp) writes two or three sentences about each picture. It needs about 2 seconds per item on a graphics card from 2015. You can find pictures by the descriptions on the **Search** tab, and write them into Stash's *Details* field: one by one in *Single*, or all of them under *Scan & rules* (you can also take them out again there). Text of your own is never overwritten, unless you choose *replace* in Single. Descriptions can contain mistakes: treat them as help for searching, and read them before you save them.

## What it never does

- It never suggests tags about somebody's **age, origin or family**, or about **who somebody is** ("Teen", "Asian", "Girlfriend"), or tags about files ("4K").
- Under **Rules** you can name tags for **private people**. Everything with such a tag is left out completely: no suggestions, no names, no descriptions. Performers who appear there are never suggested.
- It sends nothing to the internet. The models are downloaded once by `setup.sh`.

## Good to know

- Data is in `/var/lib/tag-review`: the database with your answers, the fingerprints (about 1.7 GB per 500,000 pictures and frames) and the models. If the folder is lost, the tags in Stash stay, but the scan starts again.
- Memory: about 1 GB, about 3 GB for a library with 250,000 items and hundreds of tags.
- **Saving is slow?** Some plugins start a program every time a picture changes. Then every saved picture takes 0.1 to 0.3 seconds instead of a thousandth, also when you tag in Stash itself. *Scan & rules* names such a plugin. The page does not wait for it: you can go on while it saves. Just do not close the tab as long as it says "saving".
- **Is port 9996 safe?** It answers only browsers that are logged in to Stash. If Stash has no login, it refuses public IP addresses, the same as Stash does. Do not forward it to the internet.
- Logs: `journalctl -u tag-review -f`
- Remove: `sudo bash ~/.stash/plugins/tag-review/setup.sh --uninstall` (`--purge` also deletes the data).
- The face models (InsightFace *buffalo_l*) are free for **non-commercial use only**. Recognition can be switched off under *Rules*. The other models: SigLIP 2, JoyTag and Qwen3.5 (Apache 2.0).
