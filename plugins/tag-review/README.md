# Tag Review for Stash

Suggests tags, performers, markers, galleries and descriptions for your pictures and scenes, and makes confirming them quick. It runs completely on your own machine. **Nothing in Stash changes without your click**, and everything you save can be undone, also days later. It can also make [funscripts](#funscripts) for the scenes you choose. Only deleting a picture cannot, so that always asks first.

The page **Tag Review** in Stash's menu has these tabs:

| Tab | What it is for |
|---|---|
| [Inbox](#inbox) | what you have imported lately, with the sure suggestions already ticked |
| [Batch](#batch) | choose tags and/or a performer, get a grid of pictures, untick what does not fit, press Enter |
| [Single](#single) | one picture or scene at a time, with every suggested tag, the performer and a description |
| [Swipe](#swipe) | one picture, one question: right is yes, left is no. Made for the phone |
| [People](#people) | name an unknown person once on all their pictures, and give performers a face |
| [Markers](#markers) | a video player that proposes scene markers |
| [Galleries](#galleries) | loose pictures that look like one set |
| [Check](#check) | tags and names you have set, and the AI doubts |
| [Map](#map) | your whole library as a map: similar pictures are neighbours, and you can tag an area at once |
| Search | find pictures by their [description](#descriptions-optional) |
| [Funscripts](#funscripts) | scripts for chosen scenes, made at night: the queue and its times |
| [Tags](#tags), [Statistics](#statistics) | what the AI looks for, how often it is right, what it has learned from you |
| [Scan & rules](#scan) | scanning, private people, and everything that was saved |

It also adds a [color filter](#color-filter) to the sidebar of Stash's own **Images** and **Scenes** pages, *Create funscripts…* to the menu of the scene lists, and the tab *Funscript* to the page of every scene.

**U** takes back the last step on every tab. If that step was made before you opened the page, it asks first. Older steps can be taken back one by one under *Scan & rules*.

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

Needs Linux with systemd and Python 3.11 or newer. A processor with AVX2 (Intel from 2013, AMD from 2015) is recommended. A graphics card with Vulkan (also an old AMD one) makes scanning several times faster. The service tests at the start whether the card gives the same results as the processor, and uses it only then. [Funscripts](#funscripts) need such a card, and `ffmpeg`. `setup.sh` installs `ffmpeg`; if you installed the service before version 0.11 and do not have it yet: `sudo apt install ffmpeg`.

**Faces and names.** Wherever you choose a performer or the AI suggests one, their face stands next to the name. It is cut out of their picture in Stash. If there is none, a scanned face of theirs is used. Faces with square corners show the performer, round ones come from the picture you are looking at. In the lists of tags and performers, **Enter** or **Tab** takes the marked entry.

After the update from 0.4 the AI has to look at the performers' pictures once more to know where the face is. The next scan does that at its start. Until then some lists show the top of the picture instead.

## Inbox

New pictures and scenes are looked at as soon as Stash knows them (at the latest after some minutes), also while no scan is running. They wait here, and Stash's menu shows how many: "124 new, 97 clear". *Clear* means that the AI is sure about at least one tag or name.

- Everything from 75 % on is ticked. Up to five more suggestions stand next to it. Tick, untick, add a tag or a name, then press **Enter** for the whole page.
- *later* leaves a picture in the Inbox, **L** leaves all of them. *more …* opens it in Single.
- *Empty the Inbox …* clears it without tagging anything. When it is empty, you can fetch the last 1, 7, 30 or 90 days.
- After the installation the Inbox is empty: only what is imported from then on is new. *Look at new imports right away* can be switched off under *Scan & rules*.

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

The tags that Stash has already stand above the description.

*Delete* removes the picture or scene from Stash and deletes its file. It asks first and **cannot be undone**. Near copies stay, and so do files inside zip archives.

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
| Del | delete (asks first) |
| 1–9 | switch a tag |
| W / N / A | select within / none / all |
| D | tick or untick the description |
| E | edit the description (Ctrl + Enter: done, Esc: cancel) |
| U | undo |

## Swipe

One picture and one question: "Outdoor?" or "Is this Alex?". Swipe right for yes, left for no, up for "don't know". A tap opens the large view. The round arrow goes back, as often as you like.

The button at the top left chooses what is asked: everything mixed, one tag or one performer; the likely ones first, only easy ones, or the hard ones, which teach the AI most. The answers are saved in the background and survive a reload.

On a computer: **→** yes, **←** no, **↑** don't know, **U** back.

## People

**Unknown people.** Everybody without a name who was seen in at least 2 pictures (you can change that), the most frequent first. Click a face to see all pictures of this person, untick the wrong ones, type the name, press Enter. The name can be one from your list, or a new performer that is created in Stash. *Perhaps the same person* shows less certain pictures, not ticked. The face with the star becomes the performer's picture in Stash if there is none yet.

**Performers without a face.** The AI recognizes a performer by the picture in Stash. For those without a usable picture it proposes faces from pictures that already have their name. Choose one, and it is used from then on, on request also as the picture in Stash. A picture you set in Stash yourself is recognized within a few minutes, also while a scan is running.

**Not interesting** hides a person from the list.

## Markers

The AI has noted what it saw at which moment, and turns that into proposals: one lane per tag, blue bars where it shows. The curve behind the bars is the probability. When you open a scene, the AI takes a closer look (a picture every 2 seconds, up to 90 seconds of work) and the bars become more exact.

- Click a bar to go there. Drag it or its ends to change it. The tick decides whether it becomes a marker. Drag on an empty part of a lane to make a marker of your own.
- **✕** on a lane: this tag is not in this scene (the AI learns that). The crossed-out circle: never propose this tag as a marker.
- A tag that fits nearly the whole scene is offered as a tag, not as a marker. *Also give the scene these tags* adds the tags of the markers to the scene.
- The bar at the top chooses the scenes: only certain tags or a performer, a filter, most to mark first, newest, most viewed, longest, shortest or random, and a minimum length.
- The player can play at 0.25 to 4 times the speed, converts videos your browser cannot play, repeats a marker, and shows preview pictures on the timeline if Stash has generated its *scrubber sprites*.

| Key | |
|---|---|
| Space or K | play, pause |
| J / L | 10 seconds back / forward |
| ← / → | 5 seconds (with Shift: 1 second) |
| , / . | one frame back / forward |
| 0–9 | go to 0 % to 90 % |
| ↑ / ↓ | previous / next proposal |
| X | tick or untick it |
| [ / ] | start / end here (also Ü / + on a German keyboard) |
| M | marker of your own: once for the start, once for the end |
| P | tour: play all ticked parts one after another |
| R | repeat this part |
| + / − or Ctrl + wheel | zoom the timeline |
| Shift + M, F | sound, full screen |
| Enter / N | save and next / skip |

Stash shows a small video for each marker only after *Settings → Tasks → Generate* with *Marker Previews*.

## Galleries

Pictures that are in no gallery, but show the same person, clothes and place, are proposed as a set (4 pictures or more). Untick what does not belong, add from *Perhaps these belong to it as well*, check the title, press Enter. The next set opens by itself. You can also add the pictures to a gallery that exists, and it is proposed if they look alike.

*Also name … on every picture* and *Also tag every picture* pass on the performers and tags of the gallery. **N** means "not a set": it is not proposed again. No files are moved.

## Check

All tags and performers you have set yourself and the AI gives less than 20 %. *AI finds again* shows how many of your own ones the AI would have found: if that is low, its doubts mean little. *Check* opens the doubtful pictures in a grid. What you untick loses the tag or name, the AI learns from both.

## Map

Every scanned picture and scene has its place, and similar ones are next to each other. From afar you see dots, from close up the pictures.

- **Filter:** only certain tags or performers (in Stash, or found by the AI, or neither), pictures or scenes, saved filters.
- **Colors:** with and without tags, one tag (orange: in Stash, blue: how sure the AI is), or up to three performers.
- **Tag an area:** press **L** (or hold Shift) and draw around it. The panel shows what these pictures have in common. Click the tags or the performer all of them should get, then *Tag all …*. That is one step for *Undo*, and the AI does not learn from it. *Look through them in the grid* shows the same pictures in Batch.
- *Arrange only these* makes a map of only what is shown, with more room.
- Mouse wheel: zoom. **0**: the whole map. **F**: full screen. Names in italics are performers.

Making the map takes a few minutes for a big library (2 to 3 for 260,000 items), but only the first time. New pictures find their place next to similar ones. When there are too many of them, the page says so, and *arrange everything anew* makes a new map.

## Saved filters

All these tabs and the scan can be limited with **Only what matches**. You can choose

- the quick ones: *without tags*, *without performer*, *in no gallery*, *without studio*, *not organized*,
- every filter you have saved in Stash, for pictures and scenes, and also for performers, galleries, studios, tags, groups and markers ("all pictures of performers who match this").

Several filters are combined with **AND**. A filter that was saved for pictures leaves out the scenes, unless you also choose one for scenes. Stash itself decides what matches, so a filter means the same as on Stash's own pages. A condition that this version of Stash does not know is named and left out.

The list is kept as it was when you chose the filter. A picture that gets its first tag therefore stays in *without tags* until you have checked the other tags as well. *Ask again* brings the list up to date.

## Color filter

Not a tab, but a section **Color** in the sidebar on the left of Stash's own lists: Images, Scenes, and the pictures and scenes of a performer, studio or tag. It finds what has a lot of a color.

- **Choose a color** on the wheel or from the row below it. **+ Color** adds more; then *one of them* or *all of them* must be in the picture.
- **Deviation** says how similar a color has to be. The bright part of the wheel shows what counts.
- **At least this much of the picture**: 20 % is a good start.
- **Most of this color first** sorts by the color. Otherwise Stash's sorting stays.

It works together with all other filters and can be saved like them. Such a saved filter also works in Batch, Single and the scan here.

- **It needs no AI scan.** Colors are looked at once, by themselves, right after the installation or update: about 4 ms per picture and 35 ms per scene, so 240,000 pictures and 23,000 scenes take roughly a quarter of an hour on an old 4-core processor. New files follow after a few minutes.
- **The area counts**, not the thing: "a lot of red", not "a red dress". Black borders do not count. For a scene it is the average of the whole scene.
- **Skin is a pale orange.** Orange, beige, brown and gray therefore match many pictures; use a small deviation. Red, green, blue and purple work best.
- **The first list can take some seconds** in a big library (237,000 pictures sorted by path: 8 seconds), because Stash has to sort all of them. It is fetched as soon as you open the section, and kept for a quarter of an hour.
- The total size next to the number of pictures is not shown while a color is chosen.
- Pictures with a "leave out" tag are found too. Their colors are counted, nothing else.
- Nothing is written to Stash. The label above the list says *custom field*, because that is the kind of condition Stash can keep for a plugin.

## Funscripts

A funscript is a small file that tells a stroker when to move and how far. Tag Review can make one from the picture alone: it watches the video, finds the movement and writes `<name of the video>.funscript` next to it. There is nothing to confirm. Stash finds the script at once and draws its heatmap.

**Choose scenes**

- **Several:** select them on Stash's *Scenes* page, then **…** → **Create funscripts…**. It says how long the work will take and which ones are left out.
- **One:** the tab **Funscript** on the scene's page.

**When it works.** It needs the graphics card for hours, so it works at night: from 1:00 to 7:00, and only while nobody is viewing Stash. The tab *Funscripts* changes that, and *Start now* does not wait. A scene that is not finished in the morning goes on the next night where it was. Scripts and scans never run at the same time: in its hours a scan makes a pause.

**When the queue is empty**, it can go on by itself with scenes that match a [filter](#saved-filters), for example "rating 80 or more, no script yet", the newest, most viewed or shortest first. Without a filter the night ends with the queue.

**How long?** Our estimate is 6 to 10 minutes of work per minute of video on a graphics card from 2015. It has not been measured yet: after your first scene the page shows what your card really needs.

**The result** is on the scene's page:

- Above: how fast it moves in the whole video. Click to go there. Below: the ten seconds around the player's position.
- The percentage is the AI's own guess how well its script agrees with one made by hand. Parts below 50 % are marked in orange. Take a look at these first.
- **Timing** moves everything by 20 or 100 milliseconds, if your device or player is always a little early or late.
- **Make it again …** and **Delete …**. Deleting removes the script, never the video.

**VR** works too: 180° and 360°, two pictures side by side or one above the other, and fisheye. Tag Review recognizes most of them by name, size and what the file says about itself. It looks around in the video and chooses the direction in which the AI is surest. If it looks at the wrong place, open *Make it again …* → *I set it* and turn the picture until the action is inside.

Good to know:

- **It is a machine's guess.** It has learned almost only from wide videos, so upright ones are weaker. It writes one axis: up and down.
- **Scripts by others are safe.** If there is a script that Tag Review has not made, or that somebody has edited since, it is never replaced and never deleted.
- **Stash has to be allowed to write** into the folder of the video.
- The first time, 280 MB of models are downloaded from GitHub. Then the graphics card has to give the same results as the processor for this model too. Otherwise the tab says so and nothing is made.
- While a scene is in work, it needs about 6 GB of free space in `/var/lib/tag-review` per hour of video.
- **Playing:** Stash itself plays scripts only on The Handy. Other devices need a player that looks for the script next to the video.

The work is done by the models of [GoblinScript](https://github.com/ofs69/GoblinScript).

## Scan

- **New imports** are looked at by themselves, see [Inbox](#inbox). A scan is for everything else.
- **Only what matches:** scan only what fits a filter, for example everything without tags.
- **How many:** any number, e.g. 5,000, or all. **Which first:** newest, untagged, most viewed, random, oldest.
- **Until** a time, e.g. 09:00, or every day between two times.
- **Only while nobody is viewing Stash:** the scan pauses as soon as somebody uses Stash in a browser and goes on some minutes after the last click.
- A scan goes on by itself after a restart. Files that cannot be read are counted and skipped.

A processor from 2014 manages about 1 picture per second, a graphics card from 2015 about 3 to 4, or 26 scenes per minute.

## Tags

One line per tag: is it on, how many suggestions are open, how right they are, and what the AI looks for (labels and a sentence, both can be changed). *Switch on all …* switches on everything that is shown in the list, for example all tags you have used at least 20 times. Hundreds of tags at once are fine: 650 tags for 260,000 items take about a minute, once. *Rows on a page* sets how many tags are shown at a time (50 to 1,000, or all).

A dash instead of a checkbox means that the tag is not suggested, because a picture often cannot show it: "Candid", "Asian", "MILF", "Girlfriend", "4K". Click **Allow** in its line to get the checkbox, then switch it on. *Switch on all …* leaves out what you have not allowed. *Block again* takes it back, your answers stay. The AI only has the name to start with, so give it a better sentence with *Change*.

Which words block a tag is listed under **Scan & rules → Rules → Words that block a tag**. Click a word there to switch it off or on, or add your own (`wor*` stands for any ending). Your own words block every tag that has them in its name. When a word starts to block, its tags are switched off and your answers stay; when it stops, switch the tags on here.

Only tags with a word about minors or youth in the name or an alias ("Teen", "Schoolgirl") have no *Allow* button. Those words are shown in the same place, but they cannot be switched off.

## Statistics

- **On top:** how much is scanned, how much you have decided, what went into Stash, how often the AI was right when it was sure, its longest run without a mistake, and how long the open suggestions would take at your speed.
- **Tags and performers:** how often the AI finds each one, how many are open, how right it is (with the margin of error), your answers, and how many of the tags you had set yourself it finds on its own. Click a column to sort, click a name to review it.
- **Charts:** can you trust the percentages, what your answers have taught the AI, how complete your library is, your last 30 days, and the unknown faces that turn up most often. Click a face to give it a name. Every chart can also be read as a table.

## Descriptions (optional)

A small language model (Qwen3.5 2B, run by llama.cpp) writes two or three sentences about each picture. It needs about 2 seconds per item on a graphics card from 2015. You can find pictures by the descriptions on the **Search** tab, and write them into Stash's *Details* field: one by one in *Single*, or all of them under *Scan & rules* (you can also take them out again there). Text of your own is never overwritten, unless you choose *replace* in Single. Descriptions can contain mistakes: treat them as help for searching, and read them before you save them.

## What it never does

- It never tags, names, marks or creates anything by itself. It only proposes. The one exception is up to you: with a filter for the nights it makes [funscripts](#funscripts) by itself.
- It never suggests tags about **minors or youth** ("Teen", "Schoolgirl"). Tags about somebody's age, origin or family, about who somebody is ("MILF", "Asian", "Girlfriend"), about how a picture came about ("Candid") or about files ("4K") are suggested only if you [allow](#tags) them or switch their word off. The AI judges by looks alone, so it is often wrong there.
- Under **Rules** you can name tags for **private people**. Everything with such a tag is left out completely: no suggestions, no names, no descriptions. Performers who appear there are never suggested.
- Under **Rules** you can also choose by **gender** (men, trans, no gender set, women, intersex and non-binary), with two switches that do not depend on each other:
  - *Don't ask about them*: they are not suggested or listed anywhere, and Swipe does not ask about them. Pictures with them still show up, for the tags and for the others in them. To enter such a name by hand, type the whole name.
  - *Hide their pictures*: every picture and scene that has one of them in Stash, or in which the AI recognizes one, is gone from all tabs, also if somebody else is in it.

  The gender is the one set in Stash. The AI does not guess it from a face, so people it does not recognize still show up. Scans go on as before, and nothing in Stash changes.
- It sends nothing to the internet. The models are downloaded once by `setup.sh`, those for funscripts when you make the first one.

## Good to know

- Data is in `/var/lib/tag-review`: the database with your answers, the fingerprints (about 1.7 GB per 500,000 pictures and frames), the colors (about 0.6 KB per picture or scene), the map and the models. If the folder is lost, the tags in Stash stay, but the scan starts again.
- Memory: about 1 GB, about 3 GB for a library with 250,000 items and hundreds of tags.
- **Saving is slow?** Some plugins start a program every time a picture changes. Then every saved picture takes 0.1 to 0.3 seconds instead of a thousandth, also when you tag in Stash itself. *Scan & rules* names such a plugin. The page does not wait for it: you can go on while it saves. Just do not close the tab as long as it says "saving".
- **Undo** takes away exactly what a step has created: markers, a gallery, a new performer. If you have changed it in Stash since then, it stays and the page says so.
- **On the TV, with the phone in your hand:** the plugin [Remote Control](../remote) shows the question of *Swipe* and the names and tags of *Single* on the phone, with the same swipes and buttons. *Batch* and *Check* work with its arrow keys. `/tag-review?tab=swipe` opens a tab directly, also as a bookmark.
- **With [Beta Safe](../beta-safe)** switched on, the map shows only dots and the player no preview pictures, because these would not be censored.
- **Is port 9996 safe?** It answers only browsers that are logged in to Stash. If Stash has no login, it refuses public IP addresses, the same as Stash does. Do not forward it to the internet.
- Logs: `journalctl -u tag-review -f`
- Remove: `sudo bash ~/.stash/plugins/tag-review/setup.sh --uninstall` (`--purge` also deletes the data).
- The face models (InsightFace *buffalo_l*) are free for **non-commercial use only**. Recognition can be switched off under *Rules*. The other models: SigLIP 2, JoyTag and Qwen3.5 (Apache 2.0), GoblinScript, V-JEPA 2.1 and TransNetV2 (MIT).
