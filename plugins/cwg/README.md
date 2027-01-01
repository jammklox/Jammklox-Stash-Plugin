# CWG – Caption and Wallpaper Generator

Makes wallpapers and caption pictures from your own library. It cuts people out of your pictures, crops, layers and recolors them, and sets text on them.

**No part of a picture is AI-generated.** Three small models only find out where a person is. Every pixel comes from your pictures, or is a color, a pattern or a letter. If you like, a language model in your own network writes ideas for texts; it never gets a picture.

Install it from the plugin source (*Settings → Plugins → Available Plugins*), run the setup once (see below), reload the page and click **CWG** in the menu. Made for Stash v0.32.0. English, or German if Stash's language is German.

## What it can do

| | |
|---|---|
| **Create** | suggestions by performer, body part, pose, tag, saved filter and rating, in 26 layouts, or one picture made of hundreds of others. You choose colors, background, look, edges and font, copy them from a picture you like, or leave them open |
| **Editor** | every suggestion and every saved design is made of layers: pictures, cutouts, texts, shapes, shades and blur. Move, crop, turn, recolor, swap the picture, undo |
| **Cutouts** | whole people, or exactly the part you click on. Cut out once and stored for reuse. Correct them with a brush or by clicks |
| **Texts** | a collection of captions with categories, tags and favorites. Write them, import TXT, CSV and JSON, or let a language model at home suggest some |
| **Gallery** | your saved designs, sets, stories and films. Designs stay editable and can be exported again in another size. One click puts a finished picture into Stash |
| **Every day** | a new wallpaper for each of your screens. Your PC and your phone fetch it by themselves |

Formats: the size of your screen, Full HD to 4K, 21:9 and 32:9, several screens side by side (one picture each), phones and tablets, square and photo formats, or your own size up to 40 megapixels. As JPEG, PNG or WebP.

**From a picture in Stash:** the magic wand "Make a CWG from this" is in the toolbar of every picture's page, and on its card when the mouse is over it. CWG then makes suggestions with exactly this picture.

## Setup (once)

```
sudo bash <Stash's config folder>/plugins/cwg/setup.sh
```

It installs the service `cwg`, which does the drawing, with its own Python packages and models in `/var/lib/cwg` (about 450 MB).

- **You need** Linux with systemd, Python 3.11 or newer and about 3 GB of free memory. No graphics card.
- **Port 9994** has to be open in the firewall for the computers that use Stash. `--port` chooses another one; enter it in *Settings → Plugins → CWG* as well.
- **If Stash has a login,** create an API key (*Settings → Security*). The service finds it by itself. The page then works only for browsers that are logged in to Stash.
- **Large files on another disk:** `setup.sh --store /mnt/disk/cwg` puts cutouts, films and the small copies for mosaics there, for example on a hard drive. What exists already moves along, and later runs remember the folder.
- **Updates** of the plugin need no new setup. The service notices them, installs what is new and starts again. That can take a minute.
- **Remove it** with `setup.sh --uninstall` (keeps your designs) or `--purge` (deletes them). `setup.sh --help` lists all options.

The service needs 100 to 500 MB of memory, depending on the size of your library, and up to 1 GB more while you work with it. The part that makes cutouts takes up to 1.5 GB and ends after three minutes without work.

## Which pictures it uses

Pictures with a performer. In CWG's settings you can add saved filters of Stash, and the pictures that match them are used too.

**Always left out:**

- what is private in Tag Review
- tags, folders and galleries with words about minors or youth, and performers who were under 18 on the date of the picture
- candid, spy, voyeur, leaked and similar
- pictures with a tag you leave out in the settings of CWG or Tag Review
- pictures CWG has made itself

There is no switch for the first three. Right before CWG shows or uses a picture, it asks Stash about it once more; an answer counts for one minute, for the small pictures of a mosaic for ten. If a tag is added later, the cutouts of that picture are deleted, and designs with it are no longer shown. If Tag Review is installed but its private list cannot be read, CWG uses no picture at all.

## Create

