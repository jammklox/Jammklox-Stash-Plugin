# Stroker

Drives an **OSSM** and an **OSR2+** from Stash: with the funscript of a scene, to the beat of its music, with strokes of its own, or with a program for a whole session. Your browser talks to the machine directly over Bluetooth, USB or Wi-Fi. There is no helper program and no cloud.

Install it from the plugin source (*Settings → Plugins → Available Plugins*) and reload the page. The wave icon at the top right opens the panel. Made for Stash v0.32.0. English, or German if Stash's language is German.

> **Version 0.1.0 has not met a real machine yet.** It was tested with simulated ones (the OSSM with the motion planning of its firmware) and with emulated Bluetooth and serial ports. Try it without your body first, with a low speed limit, and keep the power switch within reach.

## What it can do

| | |
|---|---|
| **Script** | follows the funscript of the scene, also after a jump, a pause and at another playback speed. Strokes that are too fast for your limits get shorter, or some are left out. Long pauses can be filled with slow strokes |
| **Beat** | listens to the sound of the video and strokes on the beat. If there is no clear beat, the loudness sets the tempo |
| **Stroker** | nine patterns, tempo, feel (quick in and slow out, or the other way around) and variation. Works on every page, also without a video |
| **Program** | runs by itself through several steps: warm up, edging, milking, teasing, quick, or your own |
| **"I'm close"** | stops, waits and comes back slowly. A program waits meanwhile |
| **Profiles** | "Dildo" and "Milker" for the OSSM, "Sleeve" for the OSR2+, and your own copies |
| **More axes of the OSR2+** | twist, roll, pitch and vibration move along with the strokes, or follow their own scripts |
| **Per scene** | own timing, shorter range, lower speed, another start. Stored in the scene, so every browser has it |
| **Phone** | controls the browser that has the machine, without an app |

## Which browser?

