/* Tag Review - Galleries: loose pictures that look like one set, to be made into a gallery. */
(window.TagReviewParts = window.TagReviewParts || {}).galleries = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var o = Object.assign({ order: "size", perf: null, people: true, tag: false, copies: true }, kit.store("galleries") || {});
  var d = null, list = [], busy = false, req = 0, one = null, off = {}, plus = {}, f = null, foot = null, timer = null, root = null, scroll = 0;

  function set(x) { Object.assign(o, x); kit.store("galleries", o); load(); }
  async function load(more) {
    var my = ++req, again = more === "again";
    clearTimeout(timer); busy = true;
    if (more !== true && more !== "poll") { list = again ? list : []; if (!one && !again) { d = null; kit.draw("galleries"); } }
    try {
      var r = await kit.api("galleries.list", { order: o.order, perf: o.perf && o.perf.id, skip: more === true ? list.length : 0, n: more === "poll" ? Math.max(24, list.length) : 24, again: again, filter: kit.keysOf(S.filter) });
      if (my !== req) return;
      d = r; list = more === true ? list.concat(r.list) : r.list;
      if (r.work && !r.work.error) timer = setTimeout(function () { if (S.tab === "galleries" && S.root) load("poll"); }, 1500);
    } catch (e) { if (my === req) kit.oops(e); }
    if (my === req) { busy = false; if (!one) kit.draw("galleries"); }
  }
  function working() {
    var w = d && d.work;
    if (!w) return null;
    if (w.error) return h("span", { class: "tgr-warn" }, T("Looking for sets failed: ", "Die Suche nach Sets ist fehlgeschlagen: ") + w.error);
    return [h("progress", { max: 1, value: w.part }), h("span", null, T("Looking for sets: ", "Sucht nach Sets: "), { "pictures without a gallery": T("pictures without a gallery", "Bilder ohne Galerie"), fingerprints: T("comparing fingerprints", "vergleicht Fingerabdrücke"), names: T("file names", "Dateinamen"), sets: T("putting them together", "stellt sie zusammen") }[w.step] || "…")];
  }

  function page(box) {
    root = box;
    if (one) return detail(box);
    box.appendChild(h("div", { class: "tgr-bar" },
      kit.field(T("Order", "Reihenfolge"), kit.select(o.order, [["size", T("biggest first", "größte zuerst")], ["sure", T("surest first", "sicherste zuerst")], ["new", T("newest first", "neueste zuerst")]], function (v) { set({ order: v }); })),
      kit.field(T("Performer", "Darsteller"), o.perf ? h("button", { class: "tgr-chip who", onclick: function () { set({ perf: null }); } }, o.perf.name, " ✕") : kit.picker(T("anybody", "alle"), kit.people, function (p) { set({ perf: { id: p.id, name: p.name } }); })),
      kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()),
      h("p", { class: "tgr-dim self grow" }, T("Pictures that are in no gallery, but show the same person, clothes and place. Click a set to look at it. Nothing is created before that.", "Bilder, die in keiner Galerie sind, aber dieselbe Person, Kleidung und Umgebung zeigen. Klicke ein Set an, um es anzusehen. Vorher wird nichts angelegt."))));
    var note = kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    if (d && d.work) box.appendChild(h("div", { class: "tgr-many" }, working()));
    if (!d) return box.appendChild(h("div", { class: "tgr-empty" }, T("Loading …", "Lädt …")));
    if (!list.length) {
      if (!d.work) box.appendChild(h("div", { class: "tgr-empty" }, h("p", null, T("No sets found.", "Keine Sets gefunden.")), h("p", { class: "tgr-dim" }, T(num(d.scanned) + " pictures and scenes are scanned so far. Sets are found among scanned pictures.", "Bisher sind " + num(d.scanned) + " Bilder und Szenen gescannt. Sets werden unter gescannten Bildern gefunden.")),
        h("button", { class: "tgr-b", onclick: function () { load("again"); } }, T("Look again", "Nochmal suchen"))));
      return;
    }
    box.appendChild(h("div", { class: "tgr-sets" }, list.map(function (x) {
      return h("button", { class: "tgr-set", onclick: function () { open(x.key); } }, h("span", { class: "tgr-strip" }, x.show.map(function (p) { return h("span", { style: "flex:" + kit.aspect(p) + " 1 0" }, kit.still(p)); })),
        h("span", { class: "tgr-row2" }, h("b", null, kit.many(x.n, T("picture", "Bild"), T("pictures", "Bilder"))), x.people.map(function (p) { return h("span", { class: "tgr-fact" }, p.name); }), x.tags.map(function (t) { return h("span", { class: "tgr-dim" }, t); })));
    })));
    kit.add(box, h("div", { class: "tgr-turn" }, list.length < d.total && h("button", { class: "tgr-b", disabled: busy, onclick: function () { load(true); } }, T("Show more", "Mehr zeigen")),
      h("span", { class: "tgr-dim" }, T(num(d.total) + " sets with " + num(d.pictures) + " pictures", num(d.total) + " Sets mit " + num(d.pictures) + " Bildern")), !d.work && h("button", { class: "tgr-b link", onclick: function () { load("again"); } }, T("look again", "nochmal suchen"))));
  }

  async function open(key) {
    if (!one) scroll = window.scrollY;
    one = { key: key, d: null }; off = {}; plus = {}; f = null;
    kit.draw("galleries"); scrollTo(0, 0);
    try {
      var r = await kit.api("galleries.one", { key: key });
      if (!one || one.key !== key) return;
      one.d = r;
      f = { title: r.title, perfs: r.people.filter(function (p) { return p.n >= 0.5 * r.items.length; }).map(function (p) { return { id: p.id, name: p.name }; }), tags: r.tags.map(function (t) { return { id: t.id, name: t.name, on: t.share >= 80 }; }), into: null };
    } catch (e) { one = null; kit.oops(e); }
    kit.draw("galleries");
  }
  function close() { one = null; kit.draw("galleries"); scrollTo(0, scroll); }        // back to the same place in the list
  function rows() {
    var r = one.d;
    return r.items.filter(function (x) { return !off[x.row]; }).concat(r.more.filter(function (x) { return plus[x.row]; })).map(function (x) { return x.row; });
  }
  function tile(x, on, flip) {
    var el = h("div", { class: "tgr-one1" + (on() ? " yes" : ""), role: "checkbox", tabindex: "0", "aria-checked": String(on()), onclick: function (e) { if (e.ctrlKey || e.metaKey) return window.open(kit.link(x), "_blank"); go(); }, onkeydown: function (e) { if (e.key === " ") { go(); e.preventDefault(); } } },
      h("span", { class: "tgr-whole", style: "aspect-ratio:" + kit.aspect(x) }, kit.still(x)), h("span", { class: "tgr-tick", "aria-hidden": "true" }), x.p !== undefined && h("span", { class: "tgr-badge" }, x.p + " %"),
      h("button", { class: "tgr-zoom", title: T("Large view", "Große Ansicht"), onclick: function (e) { e.stopPropagation(); kit.zoom(x); } }, kit.icon("MagnifyingGlassPlus", "+")));
    function go() { flip(); el.classList.toggle("yes", on()); el.setAttribute("aria-checked", String(on())); paint(); }
    return el;
  }
  function detail(box) {
    var r = one.d;
    if (!r) return box.appendChild(h("div", { class: "tgr-empty" }, T("Loading …", "Lädt …")));
    function chips(l, cls) { return l.map(function (p) { return h("button", { class: "tgr-chip " + (cls || ""), title: T("Remove", "Entfernen"), onclick: function () { l.splice(l.indexOf(p), 1); kit.draw("galleries"); } }, p.name, " ✕"); }); }
    box.appendChild(h("div", { class: "tgr-bar" }, h("button", { class: "tgr-b self", onclick: close }, "‹ ", T("All sets", "Alle Sets")),
      f.into ? kit.field(T("Add to the gallery", "Zur Galerie hinzufügen"), h("button", { class: "tgr-chip", title: T("Make a new gallery instead", "Doch eine neue Galerie anlegen"), onclick: function () { f.into = null; kit.draw("galleries"); } }, f.into.title, " ✕"), "grow")
        : [kit.field(T("Title of the new gallery", "Titel der neuen Galerie"), h("input", { class: "tgr-in full", type: "text", value: f.title, maxlength: 250, oninput: function (e) { f.title = e.target.value; paint(); }, onkeydown: function (e) { if (e.key === "Enter") { e.stopPropagation(); save(); } } }), "grow"),
          kit.field(T("Performers", "Darsteller"), h("div", { class: "tgr-chips" }, chips(f.perfs, "who"), kit.picker(T("+ performer", "+ Darsteller"), kit.people, function (p) { if (!f.perfs.some(function (y) { return y.id === p.id; })) f.perfs.push({ id: p.id, name: p.name }); kit.draw("galleries"); }))),
          kit.field(T("Or add them to an existing gallery", "Oder zu einer vorhandenen Galerie"), kit.picker(T("choose …", "auswählen …"), function (q) { return kit.api("galleries.own", { q: q }).then(function (l) { return l.list.map(function (g) { return { id: g.id, name: g.title, note: num(g.count) }; }); }); }, function (g) { f.into = { id: g.id, title: g.name }; kit.draw("galleries"); }))]));
    if (r.like && !f.into) box.appendChild(h("div", { class: "tgr-hint" }, h("span", null, T("These look like the pictures in the gallery ", "Diese sehen aus wie die Bilder in der Galerie "), h("b", { text: r.like.title }), ". ", h("button", { class: "tgr-b link tight", onclick: function () { f.into = r.like; kit.draw("galleries"); } }, T("Add them there", "Dort hinzufügen")))));
    if (!f.into) box.appendChild(h("div", { class: "tgr-hint" }, h("span", { class: "tgr-chips" }, h("span", { class: "tgr-lab self" }, T("Tags for the gallery", "Tags für die Galerie")), f.tags.map(function (t) { return h("button", { class: "tgr-opt" + (t.on ? " on" : ""), "aria-pressed": String(!!t.on), onclick: function (e) { t.on = !t.on; e.currentTarget.classList.toggle("on", t.on); } }, t.name); }),
      kit.picker(T("+ tag", "+ Tag"), function (q) { return kit.search(S.st.tags, q); }, function (t) { var was = f.tags.find(function (y) { return y.id === t.id; }); if (was) was.on = true; else f.tags.push({ id: t.id, name: t.name, on: true }); kit.draw("galleries"); }))));
    box.appendChild(h("div", { class: "tgr-folk pick whole" }, r.items.map(function (x) { return tile(x, function () { return !off[x.row]; }, function () { off[x.row] = !off[x.row]; }); })));
    if (r.more.length) kit.add(box, [h("h3", { class: "tgr-sub" }, T("Perhaps these belong to it as well", "Vielleicht gehören diese auch dazu")), h("div", { class: "tgr-folk pick whole" }, r.more.map(function (x) { return tile(x, function () { return !!plus[x.row]; }, function () { plus[x.row] = !plus[x.row]; }); }))]);
    foot = h("div", { class: "tgr-foot" });
    box.appendChild(foot);
    paint();
  }
  function paint() {
    if (!foot || !one || !one.d) return;
    var n = rows().length, who = f.perfs.map(function (p) { return p.name; }).join(", ");
    kit.add(kit.clear(foot), [h("button", { class: "tgr-b main", disabled: busy || !n || !f.into && !f.title.trim(), onclick: save }, f.into ? T("Add " + kit.many(n, "picture", "pictures") + " ", kit.many(n, "Bild", "Bilder") + " hinzufügen ") : T("Create a gallery with " + kit.many(n, "picture", "pictures") + " ", "Galerie mit " + kit.many(n, "Bild", "Bildern") + " anlegen "), h("kbd", null, "Enter")),
      !f.into && f.perfs.length > 0 && h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o.people, onchange: function (e) { o.people = e.target.checked; kit.store("galleries", o); } }), T("Also name " + who + " on every picture", "Auch auf jedem Bild " + who + " eintragen")),
      !f.into && f.tags.length > 0 && h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o.tag, onchange: function (e) { o.tag = e.target.checked; kit.store("galleries", o); } }), T("Also tag every picture", "Auch jedes Bild taggen")),
      h("button", { class: "tgr-b", title: T("These pictures are not proposed as a set again.", "Diese Bilder werden nicht wieder als Set vorgeschlagen."), onclick: no }, T("Not a set ", "Kein Set "), h("kbd", null, "N")),
      h("button", { class: "tgr-b", onclick: function () { var none = !one.d.items.every(function (x) { return off[x.row]; }); one.d.items.forEach(function (x) { off[x.row] = none; }); kit.draw("galleries"); } }, T("All / none ", "Alle / keine "), h("kbd", null, "A")), kit.undoButton()]);
  }
  /* The next set comes up by itself. */
  function next() {
    var i = list.findIndex(function (x) { return x.key === one.key; }), n = list[i + 1] || list[i - 1];
    if (d && i >= 0) { d.total--; d.pictures -= list[i].n; }
    list = list.filter(function (x) { return x.key !== one.key; });
    if (n) open(n.key); else { one = null; load(); }
  }
  async function send(name, body, done) {
    if (busy) return;
    busy = true; paint(); S.pending++;
    try { var r = await kit.api(name, body); busy = false; done(r); next(); kit.refresh(); } catch (e) { busy = false; paint(); kit.oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message)); }
    S.pending--;
  }
  function save() {
    if (!one || !one.d || !rows().length || !f.into && !f.title.trim()) return;
    send("galleries.save", f.into ? { key: one.key, rows: rows(), gallery: f.into.id } : { key: one.key, rows: rows(), title: f.title, perfs: f.perfs.map(function (p) { return p.id; }), tags: f.tags.filter(function (t) { return t.on; }).map(function (t) { return t.id; }), people: o.people, tag: o.tag },
      function (r) { kit.say(T("“" + r.title + "”: " + kit.many(r.pictures, "picture", "pictures") + ".", "„" + r.title + "“: " + kit.many(r.pictures, "Bild", "Bilder") + "."), true); });
  }
  function no() { if (one && one.d) send("galleries.no", { key: one.key }, function () { kit.say(T("Not a set.", "Kein Set."), true); }); }
  return {
    load: function () { one = null; load(); }, again: function () { one = null; load(); }, page: page, hide: function () { foot = root = null; },
    key: function (k) {
      if (!one || !one.d) return false;
      if (k === "enter") save(); else if (k === "n") no(); else if (k === "a") { foot.querySelectorAll("button")[2].click(); } else if (k === "escape") close(); else return false;
      return true;
    }
  };
};
