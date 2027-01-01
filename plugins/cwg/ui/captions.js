/* CWG - tab "Texts": the caption collection, its categories, import and export, and ideas from a language model at home. */
window.CwgParts = window.CwgParts || {};
window.CwgParts.captions = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, num = kit.num;
  var F = { cat: kit.store("cat") || null, text: "", tags: [], fav: false, unused: false }, picked = [];
  var side = null, bar = null, list = null, data = { n: 0, captions: [], tags: [] }, run = 0;
  var news = null, ideas = [], job = null, W = Object.assign({ lang: T("English", "German"), length: "medium", n: 10, like: true, wish: "", tags: "" }, kit.store("write") || {});      // what the language model has written and is asked
  var LANGS = [["English", "English"], ["German", "Deutsch"], ["French", "Français"], ["Spanish", "Español"], ["Italian", "Italiano"], ["Portuguese", "Português"], ["Dutch", "Nederlands"], ["Polish", "Polski"], ["Japanese", "日本語"]];

  function cats() { return (S.lists && S.lists.cats) || []; }
  function question(more) { return Object.assign({ cats: F.cat ? [F.cat] : [], text: F.text.trim(), tags: F.tags, fav: F.fav, unused: F.unused }, more); }
  async function load(more) {
    var my = ++run;
    try {
      var r = await kit.api("captions", question({ n: 60, skip: more ? data.captions.length : 0 }));
      if (my !== run) return;
      if (S.lists) S.lists.cats = r.cats;
      data = { n: r.n, captions: more ? data.captions.concat(r.captions) : r.captions, tags: r.tags };
      if (!more) picked = [];
      drawSide(); drawList(); kit.foot();
    } catch (e) { kit.oops(e); }
  }
  async function call(name, body, text) {
    try { var r = await kit.api(name, body); if (r.cats && S.lists) S.lists.cats = r.cats; if (text) kit.say(text); load(); return r; } catch (e) { kit.oops(e); return null; }
  }
  function choose(key) { F.cat = key; kit.store("cat", key); drawSide(); load(); }

  // ------------------------------------------------------------ categories
  function drawSide() {
    if (!side) return;
    var l = cats(), all = l.reduce(function (s, c) { return s + c.n; }, 0);
    function row(key, text, n, more) { return h("div", { class: "cwg-cat" + (F.cat === key ? " on" : "") }, h("button", { type: "button", onclick: function () { choose(key); } }, h("span", null, text), h("small", null, num(n))), more); }
    kit.clear(side);
    kit.add(side, [row(null, T("All texts", "Alle Texte"), all), l.map(function (c) {
      return row(c.key, T(c.name, c.name_de), c.n, h("button", { type: "button", class: "cwg-b link", title: T("Name and style", "Name und Stil"), "aria-label": T("Name and style", "Name und Stil"), onclick: function () { style(c); } }, kit.icon("Pen", "✎")));
    }), h("button", { class: "cwg-b link", onclick: function () {
      var i = h("input", { class: "cwg-in full", "data-focus": "1", maxlength: 60, placeholder: T("Name of the category", "Name der Kategorie"), onkeydown: function (e) { if (e.key === "Enter") ok(); } });
      var ok = kit.once(async function () { if (!i.value.trim()) return i.focus(); var r = await call("cat", { name: i.value }); if (!r) return; d.close(); var c = r.cats.find(function (x) { return x.name.toLowerCase() === i.value.trim().toLowerCase(); }); if (c) choose(c.key); });
      var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("New category", "Neue Kategorie")), i, h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: ok }, T("Create", "Anlegen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
    } }, T("+ category", "+ Kategorie"))]);
  }
  /* Which colors, patterns, fonts ... designs of a category prefer. Nothing chosen: anything. */
  function style(c) {
    var s = kit.copy(c.style || {}), L = S.lists, n = h("input", { class: "cwg-in full", value: T(c.name, c.name_de), maxlength: 60 });
    function part(title, key, list) { return kit.field(title, kit.chips(list, s[key] || [], function (v) { s[key] = v; }, { cls: "tight" })); }
    var d = kit.dialog(h("div", { class: "cwg-box wide" }, h("h3", null, T("Category", "Kategorie")), kit.field(T("Name", "Name"), n),
      h("p", { class: "cwg-dim" }, T("Designs with a text of this category prefer what is chosen here. Choices in the tab Create come first.", "Designs mit einem Text dieser Kategorie bevorzugen, was hier gewählt ist. Die Auswahl im Tab Erstellen geht vor.")),
      part(T("Colors", "Farben"), "schemes", kit.named("scheme", Object.keys(L.schemes).concat(["picture", "picture_light"]))), part(T("Background", "Hintergrund"), "patterns", kit.named("pattern", L.patterns)), part(T("Fonts", "Schriften"), "fonts", L.fonts.map(function (f) { return [f.key, f.name]; })),
      part(T("Look of the pictures", "Bildstil"), "looks", kit.named("look", L.looks)), part(T("Layout", "Anordnung"), "layouts", kit.named("layout", L.layouts.filter(function (x) { return x.types.indexOf("caption") >= 0; }).map(function (x) { return x.name; }))),
      part(T("Effect of the letters", "Effekt der Buchstaben"), "fx", kit.named("fx", L.fx)), kit.check(T("all capitals", "alles groß"), s.upper, function (v) { s.upper = v; }),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: async function () { var q = { key: c.key, style: s }; if (n.value.trim() !== T(c.name, c.name_de)) q.name = n.value; if (await call("cat", q, T("Saved.", "Gespeichert."))) d.close(); } }, T("Save", "Speichern")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")),
        h("button", { class: "cwg-b danger far", onclick: function () {
          kit.ask(T("Delete the category?", "Kategorie löschen?"), c.n ? T("Its " + num(c.n) + " texts are deleted as well.", "Ihre " + num(c.n) + " Texte werden mit gelöscht.") : "", T("Delete", "Löschen"), async function () { if (await call("cat", { key: c.key, gone: true })) { d.close(); if (F.cat === c.key) choose(null); } }, true);
        } }, T("Delete category", "Kategorie löschen")))));
  }

  // ------------------------------------------------------------ ideas from the language model
  function ready() {
    var w = S.st.settings.writer;
    if (w.on && w.model) return true;
    var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("Ideas from a language model", "Ideen von einem Sprachmodell")), h("p", null, T("CWG can ask a language model that runs in your own network, such as Ollama or LM Studio. Choose one in the settings first.", "CWG kann ein Sprachmodell fragen, das in deinem eigenen Netzwerk läuft, zum Beispiel Ollama oder LM Studio. Wähle zuerst eins in den Einstellungen.")),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", "data-focus": "1", onclick: function () { S.dialogs.slice().forEach(function (x) { x.close(); }); kit.go("settings"); } }, T("To the settings", "Zu den Einstellungen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
    return false;
  }
  function langs(change, first) { return kit.select(W.lang, (first ? [["", first]] : []).concat(LANGS), change); }
  async function loadIdeas() {
    try { var r = await kit.api("ideas", {}), j = r.jobs[0]; ideas = r.ideas; if (j && /^(waiting|running)$/.test(j.state) && !job) follow(j); drawIdeas(); } catch (e) { kit.oops(e); }
  }
  /* Shows what comes while the model is writing. */
  async function follow(j, got) {
    var n = -1;
    job = j;
    try { await kit.wait(j, function (row) { job = row; if (row.done !== n) { n = row.done; kit.api("ideas", {}).then(function (r) { ideas = r.ideas; drawIdeas(); if (got) got(); }).catch(function () { /* the next step brings them */ }); } else drawIdeas(); }); } catch (e) { if (e.code !== "stopped") kit.oops(e); }
    job = null;
    try { ideas = (await kit.api("ideas", {})).ideas; } catch (e) { /* they are there when the tab opens again */ }
    drawIdeas();
    if (got) got(true);
  }
  function askIdeas() {
    if (!ready()) return;
    var cat = F.cat || (cats()[0] || {}).key, wish = h("textarea", { class: "cwg-in full", rows: 2, maxlength: 800, "data-focus": "1", value: W.wish, placeholder: T("For example: about relaxing after work, a bit ironic", "Zum Beispiel: über Entspannen nach der Arbeit, etwas ironisch") });
    var ok = kit.once(async function () {
      W.wish = wish.value.trim(); kit.store("write", W);
      try { var j = await kit.api("write", Object.assign({ cat: cat }, W)); d.close(); if (S.tab !== "captions") kit.go("captions"); follow(j); } catch (e) { kit.oops(e); }
    });
    var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("Ideas from the language model", "Ideen vom Sprachmodell")), kit.field(T("Category", "Kategorie"), catSelect(cat, function (v) { cat = v; })), kit.field(T("What should they be like?", "Wie sollen sie sein?"), wish),
      h("div", { class: "cwg-row" }, kit.field(T("Language", "Sprache"), langs(function (v) { W.lang = v; })), kit.field(T("Length", "Länge"), kit.chips(kit.named("length", S.lists.lengths), [W.length], function (v) { W.length = v[0]; }, { one: true, must: true, cls: "seg" }))),
      kit.slider(T("How many", "Wie viele"), W.n, 1, 40, 1, function (v) { W.n = v; }), kit.check(T("like my own texts in this category", "wie meine eigenen Texte in dieser Kategorie"), W.like, function (v) { W.like = v; }, T("The model sees a few of them, favorites first.", "Das Modell sieht ein paar davon, Favoriten zuerst.")),
      kit.field(T("Tags for them, with commas", "Tags dafür, mit Kommas"), h("input", { class: "cwg-in full", value: W.tags, oninput: function (e) { W.tags = e.target.value; } })),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: ok }, T("Write", "Schreiben")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }
  async function decide(q) {
    try { var r = await kit.api("idea", q), gone = (q.drop || []).concat((q.take || []).map(function (x) { return x.id; })); if (S.lists) S.lists.cats = r.cats; ideas = ideas.filter(function (x) { return gone.indexOf(x.id) < 0; }); drawIdeas(); if (q.take) load(); return true; } catch (e) { kit.oops(e); return false; }
  }
  function drawIdeas() {
    if (!news) return;
    kit.clear(news);
    if (!ideas.length && !job) return;
    kit.add(news, h("div", { class: "cwg-card" }, h("div", { class: "cwg-row" }, h("b", { class: "grow" }, job ? T("The language model is writing … ", "Das Sprachmodell schreibt … ") + job.done + " / " + (job.total || "?") : T("Ideas from the language model", "Ideen vom Sprachmodell") + ": " + ideas.length),
      job && h("button", { class: "cwg-b", onclick: function () { kit.api("job_stop", { i: job.id }).catch(kit.oops); } }, T("Stop", "Anhalten")), ideas.length > 1 && !job && [h("button", { class: "cwg-b", onclick: function () { decide({ take: ideas }); } }, T("Take all", "Alle nehmen")), h("button", { class: "cwg-b danger", onclick: function () { decide({ drop: ideas.map(function (x) { return x.id; }) }); } }, T("Throw all away", "Alle verwerfen"))]),
      h("div", { class: "cwg-caps" }, ideas.map(function (x) {
        return h("div", { class: "cwg-capt" }, kit.caption(x.text), h("div", { class: "cwg-row" }, h("small", { class: "cwg-dim grow" }, [kit.catName(x.cat)].concat(x.tags).join(" · ")), h("button", { class: "cwg-b", onclick: function () { decide({ take: [x] }); } }, T("Take", "Nehmen")),
          h("button", { class: "cwg-b link", title: T("Edit", "Bearbeiten"), "aria-label": T("Edit", "Bearbeiten"), onclick: function () { edit(null, x); } }, kit.icon("Pen", "✎")), h("button", { class: "cwg-b link", title: T("Throw away", "Verwerfen"), "aria-label": T("Throw away", "Verwerfen"), onclick: function () { decide({ drop: [x.id] }); } }, "✕")));
      }))));
  }
  /* Other versions of a text, below the field in which it is written. use(text): the user takes one. */
  function versions(text, use) {
    var box = h("div"), mine = [], lang = W.lang, other = langs(function (v) { other.value = ""; lang = v; go("translate"); }, T("Translate …", "Übersetzen …"));
    other.value = "";
    async function go(how) {
      if (!ready() || job) return job && kit.say(T("The model is still busy.", "Das Modell ist noch beschäftigt."));
      if (!text().trim()) return;
      var before = ideas.reduce(function (m, x) { return Math.max(m, x.id); }, 0);
      kit.clear(box).appendChild(h("p", { class: "cwg-dim" }, T("The language model is writing …", "Das Sprachmodell schreibt …")));
      try {
        follow(await kit.api("write", { text: text(), change: how, lang: how === "translate" ? lang : "the language of the text", n: how === "like" ? 5 : how === "translate" || how === "story" ? 1 : 3, cat: F.cat || "own" }), function (end) {
          mine = ideas.filter(function (x) { return x.id > before; });
          if (!mine.length) { if (end) kit.clear(box); return; }
          kit.clear(box);
          kit.add(box, mine.map(function (x) { return h("button", { type: "button", class: "cwg-version", onclick: function () { use(x.text); } }, kit.caption(x.text)); }));
        });
      } catch (e) { kit.clear(box); kit.oops(e); }
    }
    return { el: h("div", null, h("div", { class: "cwg-row" }, h("span", { class: "cwg-dim" }, T("Language model:", "Sprachmodell:")), S.lists.changes.filter(function (k) { return k !== "translate"; }).map(function (k) { return h("button", { type: "button", class: "cwg-b link", onclick: function () { go(k); } }, kit.name("change", k)); }),
      other), box),
      drop: function () { if (mine.length) kit.api("idea", { drop: mine.map(function (x) { return x.id; }) }).then(loadIdeas).catch(function () { /* they stay in the list */ }); } };
  }

  // ------------------------------------------------------------ one text
  function catSelect(value, change) { return kit.select(value, cats().map(function (c) { return [c.key, T(c.name, c.name_de)]; }), change, { "class": "cwg-in full" }); }
  /* c: a stored text, otherwise a new one; from: an idea it begins with. */
  function edit(c, from) {
    var b = c || from, x = { text: b ? b.text : "", cat: b ? b.cat : F.cat || "own", tags: b ? b.tags.join(", ") : "", fav: !!(c && c.fav) }, show = h("div", { class: "cwg-capshow" }), other = S.st.settings.writer.on ? versions(function () { return x.text; }, function (t) { x.text = ta.value = t; look(); }) : null;
    function look() { kit.clear(show).appendChild(kit.caption(x.text || " ")); }
    var ta = h("textarea", { class: "cwg-in full", rows: 8, "data-focus": "1", maxlength: 4000, value: x.text, oninput: function () { x.text = ta.value; look(); } });
    var ok = kit.once(async function () {
      var tags = x.tags.split(",").map(function (t) { return t.trim(); }).filter(Boolean);
      var r = await call(c ? "caption_change" : "caption_add", c ? { i: c.id, text: x.text, cat: x.cat, tags: tags, fav: x.fav } : { rows: [{ text: x.text, cat: x.cat, tags: tags, fav: x.fav }] }, null);
      if (!r) return;
      if (from) decide({ drop: [from.id] });
      kit.say(r.there ? T("This text is already there.", "Diesen Text gibt es schon.") : T("Saved.", "Gespeichert.")); d.close();
    });
    look();
    var d = kit.dialog(h("div", { class: "cwg-box wide" }, h("h3", null, c ? T("Edit text", "Text bearbeiten") : T("New text", "Neuer Text")), h("div", { class: "cwg-two" }, h("div", null, ta, other && other.el, help()), show),
      h("div", { class: "cwg-two" }, kit.field(T("Category", "Kategorie"), catSelect(x.cat, function (v) { x.cat = v; })), kit.field(T("Tags, with commas", "Tags, mit Kommas"), h("input", { class: "cwg-in full", value: x.tags, oninput: function (e) { x.tags = e.target.value; } }))),
      kit.check(T("favorite: comes more often", "Favorit: kommt öfter"), x.fav, function (v) { x.fav = v; }),
      h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", onclick: ok }, T("Save", "Speichern"), h("kbd", null, "Ctrl+S")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))), { onclose: function () { if (other) other.drop(); }, key: function (k, e) { if ((e.ctrlKey || e.metaKey) && k === "s") { ok(); return true; } return false; } });
  }
  function help() {
    return h("div", { class: "cwg-dim cwg-tip" }, [["# ", T("at the start of a line: headline", "am Zeilenanfang: Überschrift")], ["*…*", T("in the accent color", "in der Akzentfarbe")], ["---", T("a line of its own: next panel of a story", "eigene Zeile: nächstes Feld einer Geschichte")], ["{a|b|c}", T("one of them at random", "zufällig eins davon")],
      ["{you}", T("the name from Settings", "der Name aus den Einstellungen")], ["{weekday}", T("the day of the week", "der Wochentag (englisch, {weekday_de} deutsch)")]].map(function (x) { return h("div", null, h("code", null, x[0]), " ", x[1]); }));
  }

  // ------------------------------------------------------------ import, export
  function bringIn() {
    var x = { data: "", name: "", cat: F.cat || "own" }, out = h("div"), which = h("span", { class: "cwg-dim" }), go, ta;
    var file = h("input", { type: "file", accept: ".txt,.csv,.tsv,.json,text/plain", hidden: true, onchange: function () { read(file.files[0]); file.value = ""; } });
    async function read(f) {
      if (!f) return;
      if (f.size > 1.5e7) return kit.say(T("This file is too big.", "Diese Datei ist zu groß."), { bad: true });
      var b = new Uint8Array(await f.arrayBuffer());
      try { x.data = new TextDecoder(b[0] === 255 && b[1] === 254 ? "utf-16le" : "utf-8", { fatal: true }).decode(b); } catch (e) { x.data = new TextDecoder("windows-1252").decode(b); }      // older spreadsheets
      x.name = which.textContent = f.name; ta.value = x.data.slice(0, 20000); check();
    }
    var check = kit.debounce(async function () {
      kit.clear(out); go.disabled = true;
      if (!x.data.trim()) return;
      try {
        var r = await kit.api("caption_add", Object.assign({ look: true }, x));
        go.disabled = false; go.textContent = T("Import " + num(r.n), num(r.n) + " übernehmen");
        kit.add(out, [h("p", { class: "cwg-dim" }, T("This is how the first ones are read:", "So werden die ersten gelesen:")), h("div", { class: "cwg-caps small" }, r.rows.slice(0, 6).map(function (c) { return h("div", { class: "cwg-capt" }, kit.caption(c.text), h("small", { class: "cwg-dim" }, [kit.catName(c.cat) || c.cat].concat(c.tags.filter(function (t) { return t.trim(); })).join(" · "))); }))]);
      } catch (e) { out.appendChild(h("p", { class: "cwg-warn" }, e.message)); }
    }, 300);
    var d = kit.dialog(h("div", { class: "cwg-box wide" }, h("h3", null, T("Import texts", "Texte importieren")),
      h("p", { class: "cwg-dim" }, T("Paste texts or choose a file (TXT, CSV or JSON). One text per line, or longer ones with an empty line between them. A line “@category Name” or “@tags a, b” holds for everything after it.", "Füge Texte ein oder wähle eine Datei (TXT, CSV oder JSON). Ein Text pro Zeile, oder längere mit einer Leerzeile dazwischen. Eine Zeile „@category Name“ oder „@tags a, b“ gilt für alles danach.")),
      ta = h("textarea", { class: "cwg-in full", rows: 8, "data-focus": "1", oninput: function () { x.data = ta.value; x.name = which.textContent = ""; check(); }, ondragover: function (e) { e.preventDefault(); }, ondrop: function (e) { if (e.dataTransfer.files.length) { e.preventDefault(); read(e.dataTransfer.files[0]); } } }),
      h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", onclick: function () { file.click(); } }, T("Choose a file", "Datei wählen")), file, which),
      kit.field(T("Category, if the text names none", "Kategorie, wenn der Text keine nennt"), catSelect(x.cat, function (v) { x.cat = v; check(); })), out,
      h("div", { class: "cwg-end" }, go = h("button", { class: "cwg-b main", disabled: true, onclick: kit.once(async function () {
        var r = await call("caption_add", x);
        if (r) { d.close(); kit.say(T(num(r.added) + " added", num(r.added) + " hinzugefügt") + (r.there ? T(", " + num(r.there) + " were already there", ", " + num(r.there) + " gab es schon") : "") + (r.refused ? T(", " + num(r.refused) + " refused (empty, too long, or about minors)", ", " + num(r.refused) + " abgelehnt (leer, zu lang oder über Minderjährige)") : "") + "."); }
      }) }, T("Import", "Übernehmen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }
  async function bringOut(kind) {
    kit.closePop();
    try {
      var r = await kit.api("caption_export", question({ kind: kind })), a = h("a", { href: URL.createObjectURL(new Blob([r.text], { type: "text/plain" })), download: "cwg-texts." + kind });
      a.click(); setTimeout(function () { URL.revokeObjectURL(a.href); }, 5000);
    } catch (e) { kit.oops(e); }
  }

  // ------------------------------------------------------------ the list
  function drawList() {
    if (!list) return;
    kit.clear(list);
    kit.add(list, [h("div", { class: "cwg-caps" }, data.captions.map(function (c) {
      var on = picked.indexOf(c.id) >= 0;
      return h("div", { class: "cwg-capt" + (on ? " on" : "") }, kit.caption(c.text), h("div", { class: "cwg-row" },
        h("input", { type: "checkbox", checked: on, "aria-label": T("Choose", "Auswählen"), onchange: function (e) { picked = e.target.checked ? picked.concat([c.id]) : picked.filter(function (i) { return i !== c.id; }); e.target.closest(".cwg-capt").classList.toggle("on", e.target.checked); kit.foot(); } }),
        h("small", { class: "cwg-dim grow" }, (F.cat ? [] : [kit.catName(c.cat)]).concat(c.tags).concat(c.used ? [T("used " + c.used + "×", c.used + "× benutzt")] : []).join(" · ")),
        h("button", { class: "cwg-b link star" + (c.fav ? " fav" : ""), title: T("Favorite", "Favorit"), "aria-label": T("Favorite", "Favorit"), onclick: function (e) { c.fav = !c.fav; e.currentTarget.classList.toggle("fav", c.fav); kit.api("caption_change", { i: c.id, fav: c.fav }).catch(kit.oops); } }, kit.icon("Star", "★")),
        h("button", { class: "cwg-b link", title: T("Edit", "Bearbeiten"), "aria-label": T("Edit", "Bearbeiten"), onclick: function () { edit(c); } }, kit.icon("Pen", "✎")),
        kit.parts.create.parts(c.text).length > 1 && h("button", { class: "cwg-b link", title: T("A picture for each part", "Ein Bild für jeden Teil"), onclick: function () { kit.parts.create.story(c.text, c.cat); } }, T("Slideshow", "Diashow")),
        h("button", { class: "cwg-b link", onclick: function () { kit.parts.create.use({ type: "caption", text: c.text, cats: [c.cat] }); } }, T("Make pictures", "Bilder machen"))));
    })), !data.n && h("div", { class: "cwg-empty" }, h("p", null, F.text || F.tags.length || F.fav || F.unused ? T("No text fits.", "Kein Text passt.") : T("There is no text here yet. Write some, or import a file.", "Hier gibt es noch keinen Text. Schreib welche oder importiere eine Datei.")), h("div", { class: "cwg-row center" }, h("button", { class: "cwg-b main", onclick: function () { edit(null); } }, T("New text", "Neuer Text")), h("button", { class: "cwg-b", onclick: bringIn }, T("Import", "Importieren")))),
    data.captions.length < data.n && h("button", { class: "cwg-b", onclick: function () { load(true); } }, T("More (" + num(data.n - data.captions.length) + ")", "Mehr (" + num(data.n - data.captions.length) + ")"))]);
  }
  function drawBar() {
    var typed = kit.debounce(function () { load(); }, 250);
    kit.clear(bar);
    kit.add(bar, [h("input", { class: "cwg-in", type: "search", placeholder: T("Search", "Suchen"), value: F.text, oninput: function (e) { F.text = e.target.value; typed(); } }),
      F.tags.map(function (t) { return kit.chosen({ name: t }, function () { F.tags = F.tags.filter(function (x) { return x !== t; }); drawBar(); load(); }); }),
      kit.picker(T("+ tag", "+ Tag"), function (q) { return data.tags.filter(function (t) { return t[0].indexOf(q.toLowerCase()) >= 0 && F.tags.indexOf(t[0]) < 0; }).map(function (t) { return { id: t[0], name: t[0], note: num(t[1]) }; }); }, function (x) { F.tags = F.tags.concat([x.id]); drawBar(); load(); }),
      kit.check(T("favorites", "Favoriten"), F.fav, function (v) { F.fav = v; load(); }), kit.check(T("never used", "nie benutzt"), F.unused, function (v) { F.unused = v; load(); })]);
  }
  function page(box) {
    box.appendChild(h("div", { class: "cwg-split" }, side = h("div", { class: "cwg-panel cwg-cats" }), h("div", { class: "cwg-main" }, bar = h("div", { class: "cwg-bar" }), news = h("div", { class: "cwg-ideas" }), list = h("div"))));
    drawSide(); drawBar(); drawList(); drawIdeas(); load(); loadIdeas();
  }
  /* The chosen texts one after the other, each on a picture of its own. */
  function asStory() {
    var l = picked.map(function (i) { return data.captions.find(function (c) { return c.id === i; }); }).filter(Boolean);
    if (l.length) kit.parts.create.story(l.map(function (c) { return c.text; }).join("\n---\n"), l[0].cat);
  }
  function foot(el) {
    var out;
    kit.add(el, [h("button", { class: "cwg-b main", onclick: function () { edit(null); } }, T("New text", "Neuer Text"), h("kbd", null, "N")), h("button", { class: "cwg-b", onclick: askIdeas }, T("Ideas …", "Ideen …")), h("button", { class: "cwg-b", onclick: bringIn }, T("Import", "Importieren")),
      picked.length > 1 && h("button", { class: "cwg-b", onclick: asStory }, T("Slideshow of " + num(picked.length), "Diashow aus " + num(picked.length))),
      out = h("button", { class: "cwg-b", disabled: !data.n, onclick: function () { kit.pop(out, h("div", { class: "cwg-menu" }, ["json", "csv", "txt"].map(function (k) { return h("button", { type: "button", onclick: function () { bringOut(k); } }, k.toUpperCase()); }))); } }, T("Export " + num(data.n), num(data.n) + " exportieren")),
      picked.length > 0 && h("button", { class: "cwg-b danger", onclick: function () { kit.ask(T("Delete " + num(picked.length) + " texts?", num(picked.length) + " Texte löschen?"), null, T("Delete", "Löschen"), function () { call("caption_delete", { ids: picked }); }, true); } }, T("Delete " + num(picked.length), num(picked.length) + " löschen")),
      h("button", { class: "cwg-b link far", title: T("Neutral texts to try everything out", "Neutrale Texte zum Ausprobieren"), onclick: async function () { var r = await call("samples", { lang: T("en", "de") }); if (r) kit.say(T(num(r.added) + " samples added.", num(r.added) + " Beispiele hinzugefügt.")); } }, T("Add samples", "Beispiele hinzufügen"))]);
  }
  return { page: page, foot: foot, key: function (k) { if (k !== "n") return false; edit(null); return true; }, hide: function () { side = bar = list = news = null; }, show: function (cat) { F.cat = cat || null; kit.store("cat", F.cat); } };
};