- **Pictures:** choose performers, parts, poses and tags, or nothing at all. "+ other choice for the next picture" gives each place in the layout its own choice, for example two performers side by side. "+ a certain picture" puts a picture into every suggestion.
- **Resolution:** normally every pixel of the design has its own pixel in the source picture. You can ask for more, or allow smaller ones with a warning. The editor shows the value for each layer.
- **Text:** a caption takes its text from the categories and tags you choose, or you write one. On a wallpaper an own text is optional. It goes to a quiet corner.
- **Copied style:** choose a picture you like, from the library or as a file. CWG measures its colors, light, grain and frame, and uses them for your own pictures. Nothing of the picture itself is used, and the file is not stored.
- **Keep and shuffle:** "Variations" keeps the parts you choose (pictures, layout, colors, text) and draws the rest again. It also works for designs in the gallery.
- **Keep free:** leaves room for the clock of a phone, icons or a taskbar.
- **Save choices** stores everything you have set under a name.

CWG avoids pictures it used recently, and near copies of a picture that is already in the design. It keeps text away from faces as far as the layout allows, and checks the contrast between letters and ground.

### It learns what you like

Keep a design with the heart, or click "More like this" and "Less like this". CWG then suggests such pictures, layouts, colors and fonts more or less often. It also learns from the stars and the O counter in Stash, and from tags you name in the settings.

One suggestion in five ignores all that, so that there is always something new. The settings show what was learned. You can take out single points, change how much it counts, or switch it off. It is plain counting on your own machine.

### Mosaic

One picture made of 200 to 6,000 others. You choose the large picture or leave it to chance, where the small ones come from, their shape, and how far their colors adapt. The first mosaic takes longest, because CWG has to read small copies of some thousand pictures. Later ones use these copies and add a few hundred. 1,000 copies need about 10 MB.

## Sets, stories and things that move

