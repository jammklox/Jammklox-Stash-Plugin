# Stash plugin development – lessons learned

Notes from building the plugins in this repo against **Stash v0.32**. Where a note says "verified", it was tested on a real Stash binary. Read this before changing or adding a plugin.

## Plugin system basics

- **The manifest** is `plugins/<id>/<id>.yml`. The folder name is the plugin id, and the Stash package manager unpacks the zip into `<config dir>/plugins/<id>/`.
- **Tasks:**
  - A task entry needs `exec`, `interface: raw` and `tasks[].defaultArgs.mode`.
  - Stash writes `{"server_connection": {...}, "args": {...}}` to stdin.
  - The plugin prints `{"output": ...}` or `{"error": "..."}` on stdout.
  - Progress and log lines go to stderr as `\x01` + level char + `\x02` + message. The level char is `p` for progress (0..1), and `i`, `w` or `e` for info, warning and error.
- **`exec: [python, ...]` works** on Debian and Ubuntu even without a `python` binary, because Stash maps it to `python3` or to the configured Python path (verified). If it fails anyway, set *Settings → System → Python executable path*.
- **Credentials:** `server_connection` contains `SessionCookie` (the cookie name is `session`), `Port` and `Scheme`. In practice the `ApiKey` is not reliably there. To authenticate GraphQL calls, send `Cookie: session=<value>`.
- **Plugin settings** (`settings:` in the yml) only support BOOLEAN, NUMBER and STRING. Read them with `configuration { plugins(include: ["<id>"]) }`. Anything more complex (presets, lists) belongs in the plugin's own SQLite database.
- **Hooks** (`Image.Create.Post` …) fire during scans, but they spawn one process per object. For bulk imports, poll GraphQL by `updated_at` instead.
  - **Hooks of other plugins slow down your own writes.** Stash waits for every `*.Update.Post` hook before it answers a mutation, also inside `bulkImageUpdate`: 60 pictures took 0.03 s without and 6 to 8 s with one Python plugin that has such a hook. So: one mutation per object with everything in it (tags and performers together), at most about 100 objects per request, long jobs in the background with progress, and never let the page wait for a save. `{ plugins { name enabled hooks { hooks } } }` tells who it is.

## Jobs and the queue

- **Stash runs jobs strictly one after another.** A plugin task must never wait for a job queued after it, such as a scan it started itself, because that deadlocks.
  - Pattern: the task starts `metadataScan` and ends. The follow-up work is a second `runPluginTask` queued after the scan.
- **For interactive UI calls use `runPluginOperation`** (a synchronous GraphQL mutation that returns the output). It does not go through the job queue.
  - It also works for a service with the API key: the plugin gets a session cookie of that user (verified v0.32). A call takes about 0.4 s. An `{"error": …}` of the plugin arrives as a normal GraphQL error.
  - That is the way to **write a file next to a video** from a service that may only write into its own folder: Stash has the rights, and the path comes from Stash. Pass the scene's id, never a path.
  - `server_connection.Host` is the address Stash listens on. If it is not `0.0.0.0`, `127.0.0.1` may not answer.
  - It may take long: an answer after 84 s still arrived, in a service and in the page (verified, CWG). So a service can also reach something through Stash that listens only inside Stash's container, such as a language model on `127.0.0.1`. Let the plugin check the address and allow only the few paths it needs.
- **Each task or operation starts a new process.** Never load heavy things like ML models per call, since that costs seconds. Heavy or long-running work goes into a separate service. Beta Safe's helper is the example.
- **Stopping a raw-interface task in Stash kills its process without a signal** (no SIGTERM handler runs, verified in v0.32). Work a task delegated to a service must therefore be cancelled by the service: the task pings every 2 s, and the service stops the work when the pings stop for ~15 s (Beta Safe batches).
- **Stash merges identical files into one item with several files** (same checksum). Code that goes by file path, e.g. folder-based imports, has to look at every entry of `visual_files` / `files`, not only the first.

- **The yml is read once**, when Stash starts or on `mutation { reloadPlugins }` (an update through the package manager does that itself). JS and CSS files are read on every page load. So a new entry under `ui: javascript:` needs a reload, a change in a file that is already listed does not.
- **All files under `ui: javascript:` arrive as one script**, joined in the order of the yml (verified). A second file can therefore define something the next one uses.

## Finding things: filters and saved filters (verified v0.32)

- **Saved filters are stored in the form of the page, not of the server.** `findSavedFilters { id mode name find_filter object_filter }` returns for example `{"tags": {"modifier": "INCLUDES", "value": {"items": [{"id": "5", "label": "Beach"}], "excluded": [], "depth": 0}}}`, booleans as `"true"`, and words from the page (`"1080p"`, `"Transgender Female"`). The server wants `{"tags": {"modifier": "INCLUDES", "value": ["5"], "depth": 0}}`, `true`, `FULL_HD`, `TRANSGENDER_FEMALE`.
  - What each condition becomes is in `ui/v2.5/src/models/list-filter/criteria`. Tag Review's `filters.py` is a Python version of it.
  - Read the types of the conditions by introspection (`__type(name: "ImageFilterType")`). Some look the same but are not, for example `IntCriterionInput` and `HierarchicalCountInput`.
  - Old filters contain old forms: a rating as plain stars, `movies` instead of `groups`.
  - The filters a page starts with are in `configuration { ui }` under `defaultFilters.<view>`.
