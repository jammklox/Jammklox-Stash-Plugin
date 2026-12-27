# Stash AI (local)

Suggests **tags** and **markers** for a scene. It looks at the scene's sprites (the preview pictures Stash already generated), so no video has to be decoded.

This is a fork of [Stash AI](https://discourse.stashapp.cc/t/stash-ai/1392) from stashapp/CommunityScripts. The original sends the sprites to a public server. Here a small **model server in your own network** does the work, on the CPU. Nothing leaves your network.

The model knows 28 classes, mostly positions and acts. It only makes suggestions: you pick what is added.

## Installation

1. **Model server** (once, on the Docker host). Building downloads the model (335 MB) and checks its hash:
   ```
   cd <stash config>/plugins/stashai-local/server
   docker build -t stashtag-local .
   docker run -d --name stashtag --restart unless-stopped -p 7860:7860 \
     --cpus 3 --memory 2g --read-only --tmpfs /tmp --cap-drop ALL stashtag-local
   ```
   The server has no login. Publish the port only in your own network, e.g. `-p <LAN address>:7860:7860`.
2. **Plugin:** source `https://jammklox.github.io/Jammklox-Stash-Plugin/main/index.yml` → **Stash AI (local)**. It needs *CommunityScriptsUILibrary* from the Community source.
3. **Disable the original** "Stash AI", otherwise both add their buttons.
4. Generate sprites (*Settings → Tasks → Generate → Scrubber sprites*). The two buttons (tags and markers) are in the toolbar of the scene page.

The browser talks to `http://<address you opened Stash with>:7860`. Open Stash with `http://`, browsers block such a request from an `https://` page.

If you use [Beta Safe](../beta-safe/README.md), turn it off before you ask for suggestions: the model would only see the censored sprites.

## Differences to the original

- `stashai-local.js`: the server address and the request function, marked with "Changed from the original".
- `server/server.py` is written from scratch, without Gradio. It works in batches of 8 pictures, so memory use stays constant. It also uses the first column of the sprite, which the original server skips.

## Licence

The plugin code comes from stashapp/CommunityScripts and is under **AGPL-3.0** ([LICENSE](LICENSE)). The author of the model (`cc1234/stashtag_onnx` on Hugging Face) states no licence. It is therefore not part of this repository, only downloaded when you build the image.
