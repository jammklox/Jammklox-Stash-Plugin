# CWG – Caption and Wallpaper Generator

Makes wallpapers and caption pictures from your own library. It cuts people out of your pictures, crops, layers and recolors them, and sets text on them.

**No part of a picture is AI-generated.** Three small models only find out where a person is. Every pixel comes from your pictures, or is a color, a pattern or a letter.

Install it from the plugin source (*Settings → Plugins → Available Plugins*), run the setup once (see below), reload the page and click **CWG** in the menu. Made for Stash v0.32.0. English, or German if Stash's language is German.

## What it can do

| | |
|---|---|
| **Create** | suggestions by performer, body part, pose, tag, saved filter and rating, in 26 layouts. You choose colors, background, look, edges and font, or leave them open |
| **Editor** | every suggestion and every saved design is made of layers: pictures, cutouts, texts, shapes, shades and blur. Move, crop, turn, recolor, swap the picture, undo |
| **Cutouts** | whole people or what you click on, cut out once and stored for reuse. Correct them with a brush or by clicks |
| **Texts** | a collection of captions with categories, tags and favorites. Write them, or import TXT, CSV and JSON |
| **Gallery** | your saved designs. They stay editable and can be exported again in another size. One click puts a finished picture into Stash |

Formats: the size of your screen, Full HD to 4K, 21:9 and 32:9, several screens side by side (one picture each), phones and tablets, square and photo formats, or your own size up to 40 megapixels. As JPEG, PNG or WebP.

## Setup (once)

```
sudo bash <Stash's config folder>/plugins/cwg/setup.sh
```

It installs the service `cwg`, which does the drawing, with its own Python packages and models in `/var/lib/cwg` (about 350 MB).

- **You need** Linux with systemd, Python 3.11 or newer and about 2 GB of free memory. No graphics card.
- **Port 9994** has to be open in the firewall for the computers that use Stash. `--port` chooses another one; enter it in *Settings → Plugins → CWG* as well.
- **If Stash has a login,** create an API key (*Settings → Security*). The service finds it by itself. The page then works only for browsers that are logged in to Stash.
- **Updates** of the plugin need no new setup. The service notices them and starts again.
- **Remove it** with `setup.sh --uninstall` (keeps your designs) or `--purge` (deletes them). `setup.sh --help` lists all options.

The service needs about 100 MB of memory, and up to 1.5 GB while it makes cutouts. That part ends after three minutes without work.

## Which pictures it uses

Pictures with a performer. In CWG's settings you can add saved filters of Stash, and the pictures that match them are used too.

**Always left out:**

- what is private in Tag Review
- tags, folders and galleries with words about minors or youth, and performers who were under 18 on the date of the picture
- candid, spy, voyeur, leaked and similar
- pictures with a tag you leave out in the settings of CWG or Tag Review
- pictures CWG has made itself

There is no switch for the first three. Right before CWG shows or uses a picture, it asks Stash about it once more; an answer counts for one minute. If a tag is added later, the cutouts of that picture are deleted, and designs with it are no longer shown. If Tag Review is installed but its private list cannot be read, CWG uses no picture at all.

## Create

- **Pictures:** choose performers, parts, poses and tags, or nothing at all. "+ other choice for the next picture" gives each place in the layout its own choice, for example two performers side by side.
- **Resolution:** normally every pixel of the design has its own pixel in the source picture. You can ask for more, or allow smaller ones with a warning. The editor shows the value for each layer.
- **Text:** a caption takes its text from the categories and tags you choose, or you write one. On a wallpaper an own text is optional. It goes to a quiet corner.
- **Keep and shuffle:** "Variations" keeps the parts you choose (pictures, layout, colors, text) and draws the rest again.
- **Keep free:** leaves room for the clock of a phone, icons or a taskbar.
- **Save choices** stores everything you have set under a name.

CWG avoids pictures it used recently, and near copies of a picture that is already in the design. It keeps text away from faces as far as the layout allows, and checks the contrast between letters and ground.

## How good are the cutouts?

| | |
|---|---|
| one person, clear picture | good, including hair |
| several people | good if they stand apart. Where they touch or cover each other, the edge runs through them. There is also a cutout of everybody together |
| one body part | the outer edge is that of the body, and where the part ends, it fades out. An exact outline needs "By clicks" and the brush |
| dark, blurred, very unusual poses | often unusable. CWG rates each cutout and uses only clean ones for suggestions |

One cutout takes about 2 to 6 seconds on a processor with four cores, and only the first time. In the tab *Cutouts*, CWG can make them for chosen performers or your favorites every night. 1,000 cutouts need about 30 MB. You set the limit, and those that were not used for the longest time go first.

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
- It writes no performer's name into a text by itself.
- It uploads nothing.

## Own fonts

Put TTF or OTF files into `/var/lib/cwg/fonts` and click "Look for new fonts" in the settings. The 14 fonts that come with CWG are free (SIL Open Font License or Apache License, see [LICENSES.txt](service/fonts/LICENSES.txt)).

## When something does not work

| | |
|---|---|
| "The CWG service does not answer" | `systemctl status cwg` and `journalctl -u cwg -n 50`. Is port 9994 open? |
| "No picture fits this choice" | take away a tag, a pose or a part |
| "No picture is big enough for this format" | allow smaller ones, with a warning, or choose a smaller format |
| "There is no good cutout for this choice" | choose more performers, or cut something out by hand (tab *Cutouts*) |
| no choice by body part or pose | Beta Safe or Tag Review is missing, or has not looked at the pictures yet |
| "Not added to Stash: Stash may not write there" | the user that runs Stash needs write access to the folder |
| a suggestion takes several seconds | it is cutting somebody out. The next one with this picture is quick |

## The models

They come from Hugging Face during the setup, with a fixed version and checksum, and run on your machine only.

| | |
|---|---|
| [RTMO-s](https://huggingface.co/Xenova/RTMO-s) (OpenMMLab) | finds people and 17 points of each body |
| [MobileSAM](https://huggingface.co/Acly/MobileSAM) (Kyung Hee University) | finds what belongs to a body or to a click |
| [MODNet](https://huggingface.co/Xenova/modnet) (City University of Hong Kong) | fine edges and hair |

All three are under the Apache License 2.0.