- **Set:** designs that go together. "Set …" at a suggestion or a saved design makes more in the same style with other pictures, or the same pictures in other formats, for example for PC and phone.
- **Story:** designs one after the other, with texts that stay as long as they take to read. A text in parts (`---`) becomes one with "Slideshow": every part gets its own picture. Play it in the browser in full screen, or save it as a film. Or choose any designs in the gallery, put them in order and save them as a set or a story.
- **Animate:** people, pictures and ground float at different depths, in a loop without a seam. Nothing is invented: where a person moves away from the picture, you see its blurred colors. You get a film (MP4, up to 4K) or a single HTML file that also follows the mouse. Both work in programs such as [Lively Wallpaper](https://github.com/lively-community/lively) and Wallpaper Engine.

Making a film takes from half a minute to several minutes. You can go on working meanwhile.

## Every day: the wallpaper of the day

Add your screens in the tab *Every day*. For each of them you choose the format, what it shows (new designs by your choice, your favorites or a set) and how often there is a new one: every hour, every 6 or 12 hours, or every day. A phone can show the same pictures and colors as the PC.

Each screen has an address that always gives its current picture. The page shows the steps for every device:

| | |
|---|---|
| **Windows** | copy a text into PowerShell once. The PC then asks every hour |
| **Android** | an app that gets a wallpaper from an address, such as the free [Remote Wallpaper](https://github.com/cssnr/remote-wallpaper-android), or Tasker |
| **iPhone, iPad** | a shortcut with two actions ("Get Contents of URL", "Set Wallpaper") that runs every day |
| **others** | every program that shows a picture from an address; for GNOME there is a line for cron |

It is off until you switch it on. A wallpaper program cannot log in to Stash, so the address contains a secret word: **everybody in your network who knows it sees this one picture, without a login and without Beta Safe.** It does not work from the internet. "New secret address" ends all old ones at once.

## How good are the cutouts?

| | |
|---|---|
| one person, clear picture | good, including hair |
| several people | good if they stand apart. Where they touch or cover each other, the edge runs through them. There is also a cutout of everybody together |
| one body part | the outer edge is that of the body, and where the part ends, it fades out. For an exact outline see below |
| dark, blurred, very unusual poses | often unusable. CWG rates each cutout and uses only clean ones for suggestions |

One cutout takes about 2 to 6 seconds on a processor with four cores, and only the first time. In the tab *Cutouts*, CWG can make them for chosen performers or your favorites every night. 1,000 cutouts need about 30 MB. You set the limit, and those that were not used for the longest time go first.

**Exact parts:** "Collect exact parts" goes through the pictures with a body part, suggests an outline, and you say yes or correct it with a click. You can also give a part a name of your own, such as hands or shoes. In *Create* you then choose "Only what you cut out yourself", and designs use exactly these parts.

## Texts

| You write | It becomes |
|---|---|
| `# Big words` | headline |
| `some *words*` | in the accent color |
| `---` on a line of its own | the next panel of a story |
| `{you}` | the name from the settings |
| `{weekday}`, `{weekday_de}` | the day of the week |
| `{this\|that\|other}` | one of them at random |

Every category has its own style: which colors, backgrounds and fonts are likely. Some neutral samples are included, so that you can try it at once. The categories *Gooning, Sissification, Femdom, Worship, Teasing and denial, Chastity, Hypnosis* and *Praise* come with a style, but without texts. You fill them yourself. You can also add your own categories.

**Import:** one text per line, or longer ones with an empty line between them. A line `@category Name` or `@tags a, b` holds for everything after it. CSV files have the columns `text, category, tags, favorite`, JSON files look like this:

```json
{"captions": [{"text": "# Hello\n*world*", "category": "Calm", "tags": ["sea"], "favorite": true}]}
```

**Ideas from a language model:** if [Ollama](https://ollama.com/), LM Studio or a similar program runs in your network, choose it in the settings. It can then write texts for a category, or shorten, rephrase and translate yours, or turn one into a story. It gets the category, your wish and, if you allow it, a few of your own texts as examples, never a picture or a performer's name. Nothing goes into the collection before you take it. Addresses on the internet are refused. A small model on a processor needs one or two minutes for an answer. If the model answers only on the machine or in the container where Stash runs, choose "Stash, for a model that answers only where Stash runs".

Texts about minors are refused everywhere.

## Into Stash

Choose a folder inside one of Stash's libraries in the settings first. "Add to Stash" then writes the finished picture there, lets Stash scan it, and adds the tag `CWG`, the performers of the pictures used (can be switched off) and links to those pictures. An existing file is never overwritten.

## With the other plugins

Both are optional, and CWG only reads their data.

- **Beta Safe** knows where which body part is. Without it there is no choice by body part. While Beta Safe censors a browser, CWG stays closed there, because it shows uncensored pictures.
- **Tag Review** knows poses, faces and your private list. Without it there is no choice by pose.

## What it does not do

- It makes up no image content: no generated backgrounds, no enlarging with AI, no undressing.
- It builds no new bodies. There is no face swap and no reshaping. Different people in one design always keep a visible outline, so that nobody takes them for one photo.
- It writes no performer's name into a text by itself. A small line with the names in a corner is possible, but off until you switch it on.
- It uploads nothing.

## Own fonts

Put TTF or OTF files into `/var/lib/cwg/fonts` and click "Look for new fonts" in the settings. The 14 fonts that come with CWG are free (SIL Open Font License or Apache License, see [LICENSES.txt](service/fonts/LICENSES.txt)).

## When something does not work

| | |
|---|---|
| "The CWG service does not answer" | `systemctl status cwg` and `journalctl -u cwg -n 50`. Is port 9994 open? After an update, wait a minute |
| "No picture fits this choice" | take away a tag, a pose or a part |
| "No picture is big enough for this format" | allow smaller ones, with a warning, or choose a smaller format |
| "There is no good cutout for this choice" | choose more performers, or cut something out by hand (tab *Cutouts*) |
| no choice by body part or pose | Beta Safe or Tag Review is missing, or has not looked at the pictures yet |
| "Not added to Stash: Stash may not write there" | the user that runs Stash needs write access to the folder |
| a suggestion takes several seconds | it is cutting somebody out. The next one with this picture is quick |
| a device keeps an old wallpaper | open its address in a browser on that device. If there is no picture, the device is not in your network, the port is closed, or the address was renewed |
| "the language model does not answer" | is the address right, and may other computers reach the model? Ollama listens only on its own machine unless `OLLAMA_HOST` says otherwise |

## The models

They come from Hugging Face during the setup, with a fixed version and checksum, and run on your machine only.

| | |
|---|---|
| [RTMO-s](https://huggingface.co/Xenova/RTMO-s) (OpenMMLab) | finds people and 17 points of each body |
| [MobileSAM](https://huggingface.co/Acly/MobileSAM) (Kyung Hee University) | finds what belongs to a body or to a click |
| [MODNet](https://huggingface.co/Xenova/modnet) (City University of Hong Kong) | fine edges and hair |

All three are under the Apache License 2.0. Films are written with [PyAV](https://github.com/PyAV-Org/PyAV), which brings its own FFmpeg.