| | Firefox | Opera, Chrome, Edge |
|---|---|---|
| OSSM, Bluetooth | no, Firefox has no Bluetooth | yes, after the setting below |
| OSR2+, USB | yes, after the setting below | yes, after the setting below |
| OSR2+, Bluetooth ([how](#osr2-over-bluetooth-or-wi-fi)) | no | yes, after the setting below |
| OSR2+, Wi-Fi ([how](#osr2-over-bluetooth-or-wi-fi)) | yes | yes |

Browsers allow Bluetooth and USB only on https pages. If your Stash has no https, tell the browser once that it may trust this address. *Stroker → Setup* shows these steps with your own address to copy:

- **Opera, Chrome, Edge:** open `opera://flags/#unsafely-treat-insecure-origin-as-secure` (or `chrome://…`, `edge://…`), enter the address of Stash like `http://192.168.0.10:9999`, choose *Enabled* and restart the browser.
- **Firefox** needs two settings. Open `about:config`:
  1. Search for `dom.securecontext.allowlist`. It is not there yet: choose *String*, press the plus sign and enter only the name or number of the server, like `192.168.0.10`.
  2. Search for `dom.webserial.gated` and press the button with the arrows, so that it says `false`. Otherwise Firefox gives USB only to https pages.

  Then reload Stash.

If you open Stash under several addresses, enter all of them, separated by commas. The browser still asks you which device or port the page may use.

## OSSM

1. The official firmware, version 1.0.63 or newer. A build of your own is fine too.
2. *Bluetooth* → choose the OSSM → *Get ready*. If it has not measured its travel since it was switched on, it does that now: **it drives slowly through its whole length, so keep the way clear and take nothing in yet.** Then it asks you to turn the knob to zero.
3. Turn the knob up and press *Start*.

The knob on the machine stays the upper limit for the speed. You can switch that off in the profile. Its maker calls the streaming mode that this plugin uses experimental.

**As a milker:** choose the profile *Milker*. It has a short, soft stroke and stays where it is in a pause, so the sleeve does not slip off. *Machines → Put on and take off* drives slowly to the end or to the middle, and the program *Milking* fits it.

**Other hardware or your own top speed:** *Machines → About the machine*. *Measure* finds out the length of the travel by itself.

## OSR2+ over Bluetooth or Wi-Fi

USB works with every TCode firmware. For a connection without a cable, the board needs [TCodeESP32](https://github.com/jcfain/TCodeESP32/releases). The release contains instructions for flashing. Write down your old settings first (servo centers, limits).

1. After flashing, the board opens the Wi-Fi network `TCodeESP32Setup` (password `tcode_6969`). Connect to it, open `http://192.168.69.1` and enter your own Wi-Fi.
2. **Wi-Fi:** in Stroker choose *Wi-Fi* and enter `tcode.local` or the board's address. This needs no browser setting and works in Firefox, too.
3. **Bluetooth:** on the board's page switch on *BLE enabled*, leave *BLE device* at TCode and restart the board. In Opera choose *Bluetooth* and then `TCODE-ESP32`.

The SR6 and other TCode v0.3 machines should work as well, but the plugin was made for the OSR2+.

## Your limits

| | |
|---|---|
| **Stroke** | innermost and outermost point. The machine never goes beyond them. The OSSM gets them as its own limits as well |
| **Speed limit** | highest speed, in percent and mm/s. Below it you see how many full strokes a minute that allows |
| **Acceleration** | how hard it may turn around. Low is soft. An OSSM always turns as softly as the time allows, so there this decides how short and quick the strokes may get |
| **Slow start** | speed and acceleration grow over this time after a start |
| **Timing** | everything earlier or later. Bluetooth headphones usually need "later" |
| **Force limit** | only for an OSSM with the HAT |
| **In a pause** | stay there, go out, go to the middle or go in |

You can change all of them while the machine runs. A smaller range or a lower speed counts at once, a larger range comes step by step.

## Keys

`Esc` stops everything at once, in every tab of this browser, also from fullscreen. `X` starts and pauses, `B` is "I'm close", `T` is faster and `Shift+T` slower. `X`, `B` and `T` work only while a machine is connected, and you can switch them off.

## Phone as remote control

1. In the browser with the machine: *Stroker → Phone → Allow it in this browser*.
2. On the phone open *Stroker → Phone* in the same Stash and press *Control*.

The two connect directly and react within a few hundredths of a second. If your network does not allow that, the commands go through Stash: Start, Pause, Stop and "I'm close" stay quick, everything else takes up to a second. **Everybody who is logged in to your Stash can control the machine while this is allowed.** When the phone is gone, the machine goes on, unless you choose *Pause when the phone is gone*.

## Safety

- Keep the power switch within reach. A browser can hang, and no program replaces the switch.
- Nothing moves before you press *Start*, except for *Get ready* (the OSSM may measure its travel), *Measure* and *Put on and take off*. Nothing starts again by itself after a stop or a lost connection.
- If the page hangs or the connection breaks, both machines stop after the running stroke.
- After a start or a jump in the video, the machine goes slowly to the right place first.

## Good to know

- The machine belongs to the tab that connected it. Inside this tab you can go anywhere in Stash. A new tab does not have it.
- **Several scripts:** `Video.funscript` is the main script. `Video.hard.funscript` appears as another version on the *Stroker* tab of the scene. `Video.roll.funscript`, `.pitch`, `.twist` and `.vib` are for the other axes.
- The *Stroker* tab also shows how fast the script is compared with your limits, and what the machine makes of the next seconds. You can open a script from your computer there and keep it next to the video. An existing script is never overwritten.
- For the beat, Stash's ffmpeg reads the sound five minutes at a time. That takes a few seconds.
- The plugin changes only its own settings, the custom field `stroker` of scenes where you press *Keep for this scene*, and the script file that you save yourself.

## If something does not work

| | |
|---|---|
| The buttons for Bluetooth and USB are gray | the browser setting is missing: *Stroker → Setup* |
| Firefox refuses USB without asking | its second setting is missing: *Stroker → Setup* |
| The OSSM is not in the list | it talks to one program at a time: close its app or remote. Its menu must be open |
| The OSSM is ready, but stands still | its knob is at zero |
| The OSR2+ cannot be opened | another program has the port, for example MultiFunPlayer |
| "It does not answer" | a wrong port, or a board that is still starting. *Disconnect* and try again |
| It moves too early or too late | the slider *Timing* |
| It moves the wrong way around | *Machines → Turn the direction around* |
