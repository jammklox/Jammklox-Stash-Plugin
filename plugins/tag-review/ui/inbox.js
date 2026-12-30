/* Tag Review - the Inbox: what is new in Stash, with everything the AI is sure about already ticked. */
(window.TagReviewParts = window.TagReviewParts || {}).inbox = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var o = Object.assign({ order: "new", kind: "" }, kit.store("inbox") || {});
  var d = null, items = [], sel = {}, start = {}, extra = {}, who = {}, skip = [], req = 0, busy = false, root = null, foot = null, timer = null;

  function key(t) { return (t.perf ? "p" : "t") + t.id; }                 // tags and performers have the same numbers
  function room() { var w = S.root ? S.root.clientWidth : 1600; return Math.max(6, Math.floor(w / 330) * Math.max(2, Math.round(innerHeight / 520))); }

  async function load() {
    var my = ++req;
    clearTimeout(timer); busy = true; paintFoot();
    try {
      var r = await kit.api("inbox.page", { order: o.order, kind: o.kind === "" ? null : +o.kind, n: room(), skip: skip, filter: kit.keysOf(S.filter) });
      if (my !== req) return;
      d = r; items = r.items; sel = {}; start = {}; extra = {}; who = {};
      items.forEach(function (x) {
        sel[x.row] = {}; extra[x.row] = []; who[x.row] = {};
        x.tags.forEach(function (t) { if (t.p >= 75) sel[x.row][key(t)] = true; });
        start[x.row] = Object.assign({}, sel[x.row]);
        x.who.faces.forEach(function (f) { var c = f.cand[0]; if (!f.perf && c && c.p >= 75) who[x.row][f.face] = { id: c.id, name: c.name, p: c.p }; });
      });
    } catch (e) { if (my === req) kit.oops(e); }
    if (my !== req) return;
    busy = false;
    kit.draw("inbox");
    if (d && d.waiting && !items.length) timer = setTimeout(function () { if (S.tab === "inbox" && !busy && !items.length) load(); }, 5000);
  }
  function set(x) { Object.assign(o, x); kit.store("inbox", o); skip = []; load(); }

  function card(x) {
    var el = h("div", { class: "tgr-card2", "data-row": x.row }), chips = h("div", { class: "tgr-chips" });
    function paint() {
      kit.clear(chips);
      x.who.has.forEach(function (p) { chips.appendChild(h("span", { class: "tgr-fact" }, kit.mug(p.id, 44), p.name)); });
      x.who.faces.filter(function (f) { return !f.perf; }).forEach(function (f) {
        var on = who[x.row][f.face], c = on || f.cand[0];
        if (!c || (!on && c.p < 30)) return;
        chips.appendChild(h("button", { class: "tgr-opt name" + (on ? " on" : ""), "aria-pressed": String(!!on), onclick: function () {
          if (!on) who[x.row][f.face] = { id: c.id, name: c.name, p: c.p };
          else if (f.cand[0] && f.cand[0].p >= 75) who[x.row][f.face] = null;      // it was ticked at the start: this counts as "no"
          else delete who[x.row][f.face];
          paint(); paintFoot();
        } }, kit.face(x, f, 56), kit.mug(c.id, 56), c.name, c.p !== undefined && h("small", { text: " " + kit.pc(c.p) + " %" })));
      });
      x.tags.concat(extra[x.row]).forEach(function (t) {
        var on = sel[x.row][key(t)];
        chips.appendChild(h("button", { class: "tgr-opt" + (on ? " on" : ""), "aria-pressed": String(!!on), onclick: function () { if (on) delete sel[x.row][key(t)]; else sel[x.row][key(t)] = true; paint(); paintFoot(); } },
          t.perf && kit.mug(t.id, 56), t.name, t.p !== undefined && h("small", { text: " " + kit.pc(t.p) + " %" })));
      });
      x.has.forEach(function (n) { chips.appendChild(h("span", { class: "tgr-fact", title: T("already in Stash", "schon in Stash") }, n)); });
      if (!chips.children.length) chips.appendChild(h("span", { class: "tgr-dim" }, T("Nothing sure enough.", "Nichts sicher genug.")));
    }
    paint();
    var pic = h("div", { class: "tgr-pic", onclick: function () { kit.zoom(x); } }, kit.picture(x), x.more.length > 0 && h("span", { class: "tgr-stack", title: T("Nearly identical pictures, decided together", "Fast gleiche Bilder, gemeinsam entschieden") }, "×" + (x.more.length + 1)),
      x.kind === 1 && h("span", { class: "tgr-badge" }, kit.icon("Play", "▶"), " ", kit.mmss(x.dur)));
    if (x.kind === 1) kit.preview(pic, x);
    kit.add(el, [pic, chips, h("div", { class: "tgr-row2 small" },
      kit.picker(T("+ tag", "+ Tag"), function (q) { return kit.search(S.st.tags, q); }, function (t) {
        if (!x.tags.concat(extra[x.row]).some(function (y) { return !y.perf && y.id === t.id; })) extra[x.row].push({ id: t.id, name: t.name });      // one that is listed already is ticked
        sel[x.row][key(t)] = true; paint(); paintFoot();
      }), kit.picker(T("+ name", "+ Name"), kit.people, function (p) {
        var free = x.who.faces.filter(function (f) { return !f.perf; });
        if (free.length === 1) who[x.row][free[0].face] = { id: p.id, name: p.name };
        else { var add = { id: p.id, name: p.name, perf: true }; if (!sel[x.row][key(add)]) extra[x.row].push(add); sel[x.row][key(add)] = true; }
        paint(); paintFoot();
      }), h("button", { class: "tgr-b link", title: T("Open in Single", "In „Einzeln“ öffnen"), onclick: function () { kit.single(x.row); } }, T("more …", "mehr …")),
      h("button", { class: "tgr-b link", title: T("Not now. It stays in the Inbox.", "Nicht jetzt. Es bleibt im Eingang."), onclick: function () { later([x]); } }, T("later", "später")))]);
    return el;
  }
  function rows(x) { return [x.row].concat(x.more); }
  function sums() {
    var n = 0, m = 0;
    items.forEach(function (x) { Object.keys(sel[x.row]).forEach(function (k) { if (k[0] === "p") m++; else n++; }); m += Object.keys(who[x.row]).filter(function (f) { return who[x.row][f]; }).length; });
    return [n, m];
  }
  function later(l) {
    skip = skip.concat(l.map(function (x) { return x.row; }));
    items = items.filter(function (x) { return l.indexOf(x) < 0; });
    if (items.length) kit.draw("inbox"); else load();
  }
  function save() {
    if (!items.length || busy) return;
    var cards = items.map(function (x) {
      var s = sel[x.row], w = who[x.row], own = extra[x.row].filter(function (t) { return s[key(t)]; });
      return {
        rows: rows(x), yes: x.tags.concat(own.filter(function (t) { return !t.perf; })).filter(function (t) { return s[key(t)]; }).map(function (t) { return t.id; }),
        no: x.tags.filter(function (t) { return start[x.row][key(t)] && !s[key(t)]; }).map(function (t) { return t.id; }),
        people: own.filter(function (t) { return t.perf; }).map(function (t) { return { perf: t.id, yes: true }; }).concat(x.who.faces.filter(function (f) { return f.face in w; }).map(function (f) {
          return w[f.face] ? { perf: w[f.face].id, face: f.face, yes: true } : { perf: f.cand[0].id, face: f.face, yes: false };
        }))
      };
    }), gone = items, n = sums();
    busy = true; items = []; S.pending++; kit.draw("inbox");
    S.queue = S.queue.then(function () { return kit.api("inbox.save", { cards: cards }); }).then(function () {
      kit.say(T(kit.many(n[0], "tag", "tags") + " and " + kit.many(n[1], "name", "names") + " saved.", kit.many(n[0], "Tag", "Tags") + " und " + kit.many(n[1], "Name", "Namen") + " gespeichert."), true);
    }).catch(function (e) { skip = skip.filter(function (r) { return !gone.some(function (x) { return x.row === r; }); }); kit.oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message)); })
      .then(function () { S.pending--; busy = false; if (S.tab === "inbox") load(); });
  }
  async function empty() {
    try {
      var n = (await kit.api("inbox.empty", { filter: kit.keysOf(S.filter) })).count;
      if (!n) return;
      kit.dialog(h("div", { class: "tgr-box" }, h("h3", null, T("Empty the Inbox?", "Den Eingang leeren?")),
        h("p", null, T(num(n) + " pictures and scenes leave the Inbox. Nothing is tagged, and their suggestions stay in the other tabs. You can undo it.", num(n) + " Bilder und Szenen verlassen den Eingang. Nichts wird getaggt, und ihre Vorschläge bleiben in den anderen Tabs. Du kannst es rückgängig machen.")),
        h("div", { class: "tgr-end" }, h("button", { class: "tgr-b", "data-focus": "1", onclick: kit.closeDialog }, T("Cancel", "Abbrechen")), h("button", { class: "tgr-b main", onclick: async function () {
          kit.closeDialog();
          try { await kit.api("inbox.empty", { go: n, filter: kit.keysOf(S.filter) }); kit.say(T("The Inbox is empty.", "Der Eingang ist leer."), true); skip = []; kit.refresh(); load(); } catch (e) { kit.oops(e); }
        } }, T("Empty it", "Leeren")))));
    } catch (e) { kit.oops(e); }
  }
  async function since(days) {
    try { await kit.api("inbox.since", { days: days }); skip = []; load(); kit.refresh(); } catch (e) { kit.oops(e); }
  }
  function days() {
    return h("span", { class: "tgr-chips center" }, h("span", null, T("Fetch everything from the last", "Alles holen aus den letzten")), [1, 7, 30, 90].map(function (n) { return h("button", { class: "tgr-b", onclick: function () { since(n); } }, kit.many(n, T("day", "Tag"), T("days", "Tagen"))); }));
  }

  function page(box) {
    root = box;
    box.appendChild(h("div", { class: "tgr-bar" },
      kit.field(T("Order", "Reihenfolge"), kit.select(o.order, [["new", T("newest first", "neueste zuerst")], ["clear", T("clear ones first", "klare zuerst")]], function (v) { set({ order: v }); })),
      kit.field(T("Show", "Zeigen"), kit.select(o.kind, [["", T("pictures + scenes", "Bilder + Szenen")], ["0", T("pictures", "Bilder")], ["1", T("scenes", "Szenen")]], function (v) { set({ kind: v }); })),
      kit.field(T("Only what matches", "Nur was passt zu"), kit.filters(), "grow"),
      d && h("div", { class: "tgr-figs" }, h("span", null, h("b", { text: num(d.count) }), T(" new", " neu")), h("span", null, h("b", { text: num(d.clear) }), T(" clear", " klar")),
        d.waiting > 0 && h("span", { class: "tgr-dim", title: T("They show up here when the AI has looked at them.", "Sie erscheinen hier, sobald die KI sie angeschaut hat.") }, T(num(d.waiting) + " still being looked at", num(d.waiting) + " werden noch angeschaut")))));
    var note = kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    if (items.length) box.appendChild(h("div", { class: "tgr-inbox" }, items.map(card)));
    else box.appendChild(h("div", { class: "tgr-empty" }, busy || !d ? T("Loading …", "Lädt …") : d.waiting ? [h("p", null, T(num(d.waiting) + " new ones are being looked at. They show up here in a moment.", num(d.waiting) + " neue werden gerade angeschaut. Sie erscheinen gleich hier."))]
      : skip.length ? [h("p", null, T("Only the ones you left for later are here.", "Hier sind nur noch die, die du auf später verschoben hast.")), h("button", { class: "tgr-b main", onclick: function () { skip = []; load(); } }, T("Show them", "Zeigen"))]
        : [h("p", null, T("The Inbox is empty.", "Der Eingang ist leer.")), h("p", { class: "tgr-dim" }, S.st.settings.rush ? T("New pictures and scenes are looked at right away and then wait here.", "Neue Bilder und Szenen werden sofort angeschaut und warten dann hier.")
          : T("New ones only show up here after a scan. “Look at new imports right away” is switched off under Scan & rules.", "Neue erscheinen hier erst nach einem Scan. „Neue Importe sofort anschauen“ ist unter Scan & Regeln ausgeschaltet.")), days()]));
    foot = h("div", { class: "tgr-foot" });
    box.appendChild(foot);
    paintFoot();
  }
  function paintFoot() {
    if (!foot || !foot.isConnected && !root) return;
    var n = sums();
    kit.add(kit.clear(foot), [h("button", { class: "tgr-b main", disabled: !items.length || busy, onclick: save }, T("Save page ", "Seite speichern "), h("kbd", null, "Enter")),
      items.length > 0 && h("span", null, T(kit.many(n[0], "tag", "tags") + " and " + kit.many(n[1], "name", "names") + " on " + kit.many(items.length, "card", "cards"), kit.many(n[0], "Tag", "Tags") + " und " + kit.many(n[1], "Name", "Namen") + " auf " + kit.many(items.length, "Karte", "Karten"))),
      items.length > 0 && h("button", { class: "tgr-b", title: T("They stay in the Inbox.", "Sie bleiben im Eingang."), onclick: function () { later(items); } }, T("All later ", "Alle später "), h("kbd", null, "L")), kit.undoButton(),
      h("span", { class: "grow" }), d && d.count > 0 && h("button", { class: "tgr-b link", onclick: empty }, T("Empty the Inbox …", "Eingang leeren …"))]);
  }
  return {
    load: function () { skip = []; load(); }, page: page, again: load, hide: function () { foot = root = null; },
    key: function (k) { if (k === "enter") save(); else if (k === "l" && items.length) later(items); else return false; return true; }
  };
};
