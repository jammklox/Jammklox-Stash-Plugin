/* Tag Review - People: name somebody once on all their pictures, and show the AI performers it has never seen. */
(window.TagReviewParts = window.TagReviewParts || {}).people = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var o = Object.assign({ view: "unknown", least: 2, tiles: "faces", picture: "empty" }, kit.store("people") || {});
  var d = null, list = [], busy = false, req = 0, one = null, off = {}, name = null, star = null, foot = null, chosen = {}, scroll = 0, eye = null, timer = null;

  function set(x) { Object.assign(o, x); kit.store("people", o); }
  /* Faces are cut out of whole pictures: load only what is on the screen. */
  function lazy(x, size) {
    var el = h("span", { class: "tgr-lazy", style: "width:" + size + "px;height:" + size + "px" });
    if (!window.IntersectionObserver) return kit.face(x, x, size) || el;
    if (!eye) eye = new IntersectionObserver(function (l) { l.forEach(function (e) { if (e.isIntersecting && e.target._show) { e.target._show(); e.target._show = null; eye.unobserve(e.target); } }); }, { rootMargin: "300px" });
    el._show = function () { var f = kit.face(x, x, size); if (f) el.appendChild(f); };
    eye.observe(el);
    return el;
  }

  // ------------------------------------------------------------ the list
  async function load(more) {
    var my = ++req, soft = more === "soft", from = more === true ? list.length : 0;
    clearTimeout(timer); busy = true;
    if (!more) { list = []; d = null; if (!one) kit.draw("people"); }
    try {
      var r = await (o.view === "faces" ? kit.api("persons.faceless", { skip: from, n: soft ? Math.max(24, list.length) : 24 }) : kit.api("persons.table", { least: o.least, skip: from, n: soft ? Math.max(80, list.length) : 80, hidden: o.view === "hidden", filter: kit.keysOf(S.filter) }));
      if (my !== req) return;
      d = r; list = more === true ? list.concat(r.list) : r.list;
      if (r.sorting) timer = setTimeout(function () { if (S.tab === "people" && S.root) load("soft"); }, 2500);       // new names or an undo: who is who is worked out again
      if (o.view === "faces" && !soft) r.list.forEach(function (x) { if (x.sure && x.faces.length) chosen[x.id] = x.faces[0].face; });
    } catch (e) { if (my === req) kit.oops(e); }
    if (my === req) { busy = false; if (!one) kit.draw("people"); }
  }
  function view(v) { set({ view: v }); one = null; chosen = {}; load(); }

  function page(box) {
    if (one) return person(box);
    box.appendChild(h("div", { class: "tgr-bar" },
      kit.field(T("Show", "Zeigen"), h("div", { class: "tgr-seg" }, [["unknown", T("Unknown people", "Unbekannte Personen")], ["faces", T("Performers without a face", "Darsteller ohne Gesicht")], ["hidden", T("Not interesting", "Uninteressante")]].map(function (v) {
        return h("button", { class: o.view === v[0] ? "on" : "", "aria-pressed": String(o.view === v[0]), onclick: function () { view(v[0]); } }, v[1]);
      }))),
      o.view === "unknown" && kit.field(T("Seen in at least", "Gesehen in mindestens"), kit.select(String(o.least), [["1", T("1 picture", "1 Bild")], ["2", T("2 pictures", "2 Bildern")], ["5", T("5 pictures", "5 Bildern")], ["10", T("10 pictures", "10 Bildern")]], function (v) { set({ least: +v }); load(); })),
      o.view !== "faces" && kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()),
      h("p", { class: "tgr-dim self grow" }, o.view === "faces" ? T("The AI recognizes a performer by the face. These have no picture in Stash, or none with a face it could use. Choose the face that shows them.", "Die KI erkennt Darsteller am Gesicht. Diese haben in Stash kein Bild oder keines mit brauchbarem Gesicht. Wähle das Gesicht, das sie zeigt.")
        : o.view === "hidden" ? T("People you did not want to see here.", "Personen, die du hier nicht sehen wolltest.") : T("People without a name, the most frequent first. Click one to name all their pictures at once.", "Personen ohne Namen, die häufigsten zuerst. Klicke eine an, um alle ihre Bilder auf einmal zu benennen."))));
    var note = o.view !== "faces" && kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    if (d && d.sorting) box.appendChild(h("div", { class: "tgr-hint tgr-dim" }, T("The AI is comparing the faces again. This list changes in a moment.", "Die KI vergleicht die Gesichter neu. Diese Liste ändert sich gleich.")));
    foot = null;
    if (!d) return box.appendChild(h("div", { class: "tgr-empty" }, busy ? T("Loading …", "Lädt …") : ""));
    if (o.view === "faces") return faceless(box);
    if (!list.length) box.appendChild(h("div", { class: "tgr-empty" }, o.view === "hidden" ? T("Nobody is hidden.", "Niemand ist ausgeblendet.") : [h("p", null, T("Nobody unknown was seen this often.", "Niemand Unbekanntes wurde so oft gesehen.")), h("p", { class: "tgr-dim" }, T("Every scanned picture can bring new faces.", "Jedes gescannte Bild kann neue Gesichter bringen."))]));
    else box.appendChild(h("div", { class: "tgr-folk" }, list.map(function (x) {
      var g = x.guess[0];
      return h("button", { onclick: function () { open(x); } }, lazy(x, 132), h("b", null, kit.many(x.n, T("picture", "Bild"), T("pictures", "Bilder"))),
        g ? h("span", { class: "tgr-maybe" }, kit.mug(g.id, 56), h("small", { text: T("maybe ", "vielleicht ") + g.name + " " + kit.pc(g.p) + " %" })) : h("small", { text: "\u00a0" }));
    })));
    kit.add(box, more(d.total));
  }
  function more(total) {
    return list.length < total && h("div", { class: "tgr-turn" }, h("button", { class: "tgr-b", disabled: busy, onclick: function () { load(true); } }, T("Show more", "Mehr zeigen")), h("span", { class: "tgr-dim" }, T(num(list.length) + " of " + num(total), num(list.length) + " von " + num(total))));
  }

  // ------------------------------------------------------------ one unknown person
  async function open(x) {
    one = { face: x.face, head: x, d: null }; off = {}; name = null; star = null; scroll = window.scrollY;
    kit.draw("people"); scrollTo(0, 0);
    try {
      var r = await kit.api("persons.one", { face: x.face });
      if (!one || one.face !== x.face) return;
      one.d = r; star = r.best;
      r.list.forEach(function (t, i) { if (!t.sure) off[i] = true; });
    } catch (e) { one = null; kit.oops(e); }
    kit.draw("people");
  }
  function close() { one = null; kit.draw("people"); scrollTo(0, scroll); }           // back to the same place in the list
  function names(q, from) {
    return kit.people(q, from).then(function (l) {
      var end = l.more;
      if (q && !from && !l.some(function (p) { return p.name.toLowerCase() === q.toLowerCase(); })) { l = l.concat([{ id: 0, name: q, note: T("create in Stash", "in Stash anlegen") }]); l.more = end && false; }
      return l;
    });
  }
  function person(box) {
    var r = one.d, x = one.head;
    if (!r) return box.appendChild(h("div", { class: "tgr-empty" }, T("Loading …", "Lädt …")));
    function pick(p) { name = { id: p.id, name: p.name }; kit.draw("people"); }
    box.appendChild(h("div", { class: "tgr-bar who" }, h("button", { class: "tgr-b self", onclick: close }, "‹ ", T("All people", "Alle Personen")), kit.face(x, x, 84),
      h("div", { class: "grow" }, h("div", { class: "tgr-row2" }, name && name.id > 0 && kit.mug(name.id, 84), h("b", { class: "tgr-what" }, name ? name.name : T("Who is this?", "Wer ist das?")), name && !name.id && h("span", { class: "tgr-dim" }, T("(new in Stash)", "(neu in Stash)")),
        kit.picker(name ? T("Another name …", "Anderer Name …") : T("Type a name …", "Namen eintippen …"), names, pick),
        r.guess.map(function (g) { return h("button", { class: "tgr-opt name" + (name && name.id === g.id ? " on" : ""), onclick: function () { pick(g); } }, kit.mug(g.id, 72), g.name, h("small", { text: " " + (g.p < 1 ? "<1" : kit.pc(g.p)) + " %" })); })),
        h("div", { class: "tgr-row2" }, h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o.picture !== "no", onchange: function (e) { set({ picture: e.target.checked ? "empty" : "no" }); } }), T("Use the starred face as their picture in Stash, if they have none", "Das Gesicht mit Stern als Bild in Stash nehmen, falls sie keines haben")))),
      kit.field(T("Show", "Zeigen"), h("div", { class: "tgr-seg" }, [["faces", T("faces", "Gesichter")], ["whole", T("whole pictures", "ganze Bilder")]].map(function (v) { return h("button", { class: o.tiles === v[0] ? "on" : "", onclick: function () { set({ tiles: v[0] }); kit.draw("people"); } }, v[1]); }))),
      h("button", { class: "tgr-b self", onclick: function () { hide(!r.hidden); } }, r.hidden ? T("Show again in the list", "Wieder in der Liste zeigen") : T("Not interesting", "Uninteressant"))));
    function group(sure) {
      return h("div", { class: "tgr-folk pick " + o.tiles }, r.list.map(function (t, i) {
        if (t.sure !== sure) return null;
        var el = h("div", { class: "tgr-one1" + (off[i] ? "" : " yes"), role: "checkbox", tabindex: "0", "aria-checked": String(!off[i]), onclick: function (e) { if (e.ctrlKey || e.metaKey) return window.open(kit.link(t), "_blank"); flip(); }, onkeydown: function (e) { if (e.key === " ") { flip(); e.preventDefault(); } } },
          o.tiles === "faces" ? lazy(t, 132) : h("span", { class: "tgr-whole", style: "aspect-ratio:" + kit.aspect(t) }, kit.still(t)), h("span", { class: "tgr-tick", "aria-hidden": "true" }),
          t.faces.length > 1 && h("span", { class: "tgr-stack" }, "×" + t.faces.length),
          h("button", { class: "tgr-star" + (star === t.face ? " on" : ""), title: T("Use this face as their picture in Stash", "Dieses Gesicht als Bild in Stash nehmen"), onclick: function (e) { e.stopPropagation(); star = t.face; box.querySelectorAll(".tgr-star.on").forEach(function (b) { b.classList.remove("on"); }); e.currentTarget.classList.add("on"); } }, kit.icon("Star", "★")),
          h("button", { class: "tgr-zoom", title: T("Large view", "Große Ansicht"), onclick: function (e) { e.stopPropagation(); kit.zoom(t); } }, kit.icon("MagnifyingGlassPlus", "+")));
        function flip() { off[i] = !off[i]; el.classList.toggle("yes", !off[i]); el.setAttribute("aria-checked", String(!off[i])); paint(); }
        return el;
      }));
    }
    box.appendChild(group(true));
    if (r.list.some(function (t) { return !t.sure; })) kit.add(box, [h("h3", { class: "tgr-sub" }, T("Perhaps the same person", "Vielleicht dieselbe Person")), h("p", { class: "tgr-dim" }, T("Tick them if they are. What stays unticked here says nothing.", "Hake sie an, wenn es stimmt. Was hier leer bleibt, sagt nichts aus.")), group(false)]);
    foot = h("div", { class: "tgr-foot" });
    box.appendChild(foot);
    paint();
  }
  function picked() { return one && one.d ? one.d.list.filter(function (t, i) { return !off[i]; }) : []; }
  function paint() {
    if (!foot || !one || !one.d) return;
    var l = picked(), n = l.reduce(function (a, t) { return a + t.faces.length; }, 0), no = one.d.list.filter(function (t, i) { return t.sure && off[i]; }).length;
    kit.add(kit.clear(foot), [h("button", { class: "tgr-b main", disabled: !name || !l.length || busy, onclick: save }, name ? T("Name " + kit.many(n, "picture", "pictures") + " “" + name.name + "” ", kit.many(n, "Bild", "Bilder") + " „" + name.name + "“ nennen ") : T("Choose a name first ", "Erst einen Namen wählen "), h("kbd", null, "Enter")),
      h("button", { class: "tgr-b", onclick: all }, T("All / none ", "Alle / keine "), h("kbd", null, "A")), no > 0 && name && h("span", { class: "tgr-dim" }, T("The " + num(no) + " unticked ones count as “not " + name.name + "”.", "Die " + num(no) + " nicht angehakten gelten als „nicht " + name.name + "“.")), kit.undoButton()]);
  }
  function all() { var on = picked().length === 0; one.d.list.forEach(function (t, i) { off[i] = on ? !t.sure : true; }); kit.draw("people"); }
  async function save() {
    var l = picked(), r = one && one.d;
    if (!r || !name || !l.length || busy) return;
    function ids(x) { return x.reduce(function (a, t) { return a.concat(t.faces); }, []); }
    busy = true; paint(); S.pending++;
    try {
      var a = await kit.api("persons.name", { yes: ids(l), no: ids(r.list.filter(function (t, i) { return t.sure && off[i]; })), perf: name.id || null, name: name.id ? null : name.name, picture: o.picture === "no" ? null : star });
      kit.say(T(a.perf.name + ": " + kit.many(a.named, "picture", "pictures") + " named.", a.perf.name + ": " + kit.many(a.named, "Bild", "Bilder") + " benannt."), true);
      list = list.filter(function (x) { return x.face !== one.face; }); if (d) d.total--;
      busy = false; close(); load("soft");
    } catch (e) { busy = false; paint(); kit.oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message)); }
    S.pending--;
  }
  async function hide(on) {
    try { await kit.api("persons.hide", { face: one.face, on: on }); list = list.filter(function (x) { return x.face !== one.face; }); if (d) d.total--; close(); load("soft"); } catch (e) { kit.oops(e); }
  }

  // ------------------------------------------------------------ performers without a face
  function faceless(box) {
    var ready = list.filter(function (x) { return x.faces.length; }), rest = list.filter(function (x) { return !x.faces.length; });
    if (!d.total) return box.appendChild(h("div", { class: "tgr-empty" }, T("The AI knows a face of all " + num(d.all) + " performers.", "Die KI kennt von allen " + num(d.all) + " Darstellern ein Gesicht.")));
    box.appendChild(h("div", { class: "tgr-folk rows" }, ready.map(function (x) {
      var line = h("div", { class: "tgr-lineup" });
      function draw() {
        kit.clear(line);
        x.faces.forEach(function (f) {
          var on = chosen[x.id] === f.face;
          line.appendChild(h("button", { class: on ? "on" : "", "aria-pressed": String(on), title: T("This is " + x.name, "Das ist " + x.name), onclick: function (e) { if (e.ctrlKey || e.metaKey) return window.open(kit.link(f), "_blank"); if (on) delete chosen[x.id]; else chosen[x.id] = f.face; draw(); paintFaces(); }, ondblclick: function () { kit.zoom(f); } }, lazy(f, 92)));
        });
      }
      draw();
      return h("div", { class: "tgr-card" }, h("div", { class: "tgr-row2" }, h("a", { href: "/performers/" + x.id, target: "_blank", rel: "noopener" }, h("b", { text: x.name })), h("span", { class: "tgr-dim" }, kit.many(x.used, T("picture or scene", "Bild oder Szene"), T("pictures and scenes", "Bilder und Szenen")), x.known ? T(" · recognized, but no picture in Stash", " · wird erkannt, hat aber kein Bild in Stash") : ""), !x.sure && h("span", { class: "tgr-warn" }, T("not sure which one", "nicht sicher, welches"))), line);
    })));
    if (rest.length) box.appendChild(h("div", { class: "tgr-card" }, h("h3", null, T("Nothing to choose from yet", "Noch nichts zur Auswahl")), h("p", { class: "tgr-dim" }, T("None of their pictures has been scanned, or no clear face was found in them.", "Noch keines ihrer Bilder wurde gescannt, oder es war kein klares Gesicht darin.")),
      h("div", { class: "tgr-chips" }, rest.map(function (x) { return h("a", { class: "tgr-fact", href: "/performers/" + x.id, target: "_blank", rel: "noopener" }, x.name, h("small", { text: " " + num(x.used) })); })),
      h("button", { class: "tgr-b", onclick: function () { S.scan = Object.assign({}, S.scan, { filter: [{ id: "=faceless", name: "", mode: "" }], order: "random", look: true }); kit.store("scan", S.scan); kit.go("scan"); } }, T("Scan their pictures …", "Ihre Bilder scannen …"))));
    kit.add(box, more(d.total));
    foot = h("div", { class: "tgr-foot" });
    box.appendChild(foot);
    paintFaces();
  }
  function paintFaces() {
    var n = Object.keys(chosen).length;
    if (!foot) return;
    kit.add(kit.clear(foot), [h("button", { class: "tgr-b main", disabled: !n || busy, onclick: saveFaces }, T("Save " + kit.many(n, "face", "faces") + " ", kit.many(n, "Gesicht", "Gesichter") + " speichern "), h("kbd", null, "Enter")),
      kit.select(o.picture, [["empty", T("also as picture in Stash, where there is none", "auch als Bild in Stash, wo keines ist")], ["always", T("also as picture in Stash, always", "auch als Bild in Stash, immer")], ["no", T("only for the AI", "nur für die KI")]], function (v) { set({ picture: v }); }), kit.undoButton(),
      h("span", { class: "grow" }), h("span", { class: "tgr-dim" }, T(num(d.total) + " of " + num(d.all) + " performers have no usable picture", num(d.total) + " von " + num(d.all) + " Darstellern haben kein brauchbares Bild"))]);
  }
  async function saveFaces() {
    var l = Object.keys(chosen).map(function (p) { return { perf: +p, face: chosen[p] }; });
    if (!l.length || busy) return;
    busy = true; paintFaces(); S.pending++;
    try {
      await kit.api("persons.faces", { list: l, picture: o.picture });
      kit.say(T(kit.many(l.length, "face", "faces") + " saved. The AI compares all pictures with them now.", kit.many(l.length, "Gesicht", "Gesichter") + " gespeichert. Die KI vergleicht jetzt alle Bilder damit."), true);
      chosen = {}; busy = false; load();
    } catch (e) { busy = false; paintFaces(); kit.oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message)); }
    S.pending--;
  }
  return {
    load: function () { one = null; chosen = {}; load(); }, again: function () { one = null; chosen = {}; load(); }, page: page, hide: function () { foot = null; if (eye) { eye.disconnect(); eye = null; } },
    key: function (k) {
      if (k === "enter") { if (one) save(); else if (o.view === "faces") saveFaces(); else return false; } else if (k === "a" && one && one.d) all(); else if (k === "escape" && one) close(); else return false;
      return true;
    }
  };
};
