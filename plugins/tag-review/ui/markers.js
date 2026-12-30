/* Tag Review - Markers: from when to when does a scene show something? The player is in player.js. */
(window.TagReviewParts = window.TagReviewParts || {}).markers = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var o = Object.assign({ tags: [], perf: null, order: "gain", least: 60, having: false, start: "sure", tag: true }, kit.store("markers") || {});
  var x = null, left = 0, lanes = [], whole = {}, skip = [], ahead = null, player = null, side = null, foot = null, req = 0, busy = false, touched = false, closer = "", better = null, all = false, seed = 1;

  function set(p) { Object.assign(o, p); kit.store("markers", o); skip = []; ahead = null; load(); }
  function query(more) { return { tags: o.tags, perf: o.perf && o.perf.id, order: o.order, least: o.least, having: o.having, seed: seed, skip: skip.concat(more || []), filter: kit.keysOf(S.filter) }; }
  function drop() { if (player) { player.destroy(); player = null; } }

  /* A proposal where Stash has a marker of the same tag already is not made again. */
  function build(i) {
    var old = {}, sure = o.start === "all" ? 0 : o.start === "none" ? 101 : 75;
    (i.marks || []).forEach(function (m) { (old[m.tag] = old[m.tag] || []).push(m); });
    lanes = i.lanes.map(function (l) {
      var mine = old[l.id] || [];
      return { id: l.id, name: l.name, p: l.p, have: l.have, curve: l.curve, segs: l.runs.filter(function (r) { return !mine.some(function (m) { return m.start < r[1] && (m.end === null ? m.start + 1 : m.end) > r[0]; }); }).map(function (r) {
        return { s: r[0], e: r[1], p: r[2], best: r[3], on: r[2] >= sure };
      }).concat(mine.map(point)) };
    });
    Object.keys(old).forEach(function (t) { if (!lanes.some(function (l) { return l.id === +t; })) lanes.push({ id: +t, name: old[t][0].name || kit.tagName(+t), segs: old[t].map(point) }); });
    whole = {};
    i.whole.forEach(function (t) { if (!t.have && t.p >= sure) whole[t.id] = true; });
  }
  function point(m) { return { s: m.start, e: m.end, old: true, title: m.title }; }

  async function load(row) {
    var my = ++req;
    drop(); x = null; busy = true; closer = ""; touched = false; kit.draw("markers");
    try {
      var r = row !== undefined ? await kit.api("markers.scene", { row: row, tags: o.tags }) : ahead || await kit.api("markers.next", query());
      if (my !== req) return;
      ahead = null; x = r.item; if (r.left !== undefined) left = r.left;
      if (x) build(x);
      busy = false; all = false; kit.draw("markers");
      if (!x) return;
      if (!x.close) nearer(x, my);
      var n = await kit.api("markers.next", query([x.row]));               // have the next one ready
      if (my !== req) return;
      ahead = n; left = n.left + 1;
      if (n.item && !n.item.close) kit.api("markers.ahead", { row: n.item.row }).catch(function () { /* then it takes a moment longer */ });
    } catch (e) { if (my === req) { busy = false; kit.draw("markers"); kit.oops(e); } }
  }
  /* The proposals come from the moments the scan has looked at. Now the AI looks every two seconds or so. */
  async function nearer(i, my) {
    closer = "wait"; paint();
    try {
      for (var k = 0; k < 12; k++) {
        var r = await kit.api("markers.scene", { row: i.row, close: true, tags: o.tags });
        if (my !== req) return;
        if (r.item) {
          if (touched) { closer = "ready"; better = r.item; } else swap(r.item);
          return paint();
        }
      }
      closer = "";
    } catch (e) { closer = "failed"; }
    if (my === req) paint();
  }
  function swap(i) { x = i; build(i); touched = false; closer = ""; if (player) { player.renew(x.times); paint(); } }

  function shown() { return all || lanes.length <= 12 ? lanes : lanes.slice(0, 10); }
  function no(l) { l.no = !l.no; if (l.no) l.segs.forEach(function (s) { if (!s.old) s.on = false; }); touched = true; player.draw(); paint(); }
  async function never(l) {
    try { await kit.api("markers.never", { tag: l.id }); lanes.splice(lanes.indexOf(l), 1); var c = player.chosen(); if (c && c.lane === l) player.select(null, null); else player.draw(); paint(); kit.say(T("“" + l.name + "” is not proposed as a marker any more. You can change that under Scan & rules.", "„" + l.name + "“ wird nicht mehr als Marker vorgeschlagen. Ändern kannst du das unter Scan & Regeln.")); kit.refresh(); } catch (e) { kit.oops(e); }
  }

  function page(box) {
    var f = o.tags.length || o.perf;
    box.appendChild(h("div", { class: "tgr-bar" },
      kit.field(T("Only these tags", "Nur diese Tags"), h("div", { class: "tgr-chips" }, o.tags.map(function (t) { return h("button", { class: "tgr-chip", title: T("Remove", "Entfernen"), onclick: function () { set({ tags: o.tags.filter(function (y) { return y !== t; }) }); } }, kit.tagName(t), " ✕"); }),
        kit.picker(o.tags.length ? T("+ tag", "+ Tag") : T("all tags", "alle Tags"), function (q) { return kit.search(S.st.tags.filter(function (t) { return o.tags.indexOf(t.id) < 0; }), q); }, function (t) { set({ tags: o.tags.concat([t.id]) }); }))),
      kit.field(T("Performer", "Darsteller"), o.perf ? h("button", { class: "tgr-chip who", onclick: function () { set({ perf: null }); } }, o.perf.name, " ✕") : kit.picker(T("anybody", "alle"), kit.people, function (p) { set({ perf: { id: p.id, name: p.name } }); })),
      kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()),
      kit.field(T("Order", "Reihenfolge"), kit.select(o.order, [["gain", T("most to mark first", "wo am meisten zu markieren ist")], ["new", T("newest first", "neueste zuerst")], ["views", T("most viewed first", "meistgesehene zuerst")], ["long", T("longest first", "längste zuerst")], ["short", T("shortest first", "kürzeste zuerst")], ["random", T("random", "zufällig")]], function (v) { seed = Math.floor(Math.random() * 1e6); set({ order: v }); })),
      kit.field(T("Length at least", "Mindestens so lang"), kit.select(String(o.least), [["0", T("any", "egal")], ["30", "30 s"], ["60", "1 min"], ["180", "3 min"], ["600", "10 min"], ["1800", "30 min"]], function (v) { set({ least: +v }); })),
      kit.field(T("Ticked at the start", "Am Anfang angehakt"), kit.select(o.start, [["sure", T("sure ones (75 % and more)", "sichere (ab 75 %)")], ["all", T("all", "alle")], ["none", T("none", "keine")]], function (v) { o.start = v; kit.store("markers", o); if (x) { build(x); kit.draw("markers"); } })),
      h("label", { class: "tgr-check self" }, h("input", { type: "checkbox", checked: o.having, onchange: function (e) { set({ having: e.target.checked }); } }), T("also scenes that have markers", "auch Szenen, die schon Marker haben"))));
    var note = kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    if (!x) {
      box.appendChild(h("div", { class: "tgr-empty" }, busy ? T("Loading …", "Lädt …") : [h("p", null, f || S.filter.length ? T("No scene with something to mark matches this.", "Keine passende Szene, in der etwas zu markieren wäre.") : T("No scene is waiting here.", "Hier wartet keine Szene.")),
        h("p", { class: "tgr-dim" }, T("Scenes show up here once they are scanned and the AI is sure about a tag in a part of them.", "Szenen erscheinen hier, sobald sie gescannt sind und die KI in einem Teil von ihnen einen Tag sicher erkennt.")),
        skip.length > 0 && h("button", { class: "tgr-b main", onclick: function () { skip = []; load(); } }, T("Show the skipped ones again", "Übersprungene nochmal zeigen"))]));
      return;
    }
    player = window.TagReviewPlayer(kit, x, {
      lanes: shown, times: x.times,
      onchange: function () { touched = true; paint(); }, onselect: function () { paint(); },
      lanemenu: function (l) {
        if (!l.segs.some(function (s) { return !s.old; })) return null;
        return h("span", { class: "tgr-lmenu" }, h("button", { title: l.no ? T("Take that back", "Zurücknehmen") : T("This tag is not in this scene at all. The AI learns from it.", "Dieser Tag kommt in dieser Szene gar nicht vor. Die KI lernt daraus."), onclick: function () { no(l); } }, l.no ? kit.icon("RotateLeft", "↺") : kit.icon("Xmark", "✕")),
          h("button", { title: T("Never propose this tag as a marker", "Diesen Tag nie als Marker vorschlagen"), onclick: function () { never(l); } }, kit.icon("Ban", "⊘")));
      }
    });
    side = h("div", { class: "tgr-mside" });
    box.appendChild(h("div", { class: "tgr-mark" }, player.el, side));
    foot = h("div", { class: "tgr-foot" });
    box.appendChild(foot);
    paint();
  }

  function count() { return lanes.reduce(function (a, l) { return a + (l.no ? 0 : l.segs.filter(function (s) { return s.on && !s.old; }).length); }, 0); }
  function timeField(s, k, text) {
    return kit.field(text, h("div", { class: "tgr-chips" }, h("input", { class: "tgr-num w", type: "number", step: 0.1, min: 0, max: x.dur, value: s[k] === null ? "" : (+s[k]).toFixed(1), onchange: function (e) {
      var t = parseFloat(e.target.value);
      if (k === "e" && e.target.value === "") s.e = null; else if (!isNaN(t)) s[k] = Math.min(x.dur, Math.max(0, t));
      if (s.e !== null && s.e <= s.s) s.e = Math.min(x.dur, s.s + 0.5);
      s.on = true; touched = true; player.draw(); player.seek(s[k] === null ? s.s : s[k]); paint();
    } }), "s", h("span", { class: "tgr-dim" }, s[k] === null ? "" : player.clock(s[k], true))));
  }
  function paint() {
    if (!side || !x || !player) return;
    var c = player.chosen(), s = c && c.seg, n = count();
    kit.add(kit.clear(side), [
      h("div", { class: "tgr-names" }, h("div", { class: "tgr-row2" }, h("a", { href: kit.link(x), target: "_blank", rel: "noopener", class: "nm" }, x.file), h("span", { class: "tgr-dim" }, kit.mmss(x.dur))),
        x.who.length > 0 && h("div", { class: "tgr-chips" }, x.who.map(function (p) { return h("span", { class: "tgr-fact" }, p.name); })), x.has.length > 0 && h("div", { class: "tgr-chips" }, x.has.map(function (t) { return h("span", { class: "tgr-fact" }, t); })),
        h("p", { class: "tgr-dim" }, x.close ? T("The AI has looked at one picture every " + x.gap + " s.", "Die KI hat alle " + String(x.gap).replace(".", ",") + " s ein Bild angeschaut.") : T("So far the AI has looked at one picture every " + x.gap + " s.", "Bisher hat die KI alle " + String(x.gap).replace(".", ",") + " s ein Bild angeschaut."), " ",
          closer === "wait" ? T("The AI is looking closer …", "Die KI schaut genauer hin …") : closer === "failed" ? T("A closer look was not possible.", "Genauer hinschauen ging nicht.") : ""),
        closer === "ready" && h("button", { class: "tgr-b", onclick: function () { swap(better); } }, T("Show the more exact proposals (replaces your changes)", "Genauere Vorschläge zeigen (ersetzt deine Änderungen)"))),
      s && h("div", { class: "tgr-names" }, h("div", { class: "tgr-row2" }, h("b", { class: "tgr-what" }, c.lane.name), s.p !== undefined && h("span", { class: "tgr-dim" }, kit.pc(s.p) + " %"), s.old && h("span", { class: "tgr-dim" }, T("already in Stash", "schon in Stash"))),
        !s.old && h("div", { class: "tgr-form" }, timeField(s, "s", T("Start", "Anfang")), timeField(s, "e", T("End", "Ende"))),
        !s.old && h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: s.on, onchange: function (e) { s.on = e.target.checked; touched = true; player.draw(); paint(); } }), T("Add this marker ", "Diesen Marker setzen "), h("kbd", null, "X"))),
      x.whole.length > 0 && h("div", { class: "tgr-names" }, h("span", { class: "tgr-lab" }, T("Fits nearly the whole scene: only as a tag", "Passt fast auf die ganze Szene: nur als Tag")), h("div", { class: "tgr-chips" }, x.whole.map(function (t) {
        return t.have ? h("span", { class: "tgr-fact" }, "✓ ", t.name) : h("button", { class: "tgr-opt" + (whole[t.id] ? " on" : ""), "aria-pressed": String(!!whole[t.id]), onclick: function () { whole[t.id] = !whole[t.id]; touched = true; paint(); } }, t.name, h("small", { text: " " + kit.pc(t.p) + " %" }));
      }))),
      h("div", { class: "tgr-names" }, !all && lanes.length > 12 && h("button", { class: "tgr-b", onclick: function () { all = true; player.draw(); paint(); } }, T("Show all " + lanes.length + " tags", "Alle " + lanes.length + " Tags zeigen")),
        kit.picker(T("+ another tag as a lane", "+ weiterer Tag als Spur"), async function (q) { if (!S.tags) S.tags = (await kit.api("tags")).tags; return kit.search(S.tags.filter(function (t) { return t.never !== "who"; }), q); }, function (t) {
          var l = lanes.find(function (y) { return y.id === t.id; }) || { id: t.id, name: t.name, segs: [] };
          lanes = [l].concat(lanes.filter(function (y) { return y !== l; })); touched = true; player.select(l, null); player.note(T("Drag on the lane, or press M at the start and at the end.", "Zieh auf der Spur, oder drück M am Anfang und am Ende."));
        }),
        h("label", { class: "tgr-check" }, h("input", { type: "checkbox", checked: o.tag, onchange: function (e) { o.tag = e.target.checked; kit.store("markers", o); } }), T("Also give the scene these tags", "Der Szene diese Tags auch geben")),
        h("details", null, h("summary", null, T("Keys", "Tasten")), h("p", { class: "tgr-dim" }, T("Space play · J L ten seconds · ← → five, with Shift one · , . single frames · ↑ ↓ from marker to marker · X tick · [ ] start and end here · M own marker · P tour · R repeat · + − zoom the timeline (or Ctrl and wheel) · F full screen · Enter save · N skip",
          "Leertaste abspielen · J L zehn Sekunden · ← → fünf, mit Umschalt eine · , . Einzelbilder · ↑ ↓ von Marker zu Marker · X anhaken · Ü + Anfang und Ende hier · M eigener Marker · P Rundgang · R wiederholen · Strg und Mausrad: Zeitleiste vergrößern · F Vollbild · Enter speichern · N überspringen"))))]);
    var w = Object.keys(whole).filter(function (t) { return whole[t]; }).length;
    kit.add(kit.clear(foot), [h("button", { class: "tgr-b main", disabled: busy || !(n + w) && !lanes.some(function (l) { return l.no; }), onclick: save }, n ? T("Add " + kit.many(n, "marker", "markers") + ", next ", kit.many(n, "Marker", "Marker") + " setzen, weiter ") : T("Save, next ", "Speichern, weiter "), h("kbd", null, "Enter")),
      h("button", { class: "tgr-b", onclick: pass }, T("Skip ", "Überspringen "), h("kbd", null, "N")), h("button", { class: "tgr-b", title: T("It does not come up here again.", "Sie kommt hier nicht wieder."), onclick: done }, T("No markers for this scene", "Keine Marker für diese Szene")), kit.undoButton(),
      h("span", { class: "grow" }), h("span", { class: "tgr-dim" }, T(kit.many(left, "scene is", "scenes are") + " waiting", kit.many(left, "Szene wartet", "Szenen warten")))]);
  }
  function pass() { if (x) skip.push(x.row); load(); }
  function send(body) {
    var row = x.row, file = x.file;
    S.pending++;
    S.queue = S.queue.then(function () { return kit.api("markers.save", body); }).then(function (r) {
      S.back[r.action] = row;
      kit.say(r.markers ? T(kit.many(r.markers, "marker", "markers") + " added: " + file, kit.many(r.markers, "Marker", "Marker") + " gesetzt: " + file) : T("Saved.", "Gespeichert."), true); kit.refresh();
    }).catch(function (e) { kit.oops(new Error(T("Not saved: ", "Nicht gespeichert: ") + e.message)); skip = skip.filter(function (r) { return r !== row; }); }).then(function () { S.pending--; });
    skip.push(row); load();
  }
  function save() {
    if (!x || busy) return;
    var add = [], no = lanes.filter(function (l) { return l.no; }).map(function (l) { return l.id; });
    lanes.forEach(function (l) { if (!l.no) l.segs.forEach(function (s) { if (s.on && !s.old) add.push({ tag: l.id, start: s.s, end: s.e }); }); });
    if (!add.length && !no.length && !Object.keys(whole).some(function (t) { return whole[t]; })) return;
    send({ row: x.row, add: add, tag: o.tag, no: no, whole: Object.keys(whole).filter(function (t) { return whole[t]; }).map(Number) });
  }
  function done() { if (x) send({ row: x.row, add: [], tag: false, no: [] }); }
  return {
    load: function () { skip = []; ahead = null; load(); }, page: page, keep: true,
    again: function (undone, row) { ahead = null; skip = skip.filter(function (r) { return r !== row; }); load(row !== undefined ? row : undone && x && skip.indexOf(x.row) < 0 ? x.row : undefined); },     // an undone scene comes back
    hide: function () { drop(); side = foot = null; },
    key: function (k, e) { if (!x || !player) return false; if (k === "enter") save(); else if (k === "n") pass(); else return k === "escape" ? false : player.key(k, e); return true; }
  };
};
