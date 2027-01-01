/* CWG - tabs "Gallery" (saved designs, downloads, the way into Stash) and "Settings". */
window.CwgParts = window.CwgParts || {};
window.CwgParts.gallery = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, num = kit.num;
  var F = { type: "", cat: "", perf: [], fav: false, text: "" }, picked = [], list = null, line = null, rows = {}, waiting = {}, shown = null;

  function state(d) {
    var s = d.stash;
    if (!s) return null;
    return s.state === "done" ? h("a", { class: "cwg-in-stash", href: "/images/" + s.image, target: "_blank", rel: "noopener", title: T("Open in Stash", "In Stash öffnen"), onclick: function (e) { e.stopPropagation(); } }, "✓ Stash") : s.state === "running" ? h("span", { class: "cwg-in-stash wait" }, T("to Stash …", "zu Stash …"))
      : h("span", { class: "cwg-in-stash bad", title: s.error }, T("not added", "nicht hinzugefügt"));
  }
  function picture(d, w) { return kit.url("design", { i: d.id, w: w, v: d.v }); }
  function tile(d) {
    rows[d.id] = d;
    if (d.stash && d.stash.state === "running") waiting[d.id] = true;
    var on = picked.indexOf(d.id) >= 0, c = h("input", { type: "checkbox", checked: on, "aria-label": T("Choose", "Auswählen"), onclick: function (e) { e.stopPropagation(); }, onchange: function () { picked = c.checked ? picked.concat([d.id]) : picked.filter(function (i) { return i !== d.id; }); d.el.classList.toggle("on", c.checked); kit.foot(); } });
    d.el = h("div", { class: "cwg-tile" + (on ? " on" : ""), style: "aspect-ratio:" + d.w / d.h + ";--a:" + d.w / d.h }, h("button", { type: "button", class: "pic", "aria-label": d.title || "#" + d.id, onclick: function () { view(d); } }, h("img", { src: picture(d, d.w < d.h ? 640 : 480), alt: d.title, loading: "lazy", draggable: "false" })),
      h("div", { class: "cwg-pickme" }, c), h("div", { class: "cwg-under" }, h("span", { class: "nm" }, d.title || name(d)), d.fav && "★", d.mark = h("span", null, state(d))));
    return d.el;
  }
  function name(d) { return d.type === "caption" ? kit.catName(d.cat) || T("Caption", "Caption") : T("Wallpaper", "Wallpaper"); }

  // ------------------------------------------------------------ one design
  function view(d) {
    var box = h("div", { class: "cwg-view" }), dlg, order = Object.keys(rows).map(function (k) { return rows[k]; }).filter(function (x) { return x.el && x.el.isConnected; });
    order.sort(function (a, b) { return a.el.compareDocumentPosition(b.el) & 4 ? -1 : 1; });
    function step(n) { var i = order.indexOf(d); if (order.length > 1) { d = order[(i + n + order.length) % order.length]; draw(); } }
    async function edit() { try { var x = await kit.api("open", { i: d.id }); dlg.close(); kit.parts.editor.open({ recipe: x.recipe, title: x.title, i: d.id }); } catch (e) { kit.oops(e); } }
    function draw() {
      var t = h("input", { class: "cwg-in", value: d.title, placeholder: T("Title", "Titel"), "aria-label": T("Title", "Titel"), maxlength: 120, onchange: function () { d.title = t.value.trim(); d.el.querySelector(".nm").textContent = d.title || name(d); kit.api("change", { i: d.id, title: d.title }).catch(kit.oops); } });
      kit.clear(box);
      kit.add(box, [h("div", { class: "pic" }, h("img", { src: picture(d, Math.min(2400, Math.round(Math.max(innerWidth, innerHeight) * (window.devicePixelRatio || 1)))), alt: d.title })), h("div", { class: "cwg-foot" },
        h("button", { class: "cwg-b main", onclick: edit }, T("Edit", "Bearbeiten"), h("kbd", null, "E")), h("button", { class: "cwg-b", onclick: function () { take(d.id, d); } }, T("Download", "Herunterladen"), h("kbd", null, "D")),
        !(d.stash && d.stash.state === "done") && h("button", { class: "cwg-b", disabled: !!(d.stash && d.stash.state === "running"), onclick: async function () { if (await add([d.id])) draw(); } }, T("Add to Stash", "Zu Stash")), state(d),
        h("button", { class: "cwg-b" + (d.fav ? " on" : ""), title: T("Favorite", "Favorit"), onclick: function () { d.fav = !d.fav; kit.api("change", { i: d.id, fav: d.fav }).catch(kit.oops); draw(); } }, kit.icon("Star", "★")),
        h("button", { class: "cwg-b danger", onclick: function () { remove([d.id], function () { dlg.close(); }); } }, T("Delete", "Löschen")),
        h("span", { class: "far cwg-row" }, h("button", { class: "cwg-b", title: "←", onclick: function () { step(-1); } }, "‹"), h("button", { class: "cwg-b", title: "→", onclick: function () { step(1); } }, "›"), t, h("span", { class: "cwg-dim" }, d.w + " × " + d.h), h("button", { class: "cwg-b", title: "Esc", onclick: function () { dlg.close(); } }, "✕")))]);
    }
    draw();
    shown = draw;
    dlg = kit.dialog(box, { cls: "full", onclose: function () { shown = null; }, key: function (k) { if (k === "arrowright") step(1); else if (k === "arrowleft") step(-1); else if (k === "e") edit(); else if (k === "d") take(d.id, d); else return false; return true; } });
  }
  /* Download: format, size with the same shape, one of several screens. x: {w, h, screens} */
  function take(i, x) {
    var st = S.st.settings, o = { kind: st.format, k: 1, screen: "" }, w = x.w, t = x.h, sizes = [0.5, 0.75, 1, 1.5, 2].filter(function (k) { return Math.min(w, t) * k >= 240 && Math.max(w, t) * k <= 12000 && w * t * k * k <= 4e7; }), n = (x.screens || []).length;
    if (!x.screens && x.w / x.h > 3) kit.api("open", { i: i }).then(function (r) { n = (r.recipe.screens || []).length; if (n > 1) draw(); }).catch(function () { /* one picture then */ });
    var body = h("div");
    function draw() {
      kit.clear(body);
      kit.add(body, [kit.chips([["jpeg", "JPEG"], ["png", "PNG"], ["webp", "WebP"]], [o.kind], function (v) { o.kind = v[0]; }, { one: true, must: true, cls: "seg" }),
        kit.field(T("Size", "Größe"), kit.select(String(o.k), sizes.map(function (k) { return [String(k), Math.round(w * k) + " × " + Math.round(t * k) + (k === 1 ? "" : k < 1 ? "" : T("  (larger than made for)", "  (größer als gedacht)"))]; }), function (v) { o.k = +v; })),
        n > 1 && kit.field(T("Screens", "Bildschirme"), kit.select(o.screen, [["", T("all in one picture", "alle in einem Bild")]].concat(Array.from({ length: n }, function (_, j) { return [String(j), T("only screen " + (j + 1), "nur Bildschirm " + (j + 1))]; })), function (v) { o.screen = v; }))]);
    }
    draw();
    var d = kit.dialog(h("div", { class: "cwg-box" }, h("h3", null, T("Download", "Herunterladen")), body, h("div", { class: "cwg-end" }, h("button", { class: "cwg-b main", "data-focus": "1", onclick: function () {
      d.close(); kit.download(kit.url("file", { i: i, kind: o.kind, w: o.k === 1 ? null : Math.round(w * o.k), h: o.k === 1 ? null : Math.round(t * o.k), screen: o.screen }));
    } }, T("Download", "Herunterladen")), h("button", { class: "cwg-b", onclick: function () { d.close(); } }, T("Cancel", "Abbrechen")))));
  }
  /* Is there a folder for pictures that go to Stash? If not, the settings open. */
  function ready() {
    if (S.st.settings.folder) return true;
    S.dialogs.slice().forEach(function (d) { d.close(); });
    kit.go("settings"); kit.say(T("First choose a folder for pictures that go to Stash.", "Wähle zuerst einen Ordner für Bilder, die zu Stash sollen."));
    return false;
  }
  /* Saved designs into Stash, from any tab. */
  async function add(ids) {
    if (!ready()) return false;
    try {
      if (!S.st.settings.link) await kit.set({ link: location.origin });
      ids = (await kit.api("add", { ids: ids })).ids;      // without those that are there already
      if (!ids.length) { kit.say(T("This is already in Stash.", "Das ist schon in Stash.")); return false; }
      ids.forEach(function (i) { waiting[i] = true; if (rows[i]) { rows[i].stash = { state: "running" }; kit.clear(rows[i].mark).appendChild(state(rows[i])); } });
      kit.say((ids.length > 1 ? T("Stash takes over " + ids.length + " pictures.", "Stash übernimmt " + ids.length + " Bilder.") : T("Stash takes it over now.", "Stash übernimmt es jetzt.")) + (S.tab === "gallery" ? "" : T(" The gallery shows when it is done.", " Die Galerie zeigt, wenn es fertig ist.")));
      return true;
    } catch (e) { kit.oops(e); return false; }
  }
  function remove(ids, then) {
    kit.ask(ids.length > 1 ? T("Delete " + ids.length + " designs?", ids.length + " Designs löschen?") : T("Delete this design?", "Dieses Design löschen?"), T("Pictures that are already in Stash stay there.", "Bilder, die schon in Stash sind, bleiben dort."), T("Delete", "Löschen"), async function () {
      try { await kit.api("delete", { ids: ids }); kit.parts.editor.gone(ids); picked = picked.filter(function (i) { return ids.indexOf(i) < 0; }); ids.forEach(function (i) { if (rows[i] && rows[i].el) rows[i].el.remove(); delete rows[i]; }); kit.foot(); if (then) then(); } catch (e) { kit.oops(e); }
    }, true);
  }

  // ------------------------------------------------------------ the tab
  async function tick() {
    var ids = Object.keys(waiting).map(Number);
    if (!ids.length) return;
    try {
      var r = (await kit.api("status", { ids: ids })).designs;
      ids.forEach(function (i) {
        var s = r[i], d = rows[i];
        if (s && s.state === "running") return;
        delete waiting[i];
        if (d) { d.stash = s; kit.add(kit.clear(d.mark), [state(d)]); if (shown) shown(); }
        if (!s) return;                                    // it was changed meanwhile, and the new version is not in Stash yet
        if (s.state === "done") kit.say(T("In Stash.", "In Stash angekommen."), { act: [T("Open", "Öffnen"), function () { window.open("/images/" + s.image, "_blank", "noopener"); }] }); else kit.say(T("Not added to Stash: ", "Nicht zu Stash hinzugefügt: ") + s.error, { bad: true });
      });
    } catch (e) { waiting = {}; }
  }
  function page(box) {
    line = h("span", { class: "cwg-dim" }); rows = {}; picked = [];
    list = kit.parts.cuts.endless(function (skip) {
      return kit.api("designs", { type: F.type, cat: F.cat, perf: F.perf.length ? F.perf[0].id : null, fav: F.fav, text: F.text.trim(), n: 48, skip: skip }).then(function (r) { line.textContent = kit.many(r.n, T("design", "Design"), T("designs", "Designs")) + (r.hidden ? T(", " + num(r.hidden) + " hidden because one of their pictures may not be used", ", " + num(r.hidden) + " verborgen, weil eines ihrer Bilder nicht verwendet werden darf") : ""); return { n: r.n, step: 48, list: r.designs }; });
    }, tile, T("Nothing saved yet. Take a suggestion with the heart.", "Noch nichts gespeichert. Nimm einen Vorschlag mit dem Herz."), "designs");
    var bar = h("div", { class: "cwg-bar" }), typed = kit.debounce(function () { list.again(); }, 250);
    function filter() {
      kit.clear(bar);
      kit.add(bar, [kit.chips([["", T("All", "Alle")], ["wallpaper", T("Wallpapers", "Wallpaper")], ["caption", T("Captions", "Captions")]], [F.type], function (v) { F.type = v[0]; list.again(); }, { one: true, must: true, cls: "seg" }),
        kit.select(F.cat, [["", T("every category", "jede Kategorie")]].concat(S.lists.cats.map(function (c) { return [c.key, T(c.name, c.name_de)]; })), function (v) { F.cat = v; list.again(); }),
        kit.whoField(F.perf, function (l) { F.perf = l.slice(-1); filter(); list.again(); }, T("performer", "Darsteller")), h("input", { class: "cwg-in", type: "search", placeholder: T("Title or text", "Titel oder Text"), value: F.text, oninput: function (e) { F.text = e.target.value; typed(); } }),
        kit.check(T("favorites", "Favoriten"), F.fav, function (v) { F.fav = v; list.again(); }), line]);
    }
    filter();
    kit.add(box, [bar, list]);
  }
  function foot(bar) {
    var n = picked.length;
    kit.add(bar, n ? [h("button", { class: "cwg-b main", onclick: function () { add(picked.slice()); } }, T("Add " + n + " to Stash", n + " zu Stash")), h("button", { class: "cwg-b", onclick: function () { kit.download(kit.url("zip", { ids: picked.join(",") })); } }, T("Download as ZIP", "Als ZIP herunterladen")), h("button", { class: "cwg-b danger", onclick: function () { remove(picked.slice()); } }, T("Delete", "Löschen")),
      h("button", { class: "cwg-b link far", onclick: function () { picked = []; kit.render(); } }, T("Choose none", "Auswahl aufheben"))]
      : [h("button", { class: "cwg-b main", onclick: function () { kit.go("create"); } }, T("New suggestions", "Neue Vorschläge"))]);
  }
  return { page: page, foot: foot, tick: tick, take: take, ready: ready, add: add, hide: function () { list = line = null; } };
};