- **`per_page: -1` gets slow with the square of the result.** All ids of 177,000 pictures took 9.3 s in one go, but 1.7 s in pages of 10,000 sorted by `id`, three at a time.
  - Sorted lists are different: Stash sorts everything again for every page. 237,000 pictures by `path` took 23 s in pages of 10,000, 8 s in pages of 60,000 (three at a time); by `title` 14 s and 6 s.
- **`findImages(image_ids: [])` and `findScenes(scene_ids: [])` mean "no restriction"**, not "nothing". With ids, the filter and the page are ignored, the order of the ids is kept, and one id that does not exist makes the whole query fail.
- **`performers_filter` inside an image filter finds nothing with some conditions**, for example `birth_year`, although the same condition works in `findPerformers`. Ask for the performers first, then for `performers: {modifier: INCLUDES, value: […ids]}`.

- **`mutation { querySQL(sql, args) { columns rows } }`** runs SQL in Stash's own database, also for a script in the page (verified). With it a plugin can answer questions that the API has no filter for, without a service.
  - Stash's own additions work in it: `COLLATE NATURAL_CI`, `regexp`, `basename`, `phash_distance`, and also `json_each(?)` for long lists of ids (48,000 ids: 0.04 s).
  - It uses Stash's only writing connection, also for a `SELECT`. So keep it short: while it runs, nothing can be saved. The other way round, saves in the background did not slow it down noticeably.
  - `execSQL` next to it can change anything. Never put text from a filter or an address into the SQL.
  - An error message repeats the whole SQL and all arguments first. The reason is at the end.
- **`INCLUDES` on a text means "one of these words"** (verified): `path INCLUDES "Clip number"` also finds "Upright phone clip.mp4".
- **`NATURAL_CI` never says "equal"**, not even for two equal names. So a second sort column after it has no effect, and items with equal titles can change places between two pages. That is Stash's own behaviour.
- **`NOT: {…}` around a filter is not simply the rest:** items with an empty field are in neither of the two.
- **`is_missing: "galleries"`** finds pictures without a gallery, `has_markers: "true"` scenes with markers (a string, not a boolean).

## Images, galleries and deleting (verified v0.32)

- **Folder- and zip-based galleries can't be changed.** `imageUpdate(gallery_ids: …)` fails for the whole mutation with "cannot change contents of folder-based gallery". Only add images to galleries that have neither `folder` nor `files`.
- **`imagesDestroy(delete_file: true)` never deletes files inside zip archives.** The image is gone from Stash, but the zip stays as it is. A normal rescan skips the unchanged zip, so the image only comes back once the zip changes.
- **One deleted id makes `findScenes(ids: …)` fail as a whole** ("scene with id 1 not found"), so nothing comes back for the others either. Search for it by halves, or ask for each one alone.
- **Without `delete_file`, removed images come back with the next scan.** The file is still in the library.
- **`findImages(ids: […])` fails completely if one of the images no longer exists** ("image with id 61 not found", `data: null`). `findImage(id)` answers `null` instead, so several of them with aliases in one query are the way around it (verified).
- **Thumbnails can be empty files.** Stash then answers `/image/{id}/thumbnail` with 200, `image/jpeg` and 0 bytes, although the original is fine (seen on 0.2 % of a big library). Code that reads thumbnails needs the original as a fallback, in the page through `img.onerror`. Stash makes a new thumbnail once the empty file is deleted.
- **`bulkImageUpdate` / `bulkSceneUpdate` with `tag_ids: {ids, mode: ADD | REMOVE}`** changes tags without reading them first, so nobody else's change gets lost. The same works for `performer_ids` (verified).
- **Image phashes** (Generate → "Image perceptual hashes", since v0.31) are fingerprints of type `phash` on the `ImageFile`: `fingerprint(type: "phash")` returns 16 hex digits.
  - They are `goimagehash.PerceptionHash` values, so the Hamming distance works as it does for scenes.
  - `VideoFile`s of image clips carry *video* phashes, which can't be compared with image phashes.
  - The generate task's `GenerateMetadataInput.imagePhashes` only fills in missing hashes unless `overwrite` is set.
- **`runPluginTask(plugin_id, task_name, args_map)`** applies the task's `defaultArgs` and merges `args_map` over them. The returned job id can be followed with `findJob(input: {id})` (`READY` while it waits in the queue).

- **`performerUpdate(input: {id, image: null})`** takes the picture away again. `image` also accepts a `data:image/jpeg;base64,…` address.

## Scenes, markers and video (verified v0.32)

