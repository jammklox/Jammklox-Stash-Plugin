/* Tag Review - Swipe: one picture, one question. Right is yes, left is no, up is "don't know". Made for the phone. */
(window.TagReviewParts = window.TagReviewParts || {}).swipe = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S;
  var o = Object.assign({ tag: null, perf: null, level: "mix", kind: "" }, kit.store("swipe") || {});
  var cards = [], skip = [], left = null, busy = false, req = 0, root = null, stage = null, count = null, setup = false, done = [], sending = false, tally = { yes: 0, no: 0 };
  var open = kit.store("swipes") || [];                                // answers that are not saved yet survive a reload

  function set(x) { Object.assign(o, x); kit.store("swipe", o); cards = []; skip = []; load(); }
  async function load() {
    var my = ++req;
    busy = true;
    if (!cards.length) kit.draw("swipe");
    try {
      var r = await kit.api("swipe.cards", { tag: o.tag && o.tag.id, perf: o.perf && o.perf.id, level: o.level, kind: o.kind === "" ? null : +o.kind, n: 30, seed: Math.floor(Math.random() * 1e6), filter: kit.keysOf(S.filter),
        skip: skip.concat(cards.map(function (c) { return c.row; }), open.map(function (a) { return a.rows[0]; })) });
      if (my !== req) return;
      var had = cards.length;
      cards = cards.concat(r.cards); left = r.left;
      busy = false;
      if (had) ready(); else kit.draw("swipe");
    } catch (e) { if (my === req) { busy = false; kit.oops(e); kit.draw("swipe"); } }
  }
  function ready() { cards.slice(1, 5).forEach(function (c) { if (c.kind === 0) { new Image().src = kit.thumb(c); new Image().src = "/image/" + c.id + "/image"; } else new Image().src = kit.thumb(c); }); }

  // ------------------------------------------------------------ answers go out in the background, a few at a time
  function keep() { kit.store("swipes", open); }
  async function send() {
    if (sending || !open.length) return;
    sending = true;
    try {
      while (open.length) {
        var part = open.slice(0, 8), r = await kit.api("swipe.save", { answers: part.map(function (a) { return { rows: a.rows, tag: a.tag, perf: a.perf, face: a.face, yes: a.yes }; }) });
        open = open.slice(part.length); keep();
        part.forEach(function (a, i) { var q = done.find(function (y) { return y.key === a.key; }); if (q) q.action = r.actions[i]; S.mine.push(r.actions[i]); });
      }
    } catch (e) { kit.oops(new Error(T("Not saved yet: ", "Noch nicht gespeichert: ") + e.message)); setTimeout(function () { sending = false; send(); }, 8000); return; }
    sending = false; foot();
  }
  function answer(yes) {
    var c = cards.shift();
    if (!c) return;
    if (yes === null) { skip.push(c.row); done.push({ card: c, key: Math.random() }); }
    else {
      var a = { key: Math.random(), rows: [c.row].concat(c.more), tag: c.tag, perf: c.perf, face: c.face, yes: yes };
      open.push(a); keep(); done.push({ card: c, key: a.key, yes: yes }); tally[yes ? "yes" : "no"]++;
      send();
    }
    done = done.slice(-60);
    show(); ready();
    if (cards.length < 8 && !busy) load();
  }
  async function back() {
    var q = done.pop();
    if (!q) return;
    skip = skip.filter(function (r) { return r !== q.card.row; });
    if (q.yes !== undefined) {
      tally[q.yes ? "yes" : "no"]--;
      var i = open.findIndex(function (a) { return a.key === q.key; });
      if (i >= 0 && !sending) { open.splice(i, 1); keep(); }
      else {
        while (sending) await new Promise(function (r) { setTimeout(r, 100); });
        if (q.action) { try { await kit.api("undo", { id: q.action }); S.mine = S.mine.filter(function (a) { return a !== q.action; }); } catch (e) { return kit.oops(e); } }
      }
    }
    cards.unshift(q.card); show();
  }

  // ------------------------------------------------------------ the card
  function show() {
    if (!stage) return;
    kit.clear(stage);
    var c = cards[0];
    if (!c) { stage.appendChild(h("div", { class: "tgr-empty" }, busy ? T("Loading …", "Lädt …") : [h("p", null, T("No more questions here.", "Hier gibt es keine Fragen mehr.")), h("button", { class: "tgr-b main", onclick: function () { skip = []; set({ tag: null, perf: null, level: "mix" }); } }, T("Ask me anything", "Frag mich irgendwas"))])); return foot(); }
    var n = cards[1], el = h("div", { class: "tgr-swipe" }, pic(c), h("div", { class: "tgr-ask" }, c.perf ? [kit.mug(c.perf, innerWidth < 700 ? 64 : 96), c.box && kit.face(c, c, innerWidth < 700 ? 64 : 96), h("span", null, T("Is this ", "Ist das "), h("b", { text: c.name }), "?")] : h("span", null, h("b", { text: c.name }), "?"), h("small", { text: kit.pc(c.p) + " %" })),
      h("div", { class: "tgr-stamp yes" }, T("Yes", "Ja")), h("div", { class: "tgr-stamp no" }, T("No", "Nein")), h("div", { class: "tgr-stamp up" }, T("Don't know", "Weiß nicht")));
    if (n) stage.appendChild(h("div", { class: "tgr-swipe under", "aria-hidden": "true" }, pic(n, true)));
    stage.appendChild(el);
    drag(el, c);
    foot();
  }
  function pic(c, plain) {
    var img = kit.picture(c);
    img.loading = "eager";
    if (c.kind === 0 && !plain) { var big = new Image(); big.onload = function () { img.src = big.src; }; big.src = "/image/" + c.id + "/image"; }
    var box = h("div", { class: "tgr-spic" }, img, c.more && c.more.length > 0 && h("span", { class: "tgr-stack" }, "×" + (c.more.length + 1)), c.kind === 1 && h("span", { class: "tgr-badge" }, kit.icon("Play", "▶"), " ", kit.mmss(c.dur)));
    return box;
  }
  function fly(el, dir) {
    el.classList.add("fly");
    el.style.transform = dir === "up" ? "translateY(-120%)" : "translateX(" + (dir === "yes" ? 130 : -130) + "%) rotate(" + (dir === "yes" ? 14 : -14) + "deg)";
    setTimeout(function () { answer(dir === "up" ? null : dir === "yes"); }, 170);
  }
  function act(dir) { var el = stage && stage.querySelector(".tgr-swipe:not(.under)"); if (el && cards[0] && !el.classList.contains("fly")) { el.dataset.dir = dir; fly(el, dir); } }
  function drag(el, c) {
    var x0, y0, on = false, moved = false, dir = "";
    el.addEventListener("pointerdown", function (e) { if (e.button || el.classList.contains("fly")) return; x0 = e.clientX; y0 = e.clientY; on = true; moved = false; el.setPointerCapture(e.pointerId); });
    el.addEventListener("pointermove", function (e) {
      if (!on) return;
      var dx = e.clientX - x0, dy = e.clientY - y0, far = Math.min(130, el.clientWidth * 0.28);
      if (Math.abs(dx) > 6 || Math.abs(dy) > 6) moved = true;
      el.style.transition = "none"; el.style.transform = "translate(" + dx + "px," + Math.min(0, dy) + "px) rotate(" + dx / 28 + "deg)";
      dir = Math.abs(dx) > far && Math.abs(dx) > -dy ? (dx > 0 ? "yes" : "no") : -dy > far ? "up" : "";
      el.dataset.dir = dir;
    });
    function up() {
      if (!on) return;
      on = false; el.style.transition = "";
      if (dir) return fly(el, dir);
      el.style.transform = "";
    }
    el.addEventListener("pointerup", up); el.addEventListener("pointercancel", up);
    el.addEventListener("click", function () { if (!moved) kit.zoom(c); });       // not when the finger lifts: the click of a phone comes after that and would close the large view again
  }

  function foot() {
    if (!count) return;
    kit.add(kit.clear(count), [h("span", null, T(num(tally.yes) + " yes, " + num(tally.no) + " no", num(tally.yes) + " ja, " + num(tally.no) + " nein")), open.length > 0 && h("span", { class: "tgr-dim" }, T("saving " + open.length + " …", "speichert " + open.length + " …")), left !== null && left > 0 && h("span", { class: "tgr-dim" }, T(num(left) + " open", num(left) + " offen"))]);
  }
  function page(box) {
    root = box;
    var what = o.tag ? o.tag.name : o.perf ? o.perf.name : T("Everything mixed", "Alles gemischt");
    box.appendChild(h("div", { class: "tgr-bar tgr-sbar" }, h("button", { class: "tgr-b" + (setup ? " on" : ""), "aria-expanded": String(setup), onclick: function () { setup = !setup; kit.draw("swipe"); } }, what, " ▾"), count = h("div", { class: "tgr-chips" }), h("span", { class: "grow" }),
      h("span", { class: "tgr-dim tgr-keys" }, [["←", T("no", "nein")], ["↑", T("don't know", "weiß nicht")], ["→", T("yes", "ja")], ["U", T("back", "zurück")]].map(function (k) { return h("span", null, h("kbd", null, k[0]), " ", k[1]); })),
      setup && h("div", { class: "tgr-form" },
        kit.field(T("Ask about", "Frag nach"), h("div", { class: "tgr-chips" }, o.perf ? kit.whoChip(o.perf, function () { set({ tag: null, perf: null }); }) : o.tag && h("button", { class: "tgr-chip", onclick: function () { set({ tag: null, perf: null }); } }, what, " ✕"), kit.picker(T("one tag", "einem Tag"), function (q) { return kit.search(S.st.tags, q); }, function (t) { setup = false; set({ tag: { id: t.id, name: t.name }, perf: null }); }),
          kit.picker(T("one performer", "einem Darsteller"), function (q, from) { return kit.people(q, from, true); }, function (p) { setup = false; set({ perf: { id: p.id, name: p.name }, tag: null }); }))),
        kit.field(T("Questions", "Fragen"), kit.select(o.level, [["mix", T("likely ones first", "wahrscheinliche zuerst")], ["easy", T("only easy ones", "nur leichte")], ["teach", T("hard ones (teaches most)", "schwere (lehrt am meisten)")]], function (v) { set({ level: v }); })),
        kit.field(T("Show", "Zeigen"), kit.select(o.kind, [["", T("pictures + scenes", "Bilder + Szenen")], ["0", T("pictures", "Bilder")], ["1", T("scenes", "Szenen")]], function (v) { set({ kind: v }); })),
        kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()))));
    stage = h("div", { class: "tgr-swstage" });
    box.appendChild(stage);
    box.appendChild(h("div", { class: "tgr-swkeys" },
      h("button", { class: "tgr-round", title: T("Back (U)", "Zurück (U)"), "aria-label": T("Back", "Zurück"), onclick: back }, kit.icon("RotateLeft", "↶")), h("button", { class: "tgr-round no", title: T("No (←)", "Nein (←)"), "aria-label": T("No", "Nein"), onclick: function () { act("no"); } }, kit.icon("Xmark", "✕")),
      h("button", { class: "tgr-round", title: T("Don't know (↑)", "Weiß nicht (↑)"), "aria-label": T("Don't know", "Weiß nicht"), onclick: function () { act("up"); } }, kit.icon("Question", "?")), h("button", { class: "tgr-round yes", title: T("Yes (→)", "Ja (→)"), "aria-label": T("Yes", "Ja"), onclick: function () { act("yes"); } }, kit.icon("Check", "✓"))));
    show(); send();
  }
  /* The same question on the phone, for the plugin Remote Control (see phoneCard in tag-review.js). */
  var phone = {
    see: function () {
      var c = cards[0], what = o.tag ? o.tag.name : o.perf ? o.perf.name : T("Everything mixed", "Alles gemischt"), undo = { do: "back", label: T("Back", "Zurück"), icon: "undo", small: true, off: !done.length };
      function way(v, label, more) { return Object.assign({ do: "act", v: v, label: label }, more); }
      if (!c) return { id: "none", name: what, text: busy ? T("Loading …", "Lädt …") : T("No more questions here.", "Hier gibt es keine Fragen mehr."), foot: busy ? null : [undo, { do: "any", label: T("Ask me anything", "Frag mich irgendwas"), tone: "main" }] };
      return {
        id: c.row + "-" + (c.tag || "p" + c.perf), name: what, count: T(num(tally.yes) + " yes, " + num(tally.no) + " no", num(tally.yes) + " ja, " + num(tally.no) + " nein"), pic: { pic: kit.moment(c), or: kit.thumb(c) }, video: !!(S.dialog && c.kind === 1),
        title: c.perf ? T("Is this ", "Ist das ") + c.name + "?" : c.name + "?", text: kit.pc(c.p) + " %" + (c.more && c.more.length ? T(", stands for " + (c.more.length + 1) + " nearly identical ones", ", steht für " + (c.more.length + 1) + " fast gleiche") : ""),
        tap: { do: "look" }, main: way("yes"), swipe: { right: way("yes", T("Yes", "Ja")), left: way("no", T("No", "Nein")), up: way("up", T("Don't know", "Weiß nicht")) },
        foot: [undo, way("no", T("No", "Nein"), { icon: "x", tone: "bad" }), way("up", T("Don't know", "Weiß nicht"), { icon: "ask", small: true }), way("yes", T("Yes", "Ja"), { icon: "check", tone: "good" })]
      };
    },
    do: function (n, v) {
      var big = S.dialog;
      kit.closeDialog();
      if (n === "act") act(v); else if (n === "back") back(); else if (n === "any") { skip = []; set({ tag: null, perf: null, level: "mix" }); }
      else if (n === "look" && !big && cards[0]) { kit.zoom(cards[0]); big = S.dialog.querySelector("video"); if (big) big.play().catch(function () { }); }
    }
  };
  return {
    phone: phone,
    load: function () { cards = []; skip = []; tally = { yes: 0, no: 0 }; load(); }, again: function (undone) { if (!undone) { cards = []; skip = []; } load(); }, page: page, keep: true, hide: function () { root = stage = count = null; },
    key: function (k) {
      if (k === "arrowright" || k === "y" || k === "j") act("yes"); else if (k === "arrowleft" || k === "n") act("no"); else if (k === "arrowup" || k === "arrowdown" || k === " ") act("up"); else if (k === "u" || k === "backspace") back(); else return false;
      return true;
    }
  };
};
