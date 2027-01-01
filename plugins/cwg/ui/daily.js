/* CWG - tab "Every day": a wallpaper that changes by itself. What every screen shows, and how a PC or a phone fetches it. */
window.CwgParts = window.CwgParts || {};
window.CwgParts.daily = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, ME = navigator.userAgent;
  var now = {}, own = {}, frame = {}, cards = null, help = null, sets = [], run = 0, which = "";          // now: what every screen shows; own: whose format is typed in; frame: where it is shown; which: the screen the instructions are for
  var os = kit.store("os") || (/android/i.test(ME) ? "android" : /iphone|ipad/i.test(ME) ? "iphone" : /windows/i.test(ME) ? "windows" : "other");

  function D() { return S.st.settings.daily; }
  function address(s) { return (kit.base() + "/day/" + D().token + "/" + s.key + ".jpg").replace(/'/g, "%27"); }
  async function put(p) { var ok = await kit.set({ daily: Object.assign({}, D(), p) }); if (ok) { draw(); load(); } return ok; }
  function change(s, p) { return put({ screens: D().screens.map(function (x) { return x.key === s.key ? Object.assign({}, x, p) : x; }) }); }
  function rename(s, v) { kit.set({ daily: Object.assign({}, D(), { screens: D().screens.map(function (x) { return x.key === s.key ? Object.assign({}, x, { name: v }) : x; }) }) }).then(drawHelp); }
  /* What is chosen in the tab "Create" right now. */
  function chosen(more) { return Object.assign(kit.parts.create.wish(kit.parts.create.choices()), more); }
  function today() { return T("choice of ", "Auswahl vom ") + new Date().toLocaleDateString(); }

  /* What the screens show. It is made if there is nothing yet; one after the other, because some go with the one before. */
  async function load() {
    var my = ++run, l = D().on ? D().screens : [];
    for (var i = 0; i < l.length; i++) {
      var s = l[i], r = null, err = "";
      try { r = await kit.api("day", { screen: s.key }); } catch (e) { err = e.message; }
      if (my !== run) return;
      if (!r || !now[s.key] || now[s.key].at !== r.at) now[s.key] = { at: r && r.at, recipe: r && r.recipe, error: err };
      paint(s);
    }
  }
  async function another(s) {
    now[s.key] = {}; paint(s);
    try { await kit.api("day", { screen: s.key, again: true }); } catch (e) { kit.oops(e); }
    D().screens.forEach(function (x) { if (x.with === s.key) { now[x.key] = {}; paint(x); } });
    load();
  }
  async function vote(s, v) { var x = now[s.key]; v = x.vote === v ? null : v; try { await kit.api("vote", { recipe: x.recipe, up: v }); x.vote = v; paint(s); } catch (e) { kit.oops(e); } }
  var keep = kit.once(async function (s) { var x = now[s.key]; try { x.saved = (await kit.api("save", { recipe: x.recipe, title: "" })).i; kit.say(T("In the gallery.", "In der Galerie.")); paint(s); } catch (e) { kit.oops(e); } });
  function large(s) {
    var d = kit.dialog(h("div", { class: "cwg-view" }, h("div", { class: "pic" }, h("img", { src: kit.url("today", { screen: s.key, w: 2400, v: now[s.key].at }), alt: "" })), h("div", { class: "cwg-foot" }, h("button", { class: "cwg-b", title: "Esc", onclick: function () { d.close(); } }, "✕"), h("span", { class: "far cwg-dim" }, s.name + " · " + s.w + " × " + s.h))), { cls: "full" });
  }

  // ------------------------------------------------------------ one screen
  function paint(s) {
    var x = now[s.key] || {}, el = frame[s.key];
    if (!el || !el.isConnected) return;
    kit.clear(el);
    el.classList.toggle("wait", !x.recipe && !x.error);
    kit.add(el, x.error ? h("span", { class: "cwg-step cwg-warn" }, x.error) : x.recipe ? h("button", { type: "button", class: "pic", "aria-label": T("Show larger", "Größer zeigen"), onclick: function () { large(s); } }, h("img", { src: kit.url("today", { screen: s.key, w: 900, v: x.at }), alt: "", draggable: "false" })) : h("span", { class: "cwg-step" }, T("is being made …", "wird gemacht …")));
    var b = el.nextSibling;
    kit.clear(b);
    if (!x.recipe && !x.error) return;
    kit.add(b, [h("button", { class: "cwg-b", onclick: function () { another(s); } }, T("Another one", "Ein anderes")), x.recipe && [
      !x.recipe.design && h("button", { class: "cwg-b" + (x.saved ? " on" : ""), disabled: !!x.saved, title: T("Keep in the gallery", "In die Galerie"), onclick: function () { keep(s); } }, kit.icon("Heart", "♥")),
      h("button", { class: "cwg-b" + (x.vote === "like" ? " on" : ""), title: T("More like this", "Mehr davon"), onclick: function () { vote(s, "like"); } }, kit.icon("ThumbsUp", "+")), h("button", { class: "cwg-b" + (x.vote === "dislike" ? " on" : ""), title: T("Less like this", "Weniger davon"), onclick: function () { vote(s, "dislike"); } }, kit.icon("ThumbsDown", "−"))]]);
  }
  function formats(s) {
    var list = kit.parts.create.sizes(), is = s.w + "x" + s.h + (s.n > 1 ? "x" + s.n : "");
    if (!list.some(function (x) { return x[0] === is || Array.isArray(x[1]) && x[1].some(function (y) { return y[0] === is; }); })) list.unshift([is, s.w + " × " + s.h]);
    return h("div", null, kit.select(own[s.key] ? "own" : is, list, function (v) { own[s.key] = v === "own"; if (v === "own") return draw(); var z = kit.parts.create.format({ size: v }); change(s, { w: z[0], h: z[1], n: z[2] }); }, { "class": "cwg-in full" }),
      own[s.key] && h("div", { class: "cwg-row" }, [["w", T("width", "Breite")], ["h", T("height", "Höhe")]].map(function (x) { return h("input", { class: "cwg-in num", type: "number", min: 240, max: 12000, value: s[x[0]], title: x[1], "aria-label": x[1], onchange: function (e) { var p = {}; p[x[0]] = kit.clamp(Math.round(+e.target.value || 0), 240, 12000); change(s, p); } }); })));
  }
  function source(s) {
    var l = S.st.settings.presets || [], is = s.from === "make" ? "make" : s.from === "gallery" ? "gallery" : "s:" + s.series;
    return kit.select(is, [[T("New designs", "Neue Designs"), [["make", s.label || T("any pictures", "beliebige Bilder")], ["now", T("as chosen in Create now", "wie jetzt in Erstellen gewählt")]].concat(l.map(function (x, i) { return ["p:" + i, x[0]]; }))],
      [T("From the gallery", "Aus der Galerie"), [["gallery", T("my favorites", "meine Favoriten")]].concat(sets.map(function (g) { return ["s:" + g.id, (g.kind === "story" ? T("story: ", "Geschichte: ") : "Set: ") + (g.title || "#" + g.id)]; }), s.from === "series" && !sets.some(function (g) { return g.id === s.series; }) ? [[is, T("a set that is gone", "ein Set, das es nicht mehr gibt")]] : [])]], function (v) {
      if (v === "make") change(s, { from: "make" });
      else if (v === "now") change(s, { from: "make", q: chosen(), label: today() });
      else if (v[0] === "p") { var p = l[+v.slice(2)]; change(s, { from: "make", q: kit.parts.create.wish(p[1]), label: p[0] }); }
      else if (v === "gallery") change(s, { from: "gallery" });
      else change(s, { from: "series", series: +v.slice(2) });
    }, { "class": "cwg-in full" });
  }
  function card(s, i) {
    var a = s.w / s.h, before = D().screens.slice(0, i), n = h("input", { class: "cwg-in", value: s.name, maxlength: 40, "aria-label": T("Name", "Name"), onchange: function () { rename(s, n.value); } });
    return h("div", { class: "cwg-card cwg-screen" }, h("div", null, frame[s.key] = h("div", { class: "cwg-tile wait", style: "aspect-ratio:" + a + ";--a:" + a }), h("div", { class: "cwg-row" })), h("div", null,
      h("div", { class: "cwg-row" }, n, h("button", { class: "cwg-b link far", onclick: function () { kit.ask(T("Remove this screen?", "Diesen Bildschirm entfernen?"), T("Its address stops working.", "Seine Adresse funktioniert dann nicht mehr."), T("Remove", "Entfernen"), function () { put({ screens: D().screens.filter(function (x) { return x.key !== s.key; }) }); }, true); } }, T("Remove", "Entfernen"))),
      kit.field(T("Format", "Format"), formats(s)),
      before.length > 0 && kit.field(T("Goes with", "Passt zu"), kit.select(s.with || "", [["", T("nothing, it has its own pictures", "nichts, er hat eigene Bilder")]].concat(before.map(function (x) { return [x.key, x.name + T(" (same pictures and colors)", " (gleiche Bilder und Farben)")]; })), function (v) { change(s, { "with": v }); }, { "class": "cwg-in full" })),
      !s.with && [kit.field(T("What it shows", "Was er zeigt"), source(s)), kit.field(T("A new one", "Ein neues"), kit.select(s.every, kit.named("every", S.lists.every), function (v) { change(s, { every: v }); }))],
      kit.field(T("Address of the picture", "Adresse des Bildes"), h("div", { class: "cwg-row" }, h("code", { class: "cwg-url" }, address(s)), h("button", { class: "cwg-b", onclick: function () { kit.clip(address(s)); } }, T("Copy", "Kopieren"))))));
  }
  function add(kind) {
    var l = D().screens, z = kind === "phone" ? [1080, 2400, 1] : kit.parts.create.format({ size: "this" });
    if (kind === "pc" && z[0] < z[1]) z = [1920, 1080, 1];                                   // the page is open on a phone
    /* On a phone the clock is at the top and the buttons are at the bottom. */
    put({ screens: l.concat([{ name: kind === "phone" ? T("Phone", "Handy") : "PC", key: kind, w: z[0], h: z[1], n: z[2], every: "day", from: "make", label: today(), q: chosen(kind === "phone" ? { reserve: { top: 0.24, bottom: 0.08 } } : null), "with": kind === "phone" && l.length ? l[0].key : "" }]) });
  }

  // ------------------------------------------------------------ how a device gets it
  /* For PowerShell on Windows: a small program that asks once an hour, and a task that starts it. Nothing of it needs an administrator. */
  function script(s) {
    return ["$d = \"$env:LOCALAPPDATA\\CWG\"; mkdir $d -Force | Out-Null", "@'", "$f = \"$env:LOCALAPPDATA\\CWG\\wallpaper.jpg\"; $n = \"$env:LOCALAPPDATA\\CWG\\new.jpg\"",
      "try { Invoke-WebRequest '" + address(s) + "' -OutFile $n -UseBasicParsing -TimeoutSec 300 } catch { exit 1 }",
      "if ((Test-Path $f) -and (Get-FileHash $f).Hash -eq (Get-FileHash $n).Hash) { Remove-Item $n; exit }", "Move-Item $n $f -Force",
      "Set-ItemProperty 'HKCU:\\Control Panel\\Desktop' WallpaperStyle " + (s.n > 1 ? 22 : 10), "Set-ItemProperty 'HKCU:\\Control Panel\\Desktop' TileWallpaper 0",
      "Add-Type 'using System.Runtime.InteropServices; public class Cwg { [DllImport(\"user32.dll\", CharSet = CharSet.Unicode)] public static extern bool SystemParametersInfo(int a, int b, string c, int d); }'",
      "[Cwg]::SystemParametersInfo(20, 0, $f, 3) | Out-Null", "'@ | Set-Content \"$d\\wallpaper.ps1\" -Encoding UTF8",
      "$a = New-ScheduledTaskAction -Execute conhost.exe -Argument \"--headless powershell.exe -NoProfile -ExecutionPolicy Bypass -File `\"$d\\wallpaper.ps1`\"\"",
      "$t = New-ScheduledTaskTrigger -Once -At (Get-Date).Date -RepetitionInterval (New-TimeSpan -Hours 1)", "$o = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries",
      "Register-ScheduledTask 'CWG wallpaper' -Action $a -Trigger $t -Settings $o -Force | Out-Null", "Start-ScheduledTask 'CWG wallpaper'", ""].join("\n");
  }
  function code(text) { return h("div", { class: "cwg-code" }, h("button", { class: "cwg-b main", onclick: function () { kit.clip(text); } }, T("Copy", "Kopieren")), h("pre", null, text)); }
  function steps() { return h("ol", null, [].slice.call(arguments).map(function (x) { return h("li", null, x); })); }
  function link(to, text) { return h("a", { href: to, target: "_blank", rel: "noopener noreferrer" }, text); }
  function drawHelp() {
    if (!help) return;
    var l = D().screens, s = l.find(function (x) { return x.key === which; }) || l.find(function (x) { return os === "android" || os === "iphone" ? x.w < x.h : x.w > x.h; }) || l[0], url;
    kit.clear(help);
    if (!D().on || !s) return;
    url = address(s);
    kit.add(help, h("div", { class: "cwg-card" }, h("h3", null, T("Set it up on a device", "Auf einem Gerät einrichten")), h("div", { class: "cwg-row" },
      kit.chips([["windows", "Windows"], ["android", "Android"], ["iphone", "iPhone, iPad"], ["other", T("Others", "Andere")]], [os], function (v) { os = v[0]; which = ""; kit.store("os", os); drawHelp(); }, { one: true, must: true, cls: "seg" }),
      l.length > 1 && kit.select(s.key, l.map(function (x) { return [x.key, x.name]; }), function (v) { which = v; drawHelp(); })),
      os === "windows" ? [steps(T("Press the Windows key, type “powershell” and press Enter.", "Drücke die Windows-Taste, tippe „powershell“ und drücke Enter."), [T("Copy this, paste it there and press Enter:", "Kopiere das hier, füge es dort ein und drücke Enter:"), code(script(s))]),
        h("p", { class: "cwg-dim" }, T("The PC then asks once an hour and changes the wallpaper when there is a new one. To end it, type this in PowerShell: ", "Der PC fragt dann einmal pro Stunde und wechselt das Hintergrundbild, wenn es ein neues gibt. Zum Beenden in PowerShell eingeben: "), h("code", null, "Unregister-ScheduledTask 'CWG wallpaper'"))]
      : os === "android" ? [steps([T("Install an app that sets a wallpaper from an address, for example the free ", "Installiere eine App, die ein Hintergrundbild von einer Adresse holt, zum Beispiel die freie App "), link("https://github.com/cssnr/remote-wallpaper-android", "Remote Wallpaper"), "."], [T("Add this address there: ", "Trage dort diese Adresse ein: "), h("code", { class: "cwg-url" }, url), " ", h("button", { class: "cwg-b", onclick: function () { kit.clip(url); } }, T("Copy", "Kopieren"))],
        T("Choose how often it looks, for example every 12 hours.", "Wähle, wie oft sie nachsieht, zum Beispiel alle 12 Stunden.")), h("p", { class: "cwg-dim" }, T("Tasker can do the same: get a file from this address, then set it as the wallpaper.", "Tasker kann das auch: eine Datei von dieser Adresse laden und als Hintergrundbild setzen."))]
      : os === "iphone" ? [steps(T("Open the app Shortcuts and make a new shortcut.", "Öffne die App Kurzbefehle und lege einen neuen Kurzbefehl an."), [T("First action: get the contents of a URL, with this address: ", "Erste Aktion: den Inhalt einer URL abrufen, mit dieser Adresse: "), h("code", { class: "cwg-url" }, url), " ", h("button", { class: "cwg-b", onclick: function () { kit.clip(url); } }, T("Copy", "Kopieren"))],
        T("Second action: set the wallpaper. Switch off its preview.", "Zweite Aktion: das Hintergrundbild festlegen. Schalte dabei die Vorschau aus."), T("Under Automation, let it run every day at a time at which you use the phone, without asking.", "Lass ihn unter Automation jeden Tag zu einer Zeit laufen, zu der du das Handy benutzt, ohne Nachfrage.")), h("p", { class: "cwg-dim" }, T("Apple sometimes changes what a shortcut may do while the phone is locked.", "Apple ändert manchmal, was ein Kurzbefehl bei gesperrtem Handy darf."))]
      : [h("p", null, T("Every program that shows a picture from an address can use it: ", "Jedes Programm, das ein Bild von einer Adresse zeigt, kann es verwenden: "), h("code", { class: "cwg-url" }, url), " ", h("button", { class: "cwg-b", onclick: function () { kit.clip(url); } }, T("Copy", "Kopieren"))), h("p", null, T("For a Linux desktop with GNOME, for example once an hour with cron:", "Für einen Linux-Desktop mit GNOME, zum Beispiel einmal pro Stunde mit cron:")),
        code("curl -fsS -o ~/.cache/cwg.jpg '" + url + "' && for k in picture-uri picture-uri-dark; do gsettings set org.gnome.desktop.background $k \"file://$HOME/.cache/cwg.jpg\"; done\n")],
      h("p", { class: "cwg-dim" }, T("It works only in your home network. Away from home the device keeps the last picture.", "Es funktioniert nur in deinem Heimnetz. Unterwegs behält das Gerät das letzte Bild."))));
  }

  // ------------------------------------------------------------ the tab
  function draw() {
    if (!cards) return;
    var d = D();
    kit.clear(cards);
    kit.add(cards, [h("div", { class: "cwg-card" }, h("div", { class: "cwg-row" }, h("h3", { class: "grow" }, T("Wallpaper of the day", "Wallpaper des Tages")), d.on && h("button", { class: "cwg-b link", onclick: function () {
      kit.ask(T("New secret address?", "Neue geheime Adresse?"), T("The old addresses stop working. Every device has to be set up again.", "Die alten Adressen funktionieren dann nicht mehr. Jedes Gerät muss neu eingerichtet werden."), T("New address", "Neue Adresse"), function () { put({ "new": true }); }, true);
    } }, T("New secret address", "Neue geheime Adresse")), h("button", { class: "cwg-b " + (d.on ? "" : "main"), onclick: async function () { if (d.on) put({ on: false }); else if (await kit.set({ daily: Object.assign({}, d, { on: true }) })) { if (!D().screens.length) add(/android|iphone/i.test(ME) ? "phone" : "pc"); else { draw(); load(); } } } }, d.on ? T("Switch off", "Ausschalten") : T("Switch on", "Einschalten"))),
      h("p", null, T("CWG makes a new wallpaper for each of your screens, as often as you like. Your PC and your phone fetch it by themselves.", "CWG macht für jeden deiner Bildschirme ein neues Wallpaper, so oft du willst. PC und Handy holen es sich selbst.")),
      h("p", { class: "cwg-dim" }, T("A wallpaper program cannot log in to Stash. That is why the address has a secret word in it: everybody in your network who knows it sees this one picture, without a login and without Beta Safe.", "Ein Wallpaper-Programm kann sich nicht bei Stash anmelden. Deshalb steht in der Adresse ein geheimes Wort: Wer es in deinem Netzwerk kennt, sieht dieses eine Bild, ohne Anmeldung und ohne Beta Safe."))),
      d.on && h("div", { class: "cwg-screens" }, d.screens.map(card)), d.on && d.screens.length < 8 && h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", onclick: function () { add("pc"); } }, T("+ screen", "+ Bildschirm")), h("button", { class: "cwg-b", onclick: function () { add("phone"); } }, T("+ phone", "+ Handy")))]);
    if (d.on) d.screens.forEach(paint);
    drawHelp();
  }
  function page(box) {
    kit.add(box, [cards = h("div"), help = h("div")]);
    draw(); load();
    kit.api("groups", {}).then(function (r) { sets = r.groups; if (sets.length) draw(); }).catch(function () { /* only the names are missing */ });
  }
  return { page: page, script: script, hide: function () { run++; cards = help = null; } };
};