- **Funscripts** (verified): Stash takes `<video name>.funscript` in the same folder. After writing or deleting one, `metadataScan(input: {paths: [<the video>]})` updates `interactive`, and `metadataGenerate(input: {sceneIDs: […], interactiveHeatmapsSpeeds: true, overwrite: true})` draws the heatmap again. Without `overwrite` the old one stays.
- **Markers:** `sceneMarkerCreate(input: {title!, seconds!, end_seconds, scene_id!, primary_tag_id!, tag_ids})`. The title may be empty, the page then shows the tag. Stash also accepts a marker behind the end of the video, so check that yourself.
- **The small preview clips of new markers** only appear after *Generate → Marker Previews*.
- **What a browser can play** is in `findScene { sceneStreams { url mime_type label } }`. *Direct stream* is the file itself. It is missing if a browser cannot play the sound of the file. All others are converted while you watch.
- **Converted streams start at 0.** To seek, load `/scene/{id}/stream.mp4?start=<seconds>` again and add this offset to `currentTime` yourself.
- **Pictures for the timeline:** `/scene/{id}/vtt/thumbs` lists lines like `name#xywh=x,y,w,h`, and `/scene/{id}/vtt/sprite` is the picture they are cut from. The name in the list is not an address you can use.
- **Without a file hash all scenes share one sprite.** This happens in a test Stash if the scan was made without hashes.

## UI plugins (`window.PluginApi`, React 18)

- **Stash's UI language** is in `configuration { interface { language } }` (e.g. `de-DE`, `en-GB`), readable both from the browser and from a Python plugin through GraphQL (verified). Use it to translate a plugin instead of a plugin setting of its own.
- **Plain JS with no build step works fine.** Use `PluginApi.React.createElement`, or build DOM inside a `useRef` container as both plugins here do.
- **Routes:** register them with `PluginApi.register.route("/my-route", Page)`.
  - Do not use the `/plugin/...` prefix. Stash's plugin asset handler owns it, so a page reload gives a 404 (verified).
  - Use `/erome-nudostar` or `/beta-safe` style paths instead.
- **Navbar:**
  - `patch.before("MainNavBar.MenuItems", props => [newProps])` adds a menu entry.
  - `patch.before("MainNavBar.UtilityItems", …)` adds to the right-hand icon area. Stash renders that area twice (bar and phone menu) and hides one copy through `.nav-utility`, so never put Bootstrap's `d-*` classes (`!important`) on such an item.
- **Own settings UI:** `patch.instead("PluginSettings", …)` can add anything to a plugin's block under *Settings → Plugins* (check `props.pluginID`). The tabs on the left of the settings page are fixed.
- **Pictures of performers without a picture** are an SVG silhouette (`image/svg+xml`), which PIL and OpenCV cannot read.
  - Keep a DOM fallback in case a patch name disappears in a future version.
- **Own filter in the sidebar of a list** (verified, color filter of Tag Review):
  - `patch.before("FilteredImageList.SidebarSections", …)` and `FilteredSceneList.SidebarSections` add a section, also on the pages of performers, studios and tags. The container gets only `children`: take `filter`, `setFilter` and `filterHook` from the props of one of Stash's sections.
  - Stash's server only knows its own conditions. A `custom_fields` condition (`filter.makeCriterion("custom_fields")`, `filter.replaceCriteria(…)`) with a name of your own survives in the address, the labels and saved filters. A wrapper around `window.fetch` can then answer the lists that contain it.
  - Changing a filter replaces the entry in the browser's history, so "back" leaves the list instead of undoing the filter.
  - Do not answer with HTTP 401 on your own: Stash's page then goes to `/login`, which sends a logged-in user straight back, for ever.
- **Own entry in the "…" menu of the scene list** (verified): the menu itself cannot be patched. `patch.after("SceneList")` knows `selectedIds`, and a React portal puts the entry into `.scene-list-operations-dropdown`. That menu hangs on `document.body` and is replaced by a new one when the first item is selected, so watch the body with a `MutationObserver`. `document.body.click()` closes it.
- **Own tab on the page of a scene** (verified): `patch.before("ScenePage.Tabs")` adds a `Nav.Link`, `patch.before("ScenePage.TabContent")` a `Tab.Pane` with the same `eventKey` (both from `PluginApi.libraries.Bootstrap`). The second one also gets `scene` and `setTimestamp`, which moves the player.
- **Own button for a picture** (verified, CWG): the page of a picture cannot be patched, but `patch.after("ImageDetailPanel", …)` is drawn on it and knows `props.image`. From there a React portal puts the button into `.image-toolbar .image-toolbar-group`. On the cards `patch.after("ImageCard.Overlays", …)` does it. In `patch.after`, what was drawn so far is the **last** argument: `arguments[arguments.length - 1]`.
- **`patch.instead(name, fn)`:**
  - `fn` receives the original render arguments, with `next` as the **last** argument. Use `args.pop()`.
  - Render the original as its **own component**, e.g. `e(Player, {next, args})` where `Player = p => p.next.apply(null, p.args)`.
  - Calling `next()` inline inside your own component mixes its hooks with yours. React then crashes ("Something went wrong") as soon as you switch between your UI and the original (verified, ScenePlayer).
