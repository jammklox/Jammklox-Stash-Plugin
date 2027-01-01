# Remote Control

Turns the phone into a remote control for Stash on the TV or computer. While a video plays there, you search on the phone, look at suggestions and line up what comes next. It works for videos, Stash TV, pictures, Tag Review, Body Quiz, the duplicate checker and every other page of Stash.

No app and no helper program: both sides are pages in a browser, and they talk to each other through your Stash. Install it from the plugin source (*Settings → Plugins → Available Plugins*) and reload the page. Made for Stash v0.32.0. English, or German if Stash's language is German.

> **Version 0.1.0 has not met a real phone yet.** It was tested with Firefox, Opera and Edge on a computer: one browser was the TV, another one the phone, also with simulated fingers.

## Start

1. **On the TV or computer:** open Stash with its address in the network (not `localhost`) and click the small phone in the menu at the top right. A page with a QR code opens. Click **Start**.
2. **On the phone:** scan the code, or open `http://<your Stash>/remote`. The phone connects by itself.

The click on *Start* allows sound and full screen. After that you only need the phone.

Put the phone's page on the home screen or into the bookmarks. It finds the TV again every time. If several screens are on, tap the name at the top to choose one.

## What is on the phone

| Tab | |
|---|---|
| **Now** | what is on the TV, with the buttons that fit it (next table) |
| **Next** | what comes next: move, remove, shuffle, go on by itself or not. Below it are suggestions: like this one, keep watching, not seen yet, best rated, new, not seen for a long time |
| **Find** | search for scenes, performers, tags, markers, pictures, galleries, studios and groups, and open your saved filters. A tap plays at once, the button next to it plays next. A whole list can run on the TV, in order, mixed or in Stash TV |
| **Browse** | Stash itself on the phone. One button puts the page or the scene on the TV |
| **Pad** | touchpad or arrow keys for everything else, and a text field when the TV waits for text |

At the top: the moon turns the TV dark later (after some minutes or after this video, with the sound fading out), and the eye makes it black and silent at once.

Started the wrong video? *Bring back* returns to the one before, at the same place.

| On the TV | On the phone |
|---|---|
| **Video** | time bar with preview pictures, 10 seconds back and forward, volume, speed, repeat, loop, subtitles, quality, rating, O, organized, tags, and markers to jump to, repeat or add. On the picture: tap to pause, double tap at the side for 10 seconds, pull sideways to seek, swipe up for the next one |
| **Stash TV** | the same, plus info, zoom, turn and overview. What you add on the phone comes in between |
| **Pictures** | next, previous, slideshow with a time of your choice, rating, O |
| **Tag Review** | *Swipe:* right is yes, left is no, up is "don't know". *Single:* tick names and tags, add another tag, save, skip, delete. *Batch* and *Check:* save the page, and set the ticks with the arrows of the Pad |
| **Body Quiz** | choose a game and play it, with all kinds of questions and the hints |
| **Image Duplicate Checker** | both pictures one by one: right merges, left skips, up is "not duplicates", with undo |
| **Beta Safe** | shows a hidden video if you want. The pictures on the phone are censored or blurred like the ones on the TV |
| **Stroker** | its own remote control, and a red Stop button on every tab |

Tag Review needs version 0.12.0 for this, Beta Safe (with Body Quiz) and the Image Duplicate Checker need 0.4.0. Stash TV is a plugin by somebody else, and the remote works with it as it is.

## Good to know

- **Videos fill the window.** *Show the page* on the phone brings back Stash's normal page around the video. You can switch this off on the page with the QR code.
- **Play on the TV:** once you have used a browser as the remote, Stash's player has a button for this in that browser, also on a computer.
- **Normal pages of Stash** cannot be controlled at first, only the page with the QR code. A tick there adds all Stash pages of that browser. They need one click of their own for sound, and full screen ends when the page changes.
- **Keys**, if the phone's page is open on a computer or tablet: space, arrows, Enter, `N` next, `P` previous, `M` sound, Backspace, `/` search.

## A computer that starts by itself

For a computer that is always at the TV. Open the page with the QR code there once and click *Start*. After that, these commands need no click any more:

- **Firefox:** `firefox -kiosk http://<your Stash>/plugin/remote/assets/tv.html`. Allow the sound once: *Settings → Privacy & Security → Autoplay → Settings*, and allow audio and video for your Stash.
- **Edge:** `msedge --kiosk --autoplay-policy=no-user-gesture-required http://<your Stash>/plugin/remote/assets/tv.html`. Chrome has the same switches.
- **Opera** ignored `--kiosk` in our tests. It needs the click, or *Go on without* on the phone, and then the picture is not in full screen.

## What does not work

- **Volume keys and lock screen of the phone.** Browsers give them only to a page that plays sound itself.
- **Keeping the phone's screen on** needs https. With https there is a switch for it: tap the name of the TV.
- **Stash TV in a tab of its own.** Open it with the remote or on the page with the QR code.
- **Stash below another address**, like `https://example.com/stash/`.
- **Passwords** have to be typed at the TV.

## If something goes wrong

| | |
|---|---|
| *No TV found* | Is the page with the QR code open, and do both use the same Stash? |
| No sound | The browser wants a click on its page first. The phone tells you. One click on the TV is enough, and it does not stop the video |
| The TV's address on the QR code is `localhost` | Open Stash there with its address in the network |
| Many notifications "Task Finished", or "Error sending notification" in Stash's log | This happens only if Stash runs as a desktop program. Switch them off in *Settings → Interface → Desktop Integration* |

## How it works

A message from the phone becomes the name of a tiny task in Stash that does nothing. Stash tells every open page about a new task at once, so a command needs only a few hundredths of a second, even while Stash is busy with something else. You may see these tasks for a moment in *Settings → Tasks*. Nothing leaves your network.

**Everybody who can open your Stash can also use the remote** while the page with the QR code is open, and with it a machine that Stroker has connected there. If that is not what you want, give Stash a login (*Settings → Security*) or close the page. When the phone is gone, the machine goes on, unless *Pause when the phone is gone* is switched on in Stroker.

Other plugins can describe their own page for the phone in a few lines: see section 9 of the [technical overview](../../docs/technical-overview.md).