window.CwgParts.settings = function (kit) {
  "use strict";

  var h = kit.h, T = kit.T, S = kit.S, num = kit.num, status = null;

  function put(p, text) { kit.set(p).then(function (ok) { if (ok && text !== "") kit.say(text || T("Saved.", "Gespeichert.")); drawStatus(); }); }
  function drawStatus() {
    if (!status) return;
    var st = S.st, c = st.counts, out = Object.keys(c.out).filter(function (k) { return c.out[k]; });
    kit.clear(status);
    kit.add(status, [h("p", { class: "cwg-big" }, num(c.usable), " ", h("small", null, T("pictures may be used", "Bilder dürfen verwendet werden"))),
      out.length > 0 && h("ul", { class: "cwg-dim" }, out.map(function (k) { return h("li", null, num(c.out[k]) + " " + T("left out: ", "ausgelassen: ") + kit.name("out", k)); })),
      h("p", { class: "cwg-dim" }, (c.parts ? num(c.parts) + T(" pictures with known body parts (Beta Safe)", " Bilder mit bekannten Körperteilen (Beta Safe)") : T("No body parts: Beta Safe is not installed or has not looked yet.", "Keine Körperteile: Beta Safe ist nicht installiert oder hat noch nicht gesucht.")) + " · " + (c.poses ? num(c.poses) + T(" with known poses (Tag Review)", " mit bekannten Posen (Tag Review)") : T("no poses: they come from Tag Review.", "keine Posen: Sie kommen von Tag Review."))),
      h("div", { class: "cwg-row" }, h("button", { class: "cwg-b", disabled: st.sync.state === "running", onclick: function () { kit.api("sync", { full: true }).then(kit.tick).catch(kit.oops); } }, T("Read everything again", "Alles neu lesen")),
        h("span", { class: "cwg-dim" }, st.sync.state === "running" ? T("reading … ", "liest … ") + num(st.sync.done) : st.sync.state === "error" ? T("Stash could not be read: ", "Stash konnte nicht gelesen werden: ") + st.sync.error : st.sync.at ? T("last look at Stash: ", "zuletzt in Stash gelesen: ") + new Date(st.sync.at * 1000).toLocaleString() : ""))]);
  }
  function card(title) { return h("div", { class: "cwg-card" }, h("h3", null, title), [].slice.call(arguments, 1)); }
  function filtersCard() {
    var box = h("div", null, "…"), gone = S.st.gone || [];
    kit.api("filters", {}).then(function (r) {
      var mode = { IMAGES: T("pictures", "Bilder"), PERFORMERS: T("performers", "Darsteller"), GALLERIES: T("galleries", "Galerien"), STUDIOS: "Studios", TAGS: "Tags" };
      kit.clear(box);
      if (!r.filters.length) return box.appendChild(h("p", { class: "cwg-dim" }, T("Stash has no saved filter yet.", "In Stash ist noch kein Filter gespeichert.")));
      box.appendChild(kit.chips(r.filters.filter(function (f) { return !f.bad.length; }).map(function (f) { return [f.key, [f.name, h("small", null, " " + mode[f.mode])]]; }), S.st.settings.filters, function (v) { put({ filters: v }, T("Saved. CWG reads Stash again.", "Gespeichert. CWG liest Stash neu.")); }, { cls: "tight" }));
      var bad = r.filters.filter(function (f) { return f.bad.length; });
      if (bad.length) box.appendChild(h("p", { class: "cwg-dim cwg-tip" }, T("Not possible, because of a condition CWG cannot ask Stash: ", "Nicht möglich wegen einer Bedingung, nach der CWG Stash nicht fragen kann: ") + bad.map(function (f) { return f.name + " (" + f.bad.join(", ") + ")"; }).join("; ")));
      if (gone.length) box.appendChild(h("p", { class: "cwg-warn" }, T("A chosen filter no longer exists or has changed, so it gives no pictures: ", "Ein gewählter Filter existiert nicht mehr oder hat sich geändert und liefert deshalb keine Bilder: ") + gone.map(function (k) { var f = r.filters.find(function (x) { return x.key === k; }); return f ? f.name : "#" + k; }).join(", ")));
    }).catch(function (e) { kit.clear(box).appendChild(h("p", { class: "cwg-warn" }, e.message)); });
    return box;
  }
  function folderField() {
    var s = S.st.settings, box = h("div"), i = h("input", { class: "cwg-in full", value: s.folder, placeholder: "/…/CWG", "aria-label": T("Folder", "Ordner"), onchange: function () { put({ folder: i.value }); } });
    kit.add(box, [i]);
    kit.api("folders", {}).then(function (r) {
      kit.add(box, r.folders.length ? h("p", { class: "cwg-dim cwg-tip" }, T("It has to be inside of a library of Stash: ", "Er muss in einer Bibliothek von Stash liegen: "), r.folders.map(function (f) { return h("button", { class: "cwg-b link", onclick: function () { i.value = f + "/CWG"; put({ folder: i.value }); } }, f + "/CWG"); })) : h("p", { class: "cwg-warn" }, T("Stash has no library with pictures.", "Stash hat keine Bibliothek mit Bildern.")));
    }).catch(function () { /* the field works without */ });
    return box;
  }
  function fontsCard() {
    var box = h("div");
    function draw() {
      var L = S.lists, own = L.fonts.filter(function (f) { return f.kind === "own"; });
      kit.clear(box);
      kit.add(box, [h("p", { class: "cwg-dim" }, T("Put TTF or OTF files into this folder on the server: ", "Lege TTF- oder OTF-Dateien in diesen Ordner auf dem Server: "), h("code", null, L.fontdir)), h("div", { class: "cwg-fontlist" }, L.fonts.map(function (f) { return h("img", { src: kit.url("sample", { font: f.key, h: 34, color: "#f5f8fa" }), alt: f.name, title: f.name, loading: "lazy" }); })),
        L.bad_fonts.length > 0 && h("p", { class: "cwg-warn" }, T("Not readable: ", "Nicht lesbar: ") + L.bad_fonts.join(", ")), h("button", { class: "cwg-b", onclick: async function () { try { var r = await kit.api("fonts", {}); L.fonts = r.fonts; L.bad_fonts = r.bad; draw(); kit.say(T("Own fonts: ", "Eigene Schriften: ") + r.fonts.filter(function (f) { return f.kind === "own"; }).length); } catch (e) { kit.oops(e); } } }, T("Look for new fonts", "Nach neuen Schriften suchen")), own.length > 0 && h("span", { class: "cwg-dim" }, " " + num(own.length) + T(" own", " eigene"))]);
    }
    draw();
    return box;
  }
  function page(box) {
    var s = S.st.settings, hide = s.hide, same = h("span", { class: "cwg-dim" });
    function genders() { return kit.chips(S.lists.genders.map(function (k) { return [k, kit.name("gender", k)]; }), S.lists.genders.filter(function (k) { return (hide || S.st.hide).indexOf(k) < 0; }), function (v) { hide = S.lists.genders.filter(function (k) { return v.indexOf(k) < 0; }); put({ hide: hide }); same.textContent = ""; }, { cls: "tight" }); }
    if (hide === null && S.st.tag_review) same.textContent = T("as in Tag Review", "wie in Tag Review");
    status = h("div");
    drawStatus();
    var out = h("textarea", { class: "cwg-in full", rows: 2, value: s.leave_out.join(", "), onchange: function () { put({ leave_out: out.value.split(/[,\n]/).map(function (x) { return x.trim(); }).filter(Boolean) }); } });
    kit.add(box, h("div", { class: "cwg-cards" },
      card(T("Which pictures", "Welche Bilder"), status, h("p", { class: "cwg-dim" }, T("CWG uses pictures with a performer, and those that match one of these saved filters:", "CWG verwendet Bilder mit Darsteller und solche, die zu einem dieser gespeicherten Filter passen:")), filtersCard(),
        kit.field(T("Never with one of these tags (and what is below them)", "Nie mit einem dieser Tags (und was darunter liegt)"), out), kit.field(T("Show performers", "Darsteller zeigen"), h("div", { class: "cwg-row" }, genders(), same)),
        h("p", { class: "cwg-dim cwg-tip" }, T("Always left out: what is private in Tag Review, words about minors or youth, and candid, spy, voyeur and leaked.", "Immer ausgelassen: was in Tag Review privat ist, Wörter über Minderjährige oder Jugend, und Candid, Spy, Voyeur und Leaked."))),
      card(T("Add to Stash", "Zu Stash hinzufügen"), kit.field(T("Folder", "Ordner"), folderField()), kit.field(T("Tag for pictures made by CWG", "Tag für Bilder von CWG"), h("input", { class: "cwg-in full", value: s.tag, onchange: function (e) { put({ tag: e.target.value || "CWG" }); } })),
        kit.check(T("with the performers of the pictures used", "mit den Darstellern der verwendeten Bilder"), s.add_people, function (v) { put({ add_people: v }); }), kit.field(T("Links to the pictures used start with", "Links zu den verwendeten Bildern beginnen mit"), h("input", { class: "cwg-in full", value: s.link, placeholder: location.origin, onchange: function (e) { put({ link: e.target.value }); } })),
        h("p", { class: "cwg-dim cwg-tip" }, T("Pictures made by CWG are never used for new designs.", "Bilder von CWG werden nie für neue Designs verwendet."))),
      card(T("Files", "Dateien"), kit.field(T("Format", "Format"), kit.chips([["jpeg", "JPEG"], ["png", "PNG"], ["webp", "WebP"]], [s.format], function (v) { put({ format: v[0] }, ""); }, { one: true, must: true, cls: "seg" })), kit.slider(T("Quality", "Qualität"), s.quality, 60, 100, 1, function () { /* at the end */ }, { done: function (v) { put({ quality: v }, ""); } }),
        kit.field(T("{you} in texts stands for", "{you} in Texten steht für"), h("input", { class: "cwg-in full", value: s.you, placeholder: "you", onchange: function (e) { put({ you: e.target.value }); } })),
        s.sizes.length > 0 && kit.field(T("My formats", "Meine Formate"), h("div", { class: "cwg-row" }, s.sizes.map(function (x, i) { return kit.chosen({ name: x[0] }, function () { kit.set({ sizes: S.st.settings.sizes.filter(function (_, j) { return j !== i; }) }).then(kit.render); }); })))),
      card(T("Cutouts", "Freisteller"), h("p", null, num(S.st.cuts.n) + T(" stored, ", " gespeichert, ") + kit.bytes(S.st.cuts.bytes)), kit.slider(T("Room at most", "Platz höchstens"), s.cut_gb, 1, 100, 1, function () { /* at the end */ }, { show: function (v) { return v + " GB"; }, done: function (v) { put({ cut_gb: v }, ""); } }),
        h("p", { class: "cwg-dim cwg-tip" }, T("When it is full, those go first that were not used for the longest time. Corrected ones and those in saved designs stay.", "Ist er voll, gehen zuerst die am längsten nicht benutzten. Korrigierte und solche in gespeicherten Designs bleiben.")),
        kit.slider(T("Processor cores", "Prozessorkerne"), s.threads, 1, Math.max(8, s.threads), 1, function () { /* at the end */ }, { done: function (v) { put({ threads: v }, T("Saved. It holds from the next start of the outline finder.", "Gespeichert. Es gilt ab dem nächsten Start der Umriss-Suche.")); } })),
      card(T("Fonts", "Schriften"), fontsCard()),
      h("p", { class: "cwg-dim" }, "CWG " + S.st.version)));
  }
  return { page: page, tick: drawStatus, hide: function () { status = null; } };
};