- **Prefix every CSS class of your own.** Stash loads Bootstrap, so a class called `col`, `row` or `card` silently gets Bootstrap's widths and margins (verified, Tag Review).
- **A plugin page may talk to its own service on another port** (verified, Tag Review):
  - Allow the address in the yml: `ui: csp: connect-src: [http://*:9996, https://*:9996]`. For pictures nothing is needed, Stash already sends `img-src data: *`.
  - `fetch(…, {credentials: "include"})` sends Stash's `session` cookie along, because cookies don't care about the port. The service forwards it to `/graphql` to check the login, so it needs no login of its own.
  - The service has to answer with CORS headers for exactly this origin (`Access-Control-Allow-Credentials: true` doesn't work with `*`). Accept only the same host name, and only `application/json` in POSTs, so that other websites can't trigger anything.
  - Refuse public addresses (also in `X-Forwarded-For`) while Stash has no login. Stash does that itself, but to Stash every request of the service looks local.
- **Two filter changes at once can end in an endless loop** (verified v0.32). Stash writes the filter into the address and reads it from there again, and it always writes it twice, because it compares `c=…` with `?c=…`. If a second `setFilter` arrives in between, the list jumps back and forth between both filters for ever. On a slow computer some quick clicks are enough. So send the next change only when the `filter` you get has the last one in it.
- **A condition that only your plugin understands also reaches other requests.** The sections of the sidebar ask for "performers with pictures like this" (`performer_filter: {images_filter: …}`). Take your condition out there, or these sections are empty.
- **All plugin scripts are loaded before the page is drawn.** A `patch.before("App", …)` therefore runs after every other plugin, for example to be the last one that takes over `window.fetch`.
- **No iframes in Stash's own pages:** the content security policy has `child-src 'none'`.
  - **A page among the plugin's assets can have them** (verified, Remote Control). `/plugin/<id>/assets/page.html` comes without any policy. Stash runs inside a frame there, and as both have the same address, the outer page can read and operate everything in it.
  - That is the way to keep something while the pages change: a connection, full screen, or the permission to play sound. One real click on the outer page allows sound in the frame for good (verified in Firefox and Chromium).
- **Files among the assets are kept by the browser.** They come with a date, but without `Cache-Control`, so a browser uses them for some time without asking, longer the older they are. The scripts and styles of the yml are asked for every time (`no-cache`). After an update, a page of your own should compare its version with `plugins { id version }`, fetch its files with `cache: "reload"` and start again, only once.
- **Stash's queue** (verified v0.32): `/scenes/5?qs=5&qs=8&qs=2&autoplay=true&continue=true` is a list. `patch.before("ScenePage", …)` sees the props of the page, with `queueScenes`, `onQueueNext`, `onQueueMoreScenes`, `continuePlaylist` and `setContinuePlaylist`. If you replace the address (`history.replace`) with another list for the same scene, the queue changes and the video plays on.
- **Stash's image viewer from everywhere:** `PluginApi.hooks.useLightbox()` in a component that is always there (an entry in the menu) returns a function that opens it with any pictures. `pageCallback` loads the next page.
- **After `click()` from a script the browser still refuses sound.** `play()` fails with `NotAllowedError`. Mute the video, play it, and bring the sound back with the next real click (`event.isTrusted`).
- **Listening to the requests of another page:** wrap its `fetch`. Do not use `response.clone()`: if the page cancels the request after it has its answer, the copy ends with it. Read the answer yourself and pass on a new `Response`.
- **On phones (up to 576 px) Stash's menu bar is at the bottom.** It is `position: fixed`, and the body gets `padding-bottom` instead of `padding-top`. Everything of yours that sticks to the lower edge disappears behind it. Read the padding of `body` instead of assuming a number, also after a resize.
- **The window scrolls, not your container.** Stash's pages have no scrolling area of their own.
- **Open an overlay on `click`, not on `pointerup`.** On a phone the browser sends its `click` after that, and it hits whatever is there by then: your new overlay, which closes again at once.
- **Swiping with pointer events:** call `setPointerCapture` only after the finger has moved a few pixels. A captured pointer sends its `click` to the capturing element, and buttons inside it stop working. Also set `touch-action: none`, and treat `pointercancel` as "nothing happened".
- **All icons of Font Awesome** (the free solid ones) are in `PluginApi.libraries.FontAwesomeSolid`, so a plugin needs no pictures of its own.
- **Pictures from a POST:** `URL.createObjectURL` does not work, because Stash's policy allows `data:` and every address, but no `blob:`. Draw the answer into a canvas with `createImageBitmap(await response.blob())` (verified, CWG).
- **With films it is the other way round:** `media-src blob: 'self'` refuses a film from your service on another port. Fetch it and give the `<video>` a `URL.createObjectURL(blob)` (verified, CWG).
- **A dialog of your own has to take the focus.** Otherwise it stays on the button that opened it, and the space bar presses that button again behind the dialog. Give the focus back when it closes.
- **A double click runs an async handler twice**, and a key that is held down sends the same event again and again (`event.repeat`). In CWG both could store things twice. Let the second call wait for the first, and lock the tools meanwhile. To test it, replace `window.fetch` in the page and hold the answers back for a second.
- **Keep nothing on objects that a refresh replaces.** A page that asks for its state every few seconds gets new objects each time. A frame or a picture that hangs on the old ones is never drawn again. Use a map with the key instead.
- **There is no patchable `Lightbox` component.** Covering every image surface by patching is whack-a-mole. Beta Safe solves this with a proxy instead.
- **Stash builds absolute media URLs from the request's `Host` header**, e.g. `paths.thumbnail = http://<host>/image/1/thumbnail?t=…`. A proxy must forward `Host` unchanged, and then all media URLs come back through the proxy (verified).
- **A fresh Stash install shows a "Release Notes" modal** on the first page load. UI tests have to close it, or set `configureUISetting(key: "lastNoteSeen", value: 99999999)` before.
- **The player:** `document.getElementById("VideoJsPlayer").player` is the video.js object. `patch.after("ScenePlayer", …)` is a good place to notice that a scene opens or closes. An element of your own that has to stay visible in fullscreen must move into `document.fullscreenElement`. There video.js restyles every `button`, so give yours at least two classes in the selector. `currentTime()` is refreshed only every 33 to 40 ms in Firefox, and in between it is old.
- **Something that has to survive page changes** (a panel, a connection) does not belong into a route. Make a `div` on `document.body` and draw into it with `PluginApi.ReactDOMClient.createRoot`.
- **Leaving the page of a scene quickly throws errors in Stash's own player** (`Cannot read properties of null`, `CustomElementRegistry`, v0.32). They also appear without any plugin.
- **Custom fields of a scene** can be changed one by one: `sceneUpdate(input: {id, custom_fields: {partial: {name: "…"}}})` or `{remove: ["name"]}`. `configurePlugin`, however, replaces all settings of a plugin, so read them first and change only your part.

## Two browsers that talk to each other through Stash (verified v0.32)

- **`loggingSubscribe` sends log lines of all levels**, also trace lines that the log file never gets. If nothing was sent in the last second it is immediate (50 ms), otherwise the lines are collected for up to a second.
- **`jobsSubscribe` never waits.** `runPluginTask(plugin_id, description: "…")` announces a new task with this text within 50 ms, even if the task itself has to wait behind a scan (then take it back with `stopJob`). Good for the few messages that are urgent, because every task starts the plugin once.
- **A harmless query can carry a message:** its variables appear in the trace line of the SQL command, for example `findSceneByHash(input: {checksum: "…"})`. 3,000 characters pass. Starting a plugin operation for this is slower (0.3 to 1 s).
- **WebRTC works on plain http pages** in Firefox and Chromium, and the log is enough for exchanging offer and answer. Browsers hide the local address behind a name (`….local`), so it works only inside one network segment.
- Text from people who are not logged in can end up in a log, too. Accept only messages with a secret in them.
- **The names of tasks are enough for everything** if the plugin has `interface: js` and its task does nothing (Remote Control). No program is started, Stash runs such a task in 3 ms. From one browser to the other it takes 10 to 30 ms, also while a long task is running.
  - Take back only tasks that still wait. `stopJob` on one that runs writes an error into Stash's log. `jobsSubscribe` tells when it starts (`UPDATE`), but leaves events out when there are many, so ask `jobQueue { id status }` before.
  - Every finished task shows a desktop notification if Stash runs as a desktop program and notifications are on. In Docker, as a service or without a screen there are none.
- **The WebSocket also takes mutations:** `{"id": "x", "type": "subscribe", "payload": {"query": "mutation …"}}` on the connection of the subscription. It is faster than a request (2 instead of 4 ms) and does not wait when the browser holds requests back. The answer has its own `id`, followed by `complete`, which does not mean the end of the subscription.
- **A phone that was asleep has a dead connection that looks alive.** When the page becomes visible again, send yourself a message, and connect anew if it does not come back within a second.

## Bluetooth, USB and other things that need https

- `navigator.bluetooth`, `navigator.serial`, `navigator.clipboard` and wake lock are missing on plain http pages. For one address this can be allowed (verified with Firefox 162, Chromium 159):
  - Chromium: `chrome://flags/#unsafely-treat-insecure-origin-as-secure`, with protocol and port. For tests there is the switch of the same name.
  - Firefox: `about:config` → `dom.securecontext.allowlist`, only the host. The entry has to be created as a string. Firefox has Web Serial, but no Bluetooth.
  - Web Serial in Firefox also needs `dom.webserial.gated` on `false`. Otherwise it wants to install a "site permission" first, and refuses that without https and at IP addresses, at once and without a word (`NotFoundError` after 16 ms).
- `localhost` is always allowed, so a test at `localhost` does not show this problem. Give the test Stash a name: `--host-resolver-rules=MAP stash.test [::1]` or Firefox's `network.dns.localDomains`.
- **Devices for tests:** Chrome's DevTools have `BluetoothEmulation`, but only on the target of the browser itself (`/json/version`), and `DeviceAccess` for its list of devices. A characteristic with notifications needs the descriptor 2902. Firefox has `dom.webserial.testing.enabled`.
- **Real windows without disturbing anybody** (Windows): a browser without a window refuses fullscreen and shows none of its own questions. `CreateDesktopW` makes a second, invisible desktop, and `CreateProcessW` with `lpDesktop` starts a browser there. `PrintWindow` takes pictures of it, and `PostMessageW` (after `SetThreadDesktop`) sends real clicks and keys. Firefox needs one such click before it has the focus.
- **`Esc` in fullscreen never reaches the page.** The browser keeps it, and the page only sees `fullscreenchange` (verified in Opera, Edge and Firefox).
- Timers in a hidden tab run once a second. A timer in a worker does not have this problem.

## HTTP, auth and media routes

- **Media routes in v0.32:**
  - `/image/{id}/{thumbnail|image|preview}`
  - `/scene/{id}/{screenshot|preview|webp|stream*|vtt/sprite|vtt/thumbs|caption}`, plus `/scene/{hash}_sprite.jpg`
  - `/scene/{id}/scene_marker/{mid}/{stream|preview|screenshot}`
  - `/performer/{id}/image`, `/gallery/{id}/{cover|preview/{n}}`, `/group/{id}/{frontimage|backimage}`
  - `?default=true` returns the placeholder image.
- **With a login enabled**, unauthenticated requests get **302 → /login**, not 401. A server-side client must use `allow_redirects=False`, or it ends up decoding the login HTML as an image.
  - **Exception: `POST /graphql` gets `401` with an empty body** (`Www-Authenticate: FormBased`), and Stash does not log the rejected request (verified v0.32). A plugin UI page that is left open until the session expires then fails with `JSON.parse: unexpected end of data` unless it checks the status first. Check for 401 before `res.json()` and send the user to `/login?returnURL=<path>`.
  - To test session expiry, set `max_session_age: 20` (seconds) in the test Stash's `config.yml`. Deleting the cookie in the browser is not a reliable test, because Stash may set a fresh one.
- **The API key** lives in `config.yml` as `api_key:`. Send it as the `ApiKey` header. It appears when the user generates one under *Settings → Security*, so re-read it on 401/302.
- **Never cache "request without credentials is OK".** It is only true while Stash has no login, and the user can turn one on at any time. Re-check every few seconds, because a stale cache was a real security bug here.
- **Proxying:**
  - Stash's GraphQL websocket (subscriptions) must be forwarded with the `Sec-WebSocket-Protocol` header (`graphql-transport-ws`).
  - Video uses Range requests (206). A plain streaming proxy handles both fine.
- **Cookies are per host, not per port.** A cookie set on `:9998` is also sent to `:9999`. That is useful for a global on/off cookie.
- **For programs that cannot log in** (a wallpaper app, a widget) an address with a long random word is enough, if it gives out only one finished thing, works only in the own network, is off by default and can be renewed. Say in the page that everybody who knows it gets in, also past Beta Safe (CWG).

## External downloads

- **GitHub release assets of NudeNet now redirect to a login page** (HTTP 302 to `github.com/login`).
  - Always validate a download: check the size, and that it doesn't start with `<`.
  - The 320n model is bundled in the PyPI wheel `nudenet==3.4.2`. Fetch it with `pip download --no-deps` and unzip.

## Linux server specifics

- **Debian/Ubuntu ship Python without `ensurepip`.** `python3 -m venv` needs the `python3-venv` package, so a one-time root step is unavoidable. Do everything else as the Stash user.
- **systemd:** `PartOf=stash.service` plus `WantedBy=stash.service` (and `After=`) makes a helper start and stop with Stash. `Restart=always` brings it back after it exits itself, which is how the self-restart after a plugin update works (verified).
- **Keep a helper's venv owned by the service user**, so it can `pip install` changed requirements itself. Beta Safe's `run.sh` compares a sha of `requirements.txt` for this.
- **Finding Stash from the host:** with Stash in Docker, `localhost:9999` may be closed on the host. `GET /healthz` answers without a login, so a setup script can try `127.0.0.1` and every address of `hostname -I` (verified).
- **A locked-down unit** (`ProtectSystem=strict`, `ProtectHome=read-only`, `ReadWritePaths=<data folder>`) needs `XDG_CACHE_HOME` inside the data folder, or libraries that keep a cache in the home folder fail.
- **Old graphics cards can run ONNX models:** `onnxruntime-ep-webgpu` works over Vulkan, also on cards that CUDA and ROCm don't support. A card from 2015 was 4 to 5 times as fast as a 4-core processor, with the same results (verified).
  - The service user needs the groups `render` and `video`.
  - It also offers the software renderer as an "adapter", which is 30 times slower than the processor. Measure each adapter before using it.
  - Run the model in a process of its own: a driver crash takes the process with it.
  - Compare every new model with the processor before you trust the card. In 0.6.0 of the package a variable of the attention shader is not reset between two blocks of keys, so a little of one block gets into the next. Seen with Mesa's Vulkan for processors; for a 12-layer ViT it was harmless (correlation with the processor 0.99999).
  - Mesa's Vulkan for processors (`mesa-vulkan-drivers`, lavapipe) shows without a graphics card whether every operation exists, whether the result is right and how much memory it takes (the card's memory is the process's there). It says nothing about speed.
- **A copy of Stash's data in your service has a race.** The service asks Stash for changes, the user saves something, and then the older answer arrives and overwrites the newer state. Remember when you wrote each item, and ignore answers that were asked for before that.
- **A long calculation in numpy blocks other threads** when it consists of many small steps. Give it an executor with one thread of its own, and hand over the finished result under a lock. If it takes minutes, like writing a film, use a process of its own with `nice`: in a thread it made everything else 3 to 10 times slower, in a process nothing was noticeable (CWG).
- **Millions of rows from SQLite into numpy:** `SELECT a, count(*), group_concat(b) … GROUP BY a` and `numpy.fromstring(text, sep=",")` took less than half the time of `fetchmany`, and the other threads go on meanwhile.
- **MP4 files without FFmpeg on the machine:** the Python package `av` brings its own, so an update of the plugin needs no root.
- **Keep data outside the plugin folder**, because plugin updates replace that folder. Use `/var/lib/<name>` or `<config dir>/plugin_data/<id>`.
- **Reading the SQLite database of another service:** `file:<path>?mode=ro` is enough while that service runs. If nobody has the file open (no `-wal` next to it) and you may not write into the folder, SQLite cannot open a WAL database, unless you add `immutable=1`. Close it again at once, and treat every error as "not known".
- **A list of exceptions that is read again has a gap.** "Clear the error, read the list, set the error" allows everything for a moment, at every sync. Keep the old state until the new one is complete, and only a worse one counts at once (found in CWG by a test that asked during the sync).
- **"Running" in a database survives a restart, the job does not.** Turn such states into an error at the start.
- **Never use `preexec_fn` in a service with threads.** Python then copies the whole process, with the locks its other threads hold at that moment. If the copy needs one of them, it waits forever, and so does the service, which waits for the copy: the port is open, but nothing answers (seen in Tag Review 0.12.0, main thread in `pipe_read`, a child with the same command line and 0 s of processor time). For a lower priority start the program through `nice -n 10`.
- **A loop in the background needs a `try` around every step.** An error ends an asyncio task without a word. The service goes on answering, but never looks at Stash again.
- **SQLite's `LIKE` and `lower()` ignore capitals only from A to Z.** "über" does not find "Über", and a `%` typed by the user finds everything. Register a function with Python's `casefold()` and search with `instr()`.
- **Models from Hugging Face:** take the address with the commit (`/resolve/<commit>/model.onnx`) and check size and SHA-256. Otherwise the file can change below you.

## Testing (with a throwaway Stash, your real one stays untouched)

- **A test Stash** on any Linux machine, VM or WSL on Windows:
  - Download the `stash-linux` binary of the same version your real Stash runs and write a minimal `config.yml`: `stash: [{path}]`, `database`, `generated`, `cache`, `blobs_path`, `plugins_path`, `host`, `port`. Pre-create `generated/{vtt,screenshots,tmp}`, or sprite and preview generation fails.
  - If the test machine has systemd (WSL Ubuntu does too), run Stash as a `stash.service` there to test units for real.
  - Symlink the repo plugin folder into `plugins_path` for live edits.
  - Install `ffmpeg` and `sqlite3` with your package manager (e.g. `apt`).
- **WSL only: the VM shuts down when idle.** Keep it alive with a background `wsl.exe -d Ubuntu -- sleep 14400`.
- **Git Bash quirks (Windows):**
  - It rewrites `/var/...` arguments into Windows paths. Prefix with `MSYS_NO_PATHCONV=1`, or put the commands into a script file.
  - Strip `\r` from scripts written on Windows (`tr -d '\r'`).
- **GraphQL test helpers:**
  - `metadataScan(input:{scanGenerateCovers:true, scanGenerateThumbnails:true, …})`
  - `configureGeneral(input:{username, password})` enables a login.
  - `generateAPIKey(input:{})`
  - `installPackages(type: Plugin, packages:[{id, sourceURL}])` installs from a locally served `index.yml`. Serve it with `python3 -m http.server`.
- **UI tests:**
  - Run headless Edge with `--remote-debugging-port` and drive it over CDP with `websocket-client` from a Python venv.
  - On Windows without Python or Node, a small PowerShell script with `System.Net.WebSockets.ClientWebSocket` works as the CDP driver (steps as JSON: go, js, shot). Windows PowerShell 5.1 reads such JSON files as ANSI, so keep them ASCII (`←` instead of `←`).
    - PowerShell variables are case-insensitive: a `$plan` variable must not be called `$steps` when the script has a `[string]$Steps` parameter, or the array is silently turned into a string.
    - To see a page with plentiful data, replace `window.fetch` with `Page.addScriptToEvaluateOnNewDocument` and answer some calls with invented numbers.
    - Edge restores the tabs of the last run when it was killed. They go on running in the background and write into the same `localStorage` as your test. Close all other tabs first (`/json` lists them, `/json/close/<id>` closes one).
    - **Firefox** works the same way over WebDriver BiDi: start it with `--remote-debugging-port` and connect to `/session`. `script.addPreloadScript` also runs on the empty first page, where `sessionStorage` throws. `input.performActions` with `pointerType: "touch"` gives real fingers.
    - `userGesture: true` (or `userActivation`) in an evaluated script counts as a click. It hides every problem with sound and full screen, so leave it out and click with `Input.dispatchMouseEvent`.
    - Headless Opera goes to full screen, headless Edge and Firefox refuse.
    - `Emulation.setDeviceMetricsOverride` with `mobile: true` and `Input.dispatchTouchEvent` test swiping and pinching. In our tests such a tap created no `click`, so send that separately.
    - Set the viewport with `Emulation.setDeviceMetricsOverride`. Headless Edge otherwise renders a narrow mobile layout.
    - Windows reaches a WSL Stash at `localhost` (verified) or through the WSL IP (`hostname -I`), but not always at `127.0.0.1`.
  - Playwright's Chromium in WSL needs `libatomic1`, `libnspr4`, `libnss3` and others. Without sudo: `apt-get download` them, `dpkg -x` into a folder, and point `LD_LIBRARY_PATH` there. Windows Edge over CDP avoids that.
  - Set the cookies with `Network.setCookie`, collect `Runtime.exceptionThrown`, and take screenshots.
  - Kill Edge with `taskkill /T` (plain `terminate()` leaves child processes behind).
  - JS syntax check without Node: `esprima` (pip) in a Python venv parses the UI files.
- **aiohttp:** `web.Application(client_max_size=0)` (unlimited, for a proxy) is taken literally by `BodyPartReader.read()` in newer versions ("Maximum request body size 0 exceeded"). Read uploads with `read_chunk()` and enforce your own limit.
- **Test images:** the public-domain astronaut photo from scikit-image (`v0.22.0/skimage/data/astronaut.png`) has a clear face. Use a "blur FACE_FEMALE" preset to check censoring without explicit material.
- **Let some tests run at the same time.** The busy computer is a good test by itself. With Remote Control it showed a command that was 0.8 s late, a check for dead connections that was skipped, and a frame that got lost when a page drew itself anew. All three had passed alone many times.
- **Test the built package in a new Stash, too** (`build_site.sh`, a local web server, `installPackages`). A Stash that is used for tests for a long time hides what users see first: the release notes over the page (also after every update, with a single button and without Escape), the introduction of Stash TV, and settings that do not exist yet.
- **Stash remembers where a video was left.** Tests that play the same scenes influence each other: an 8 s long scene can be over at once. `sceneResetActivity(id, reset_resume: true)` before the test helps.
- **Test what must never be shown.** Tag some items with the "leave out" tag, then ask every list and every picture address of the plugin for them, also directly by number. Caches are the usual gap.
- **Rehearse an update with a copy of the real data.** Start the new version on another port, bound to 127.0.0.1, on a copy of the database, and only call functions that read. It showed two things a small test library had not: right after the start, the inbox counted all 260,000 old items as new, and a request that came in while the scanner was being put away got lost, because that takes much longer with a large library. Delete the copy afterwards.
- **Random input finds what nobody thinks of.** Some thousand random choices against the real service, with a seed so that a failure can be repeated, found a crash with a text of asterisks, letters below one pixel and rounding errors in CWG, after all hand-made tests had passed.
- **Test the way there and back.** A check that lets only known fields through drops a new one without a word. In CWG every saved design lost the numbers it was made from, and "Variations" refused all of them. Compare what was saved with what comes back.
- **Test with as much as the user has.** With 448 pictures every mosaic after the first was quick. With 200,000 each would have read thousands of pictures again.
- **Measure a model with many random inputs** instead of looking at three pictures. The score MobileSAM gives its own answers was misleading in every third case, and three good examples had hidden that.
- **Clean up afterwards:** units, `/var/lib/<name>`, the test folder.
  - `pkill -f "<pattern>"` inside `wsl.exe -- bash -c '…'` also matches that bash (its command line contains the pattern) and kills it, so later commands in the same string never run. Stop the process in its own call, or use `pkill -f "^./stash"`.

## Repo and release workflow

- **One repo, one plugin source:**
  - `build_site.sh` zips every `plugins/*/` folder and writes `index.yml`, following `stashapp/plugins-repo-template`.
  - The GitHub Action deploys it to Pages on every push to `main` that touches `plugins/**`.
- **The index version is `<yml version>-<last commit hash of that folder>`.** Bump `version:` in the yml for every user-visible change.
