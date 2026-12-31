/* Tag Review - the Statistics tab. The numbers come from the service (stats.py), tag-review.js brings the helpers.
 * Charts are plain HTML and SVG: every mark has a tooltip, and every chart a table with the same numbers. */
(function () {
  "use strict";

  (window.TagReviewParts = window.TagReviewParts || {}).stats = function (kit) {
    var h = kit.h, T = kit.T, num = kit.num, many = kit.many;
    var data = null, loading = false, failed = false, box = null, tipEl = null;
    var asTable = {}, all = {}, sort = { tags: { by: "found", up: false }, people: { by: "found", up: false } };

    // ------------------------------------------------------------ helpers
    function lang() { return T("en-GB", "de-DE"); }
    function dec(x) { return x.toLocaleString(lang(), { maximumFractionDigits: 1 }); }
    function share(a, b) { return b ? 100 * a / b : 0; }
    function pct(x) { return (x > 0 && x < 0.1 ? "<" + dec(0.1) : dec(x < 10 ? Math.round(10 * x) / 10 : x > 99 ? Math.floor(10 * x) / 10 : Math.round(x))) + " %"; }
    function day(iso, how) { return new Date(iso + "T12:00").toLocaleDateString(lang(), how || { day: "numeric", month: "short" }); }
    var LONG = { weekday: "short", day: "numeric", month: "long" }, PLAIN = { day: "numeric", month: "long" };
    function svg(tag, attrs, children) {
      var el = document.createElementNS("http://www.w3.org/2000/svg", tag);
      Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
      (children || []).forEach(function (c) { el.appendChild(c); });
      return el;
    }
    function hide() { if (tipEl) { tipEl.remove(); tipEl = null; } }
    /* A mark with its tooltip, the same with the mouse and with the keyboard. lines: [[value, what it is], ...] */
    function mark(el, title, lines) {
      function show() {
        hide();
        tipEl = h("div", { class: "tgr-tip" }, h("div", { class: "tgr-dim" }, title), lines.map(function (l) { return h("div", null, h("b", { text: l[0] }), " ", l[1]); }));
        document.body.appendChild(tipEl);
        var r = el.getBoundingClientRect(), w = tipEl.offsetWidth, k = tipEl.offsetHeight;
        tipEl.style.left = Math.max(6, Math.min(innerWidth - w - 6, r.left + r.width / 2 - w / 2)) + "px";
        tipEl.style.top = (r.top - k - 8 > 0 ? r.top - k - 8 : r.bottom + 8) + "px";
      }
      el.setAttribute("aria-label", title + ": " + lines.map(function (l) { return l[0] + " " + l[1]; }).join(", "));
      el.addEventListener("pointerenter", show); el.addEventListener("focus", show);
      el.addEventListener("pointerleave", hide); el.addEventListener("blur", hide);
      return el;
    }
    /* One stop for the Tab key per chart, the arrow keys go from mark to mark. */
    function rove(marks) {
      marks.forEach(function (el, i) {
        el.tabIndex = i ? -1 : 0;
        el.addEventListener("keydown", function (e) {
          var to = { ArrowRight: i + 1, ArrowDown: i + 1, ArrowLeft: i - 1, ArrowUp: i - 1, Home: 0, End: marks.length - 1 }[e.key];
          if (to === undefined) return;
          e.preventDefault(); e.stopPropagation();
          if (marks[to]) { el.tabIndex = -1; marks[to].tabIndex = 0; marks[to].focus(); }
        });
      });
      return marks;
    }
    function legend(entries) { return h("div", { class: "tgr-legend" }, entries.map(function (e) { return h("span", null, h("i", { class: e[0] }), e[1]); })); }

    /* A card with a chart that can also be read as a table. rows empty: the text says what is missing. */
    function card(key, title, note, chart, head, rows, empty) {
      var on = asTable[key] && rows.length > 0;
      return h("section", { class: "tgr-card tgr-chart" }, h("div", { class: "tgr-row2" }, h("h3", null, title), h("span", { class: "grow" }),
        rows.length > 0 && h("button", { class: "tgr-b link tight", onclick: function () { asTable[key] = !on; kit.draw("stats"); } }, on ? T("as a chart", "als Diagramm") : T("as a table", "als Tabelle"))),
        note && h("p", null, note), !rows.length ? h("p", { class: "tgr-dim" }, empty) : on ? h("div", { class: "tgr-wrap" }, h("table", { class: "tgr-table" }, h("thead", null, h("tr", null, head.map(function (t, i) { return h("th", { class: i ? "tgr-n" : null }, t); }))),
          h("tbody", null, rows.map(function (r) { return h("tr", null, r.map(function (c, i) { return h("td", { class: i ? "tgr-n" : null }, c); })); })))) : chart());
    }

    // ------------------------------------------------------------ the numbers on top
    function figures(d) {
      var l = d.library, total = l[0].total + l[1].total, seen = l[0].scanned + l[1].scanned, a = d.added, r = d.right, w = d.waiting, enough = r.tags[1] >= 10;
      function fig(label, value, note, title) { return h("div", { class: "tgr-fig", title: title }, h("span", { class: "tgr-lab" }, label), h("b", { text: value }), h("span", { class: "tgr-dim" }, note)); }
      var names = r.names[1] >= 10 ? T(", names " + pct(share(r.names[0], r.names[1])), ", Namen " + pct(share(r.names[0], r.names[1]))) : "";
      return h("div", { class: "tgr-figs" },
        fig(T("Looked at by the AI", "Von der KI angesehen"), num(seen), T(pct(share(seen, total)) + " of your library", pct(share(seen, total)) + " deiner Bibliothek")),
        fig(T("Decided by you", "Von dir entschieden"), num(d.decided.stacks), T(num(d.decided.week) + " of them in the last 7 days", "davon " + num(d.decided.week) + " in den letzten 7 Tagen"), T("Pictures and scenes. Near copies count once.", "Bilder und Szenen. Fast gleiche zählen einmal.")),
        fig(T("Put into Stash", "In Stash eingetragen"), num(a.tags + a.names + a.texts), T(many(a.tags, "tag", "tags") + ", " + many(a.names, "name", "names") + ", " + many(a.texts, "description", "descriptions"), many(a.tags, "Tag", "Tags") + ", " + many(a.names, "Name", "Namen") + ", " + many(a.texts, "Beschreibung", "Beschreibungen"))),
        fig(T("Right when it was sure", "Richtig, wenn sie sicher war"), enough ? pct(share(r.tags[0], r.tags[1])) : "–", enough ? T("of " + num(r.tags[1]) + " tags you checked", "von " + num(r.tags[1]) + " geprüften Tags") + names : T("known after 10 answers", "bekannt nach 10 Antworten"), T("Sure means: it said 75 % or more.", "Sicher heißt: Sie sagte 75 % oder mehr.")),
        fig(T("Longest run without a mistake", "Längste Serie ohne Fehler"), num(d.run), T("sure tags in a row", "sichere Tags nacheinander")),
        fig(T("Waiting for you", "Wartet auf dich"), num(w.tags + w.names), d.speed && w.stacks ? T("sure suggestions, about " + kit.dur(60 * w.stacks / d.speed) + " at your speed", "sichere Vorschläge, etwa " + kit.dur(60 * w.stacks / d.speed) + " in deinem Tempo") : T("sure suggestions", "sichere Vorschläge"),
          d.speed ? T("In the grid you decide on about " + num(Math.round(d.speed)) + " pictures per minute.", "Im Raster entscheidest du etwa " + num(Math.round(d.speed)) + " Bilder pro Minute.") : null));
    }

    // ------------------------------------------------------------ the two big tables
    function known(x) { return x.right !== null && x.n >= 5; }
    function list(key, rows) {
      var who = key === "people", s = sort[key], most = innerWidth >= 2200 ? Math.max(12, Math.min(40, Math.round((innerHeight - 330) / 28))) : 12, top = Math.max.apply(null, rows.map(function (x) { return x.found; }).concat([1]));
      var heads = [["name", who ? T("Performer", "Darsteller") : "Tag", ""], ["found", T("AI finds", "KI findet"), T("Pictures and scenes where it says 75 % or more", "Bilder und Szenen, bei denen sie 75 % oder mehr sagt")],
        ["open", T("Open", "Offen"), T("Found, but not in Stash and not answered yet", "Gefunden, aber nicht in Stash und noch nicht beantwortet")],
        ["right", T("Right", "Richtig"), T("How many of the open ones are right, going by your answers. The line shows the margin of error. Pale: fewer than 5 answers, only an estimate.", "Wie viele der offenen stimmen, nach deinen Antworten. Der Strich zeigt die Fehlerspanne. Blass: unter 5 Antworten, nur eine Schätzung.")],
        ["said", T("You said", "Du sagtest"), T("Your answers: yes and no", "Deine Antworten: ja und nein")],
        ["again", T("Finds yours", "Findet deine"), T("Of the ones that already had this " + (who ? "name" : "tag") + " from you: how many does the AI find on its own?", "Von denen, die " + (who ? "diesen Namen" : "diesen Tag") + " schon von dir hatten: Wie viele findet die KI selbst?")]];
      function value(x) { return { name: x.name.toLowerCase(), found: x.found, open: x.open, right: known(x) ? x.right : null, said: x.yes + x.no, again: x.own >= 10 ? x.again / x.own : null }[s.by]; }
      var l = rows.slice().sort(function (a, b) {
        var p = value(a), q = value(b);
        if (p === null || q === null) return (p === null) - (q === null) || b.found - a.found;       // unknown ones are always last
        return (p < q ? -1 : p > q ? 1 : 0) * (s.up ? 1 : -1) || b.found - a.found;
      });
      var few = all[key] ? l : l.slice(0, most);
      return h("section", { class: "tgr-card tgr-list " + (who ? "names" : "tags") }, h("h3", null, who ? T("Performers", "Darsteller") : "Tags"),
        !rows.length ? h("p", { class: "tgr-dim" }, who ? T("No performer recognized yet.", "Noch kein Darsteller erkannt.") : T("No tag is switched on, or nothing is scanned yet.", "Kein Tag ist eingeschaltet, oder es ist noch nichts gescannt.")) :
        [h("div", { class: "tgr-wrap" }, h("table", { class: "tgr-table" }, h("thead", null, h("tr", null, heads.map(function (c, i) {
          var on = s.by === c[0];
          return h("th", { class: i > 1 && i !== 3 ? "tgr-n" : null, "aria-sort": on ? (s.up ? "ascending" : "descending") : null }, h("button", { title: c[2], onclick: function () { s.up = on ? !s.up : c[0] === "name"; s.by = c[0]; kit.draw("stats"); } }, c[1], h("i", null, on ? (s.up ? " ▲" : " ▼") : "")));
        }))), h("tbody", null, few.map(function (x) {
          var a = x.right === null ? 0 : Math.max(0, x.right - x.margin), b = x.right === null ? 0 : Math.min(100, x.right + x.margin);
          return h("tr", null, h("td", null, h("button", { class: "tgr-b link tight nm", title: T("Show these in the grid", "Diese im Raster zeigen"), onclick: function () { kit.review(who ? { perf: { id: x.id, name: x.name } } : { tags: [x.id] }); } }, x.name)),
            h("td", null, h("div", { class: "tgr-cell" }, h("span", { class: "tgr-hb" }, x.found > 0 && h("i", { style: "width:" + 100 * x.found / top + "%" })), h("span", { class: "tgr-n" }, num(x.found)))),
            h("td", { class: "tgr-n" }, num(x.open)),
            h("td", null, x.right === null ? h("span", { class: "tgr-dim" }, "–") : h("div", { class: "tgr-cell" + (known(x) ? "" : " pale") }, h("span", { class: "tgr-dot" }, h("i", { style: "left:" + a + "%;width:" + (b - a) + "%" }), h("b", { style: "left:" + x.right + "%" })), h("span", { class: "tgr-n" }, x.right + " % ±" + x.margin))),
            h("td", { class: "tgr-n" }, x.yes + x.no ? num(x.yes) + " ✓  " + num(x.no) + " ✕" : h("span", { class: "tgr-dim" }, "–")),
            h("td", { class: "tgr-n" }, x.own >= 10 ? h("span", { title: T(num(x.again) + " of " + num(x.own), num(x.again) + " von " + num(x.own)) }, pct(share(x.again, x.own))) : h("span", { class: "tgr-dim" }, "–")));
        })))), l.length > most && h("button", { class: "tgr-b link left", onclick: function () { all[key] = !all[key]; kit.draw("stats"); } }, all[key] ? T("Show fewer", "Weniger zeigen") : T("Show all " + num(l.length), "Alle " + num(l.length) + " zeigen"))]);
    }

    // ------------------------------------------------------------ worth knowing
    function notable(d) {
      var sure = d.tags.filter(known), out = [], best, own = 0, again = 0;
      function pick(l, f) { return l.reduce(function (a, x) { return !a || f(x) > f(a) ? x : a; }, null); }
      function line(label, name, note, go) { out.push([label, h("button", { class: "tgr-b link tight nm", onclick: go }, name), note]); }
      function tag(x) { return function () { kit.review({ tags: [x.id] }); }; }
      if ((best = pick(sure, function (x) { return x.right - x.margin; }))) line(T("It knows this one best", "Das kann sie am besten"), best.name, best.right + " % ±" + best.margin, tag(best));
      if (sure.length > 1 && (best = pick(sure, function (x) { return -x.right - x.margin; }))) line(T("It struggles with", "Damit tut sie sich schwer"), best.name, best.right + " % ±" + best.margin, tag(best));
      if ((best = pick(d.tags.filter(function (x) { return x.now > x.before; }), function (x) { return x.now - x.before; }))) line(T("It has learned most from you", "Das hat sie am meisten von dir gelernt"), best.name, pct(best.before) + " → " + pct(best.now), tag(best));
      if ((best = pick(d.tags.filter(function (x) { return x.open; }), function (x) { return x.open; }))) line(T("Most often missing in Stash", "Fehlt in Stash am häufigsten"), best.name, T(num(best.open) + " open", num(best.open) + " offen"), tag(best));
      if ((best = pick(d.people.filter(function (x) { return x.found; }), function (x) { return x.found; }))) { var p = best; line(T("Recognized most often", "Am häufigsten erkannt"), p.name, num(p.found) + " ×", function () { kit.review({ perf: { id: p.id, name: p.name } }); }); }
      d.tags.forEach(function (x) { own += x.own; again += x.again; });
      if (own >= 50) out.push([T("Of the tags you had set yourself, it finds", "Von den Tags, die du selbst gesetzt hattest, findet sie"), h("b", null, pct(share(again, own))), T("again on its own", "von allein wieder")]);
      return h("section", { class: "tgr-card" }, h("h3", null, T("Worth knowing", "Gut zu wissen")), out.length ? h("dl", { class: "tgr-dl" }, out.map(function (o) { return h("div", null, h("dt", null, o[0]), h("dd", null, o[1], " ", h("span", { class: "tgr-dim" }, o[2]))); })) : h("p", { class: "tgr-dim" }, T("Comes with your first answers.", "Kommt mit deinen ersten Antworten.")));
    }

    // ------------------------------------------------------------ charts
    /* What the AI said against what was true. */
    function trust(d) {
      var sets = [["tags", "Tags", d.trust.tags], ["names", T("Performers", "Darsteller"), d.trust.names]].map(function (s) { return { cls: s[0], name: s[1], at: s[2].filter(function (p) { return p[2] >= 5; }) }; }).filter(function (s) { return s.at.length; });
      var rows = [], n = 0, off = 0;
      sets.forEach(function (s) { s.at.forEach(function (p) { rows.push([s.name, pct(p[0]), pct(p[1]), num(p[2])]); if (s === sets[0]) { n += p[2]; off += p[2] * (p[1] - p[0]); } }); });
      off = Math.round(off / (n || 1));
      var note = !n ? null : Math.abs(off) < 4 ? T("Yes. When it says 80 %, about 80 of 100 are right.", "Ja. Wenn sie 80 % sagt, stimmen etwa 80 von 100.") : off > 0 ? T("Yes, it is even modest: it is right " + off + " points more often than it says.", "Ja, sie ist sogar bescheiden: Sie hat " + off + " Punkte öfter recht, als sie sagt.") : T("Not quite: it is right " + -off + " points less often than it says.", "Nicht ganz: Sie hat " + -off + " Punkte seltener recht, als sie sagt.");
      return card("trust", T("Can you trust the percentages?", "Kann man den Prozenten trauen?"), note, function () {
        var ticks = [0, 25, 50, 75, 100], dots = [];
        sets.forEach(function (s) { s.at.forEach(function (p) { dots.push(mark(h("span", { class: "tgr-pt " + s.cls, role: "img", style: "left:" + p[0] + "%;bottom:" + p[1] + "%" }), s.name, [[pct(p[1]), T("were right", "stimmten")], [pct(p[0]), T("is what it said", "hatte sie gesagt")], [num(p[2]), T("answers", "Antworten")]])); }); });
        return h("div", null, legend(sets.map(function (s) { return ["dot " + s.cls, s.name]; }).concat([["ref", T("exactly right", "genau richtig")]])),
          h("div", { class: "tgr-plot" }, ticks.map(function (t) { return h("span", { class: "gy", style: "bottom:" + t + "%" }, h("small", null, t + " %")); }), ticks.map(function (t) { return h("span", { class: "tx", style: "left:" + t + "%" }, h("small", null, t + " %")); }),
            svg("svg", { viewBox: "0 0 100 100", preserveAspectRatio: "none", "aria-hidden": "true" }, [svg("line", { x1: 0, y1: 100, x2: 100, y2: 0, "class": "ref" })].concat(sets.map(function (s) { return svg("polyline", { points: s.at.map(function (p) { return p[0] + "," + (100 - p[1]); }).join(" "), "class": s.cls }); }))), rove(dots)),
          h("div", { class: "tgr-axis" }, T("Across: what the AI said. Up: how often it was right.", "Nach rechts: was die KI sagte. Nach oben: wie oft es stimmte.")));
      }, [T("Kind", "Art"), T("AI said", "KI sagte"), T("Was right", "Stimmte"), T("Answers", "Antworten")], rows, T("Needs a few more answers from you.", "Dafür braucht sie noch ein paar Antworten von dir."));
    }

    /* The same answers judged without and with learning. */
    function taught(d) {
      var l = d.tags.filter(function (t) { return t.before !== undefined; }).sort(function (a, b) { return (b.yes + b.no) - (a.yes + a.no); }), g = d.learned;
      var some = l.slice(0, 8), low = some.some(function (t) { return t.before < 50 || t.now < 50; }) ? 0 : 50;
      function at(v) { return 100 * (v - low) / (100 - low); }
      return card("taught", T("What your answers have taught it", "Was sie aus deinen Antworten gelernt hat"), g && (g.now - g.before < 1 ? T("Not much yet: it had " + pct(g.before) + " of them right without you. It learns most where it is unsure, and from a “no”.", "Noch wenig: Bei " + pct(g.before) + " davon lag sie schon ohne dich richtig. Am meisten lernt sie, wo sie unsicher ist, und aus einem „nein“.")
        : T("Without them it would get " + pct(g.before) + " of your answers right, now it is " + pct(g.now) + ".", "Ohne sie läge sie bei " + pct(g.before) + " deiner Antworten richtig, jetzt sind es " + pct(g.now) + ".")), function () {
        return h("div", null, legend([["dot before", T("before", "vorher")], ["dot tags", T("now", "jetzt")]]), h("div", { class: "tgr-bells" }, rove(some.map(function (t) {
          var a = Math.min(t.before, t.now), b = Math.max(t.before, t.now);
          return mark(h("div", { class: "tgr-bell", role: "img" }, h("span", { class: "nm" }, t.name), h("span", { class: "tr" }, h("i", { style: "left:" + at(a) + "%;width:" + (at(b) - at(a)) + "%" }), h("b", { class: "before", style: "left:" + at(t.before) + "%" }), h("b", { class: "tags", style: "left:" + at(t.now) + "%" })), h("span", { class: "tgr-n" }, pct(t.now))),
            t.name, [[pct(t.now), T("right now", "richtig jetzt")], [pct(t.before), T("before your answers", "vor deinen Antworten")], [num(t.yes + t.no), T("answers", "Antworten")]]);
        }))), h("div", { class: "tgr-bell axis" }, h("span"), h("span", { class: "tr" }, [low, (low + 100) / 2, 100].map(function (v) { return h("small", { style: "left:" + at(v) + "%" }, v + " %"); })), h("span")),
          l.length > some.length && h("div", { class: "tgr-axis" }, T("The " + some.length + " tags with the most answers, the others are in the table.", "Die " + some.length + " Tags mit den meisten Antworten, die anderen stehen in der Tabelle.")));
      }, ["Tag", T("Before", "Vorher"), T("Now", "Jetzt"), T("Answers", "Antworten")], l.map(function (t) { return [t.name, pct(t.before), pct(t.now), num(t.yes + t.no)]; }), T("Needs tags with at least 10 answers, some yes and some no.", "Braucht Tags mit mindestens 10 Antworten, teils ja, teils nein."));
    }

    function daily(d) {
      var l = d.days, top = 0, best = 0, sum = 0;
      l.forEach(function (x, i) { sum += x[1]; if (x[1] >= top) { top = x[1]; best = i; } });
      return card("daily", T("Your last 30 days", "Deine letzten 30 Tage"), top > 0 && T(num(sum) + " pictures and scenes decided. Best day: " + day(l[best][0], PLAIN) + ".", num(sum) + " Bilder und Szenen entschieden. Bester Tag: " + day(l[best][0], PLAIN) + "."), function () {
        return h("div", null, h("div", { class: "tgr-days" }, rove(l.map(function (x, i) {
          return mark(h("div", { class: i === best ? "best" : "", role: "img" }, i === best && h("b", null, num(x[1])), h("i", { style: "height:" + (x[1] ? Math.max(1.5, 100 * x[1] / top) : 0) + "%" })), day(x[0], LONG), [[num(x[1]), T("decided", "entschieden")]]);
        }))), h("div", { class: "tgr-dax" }, [0, 10, 20, 29].map(function (i) { return h("small", { style: "left:" + (100 * (i + 0.5) / 30) + "%" }, i === 29 ? T("today", "heute") : day(l[i][0])); })));
      }, [T("Day", "Tag"), T("Decided", "Entschieden")], sum ? l.slice().reverse().map(function (x) { return [day(x[0], LONG), num(x[1])]; }) : [], T("Nothing decided yet.", "Noch nichts entschieden."));
    }

    function complete(d) {
      var rows = [], groups = [[T("Pictures", "Bilder"), d.library[0]], [T("Scenes", "Szenen"), d.library[1]]].filter(function (g) { return g[1].total; }).map(function (g) {
        var l = g[1];
        return [g[0] + " (" + num(l.total) + ")", [["tags", T("with tags", "mit Tags"), l.tagged, l.tagged_then], ["names", T("with performer", "mit Darsteller"), l.named, l.named_then], ["texts", T("with description", "mit Beschreibung"), l.texts, l.texts === null ? 0 : Math.min(l.total, l.texts + l.texts_here)]]
          .filter(function (m) { return m[2] !== null; }).map(function (m) { rows.push([g[0] + " " + m[1], num(m[2]), pct(share(m[2], l.total)), num(m[3]), pct(share(m[3], l.total))]); return m.concat([l.total]); })];
      });
      return card("complete", T("How complete is your library?", "Wie vollständig ist deine Bibliothek?"), null, function () {
        var marks = [], el = h("div", { class: "tgr-meters" }, groups.map(function (g) {
          return [h("b", null, g[0]), g[1].map(function (m) {
            var a = share(m[2], m[4]), b = share(m[3], m[4]) - a, row = mark(h("div", { class: "tgr-met " + m[0], role: "img" }, h("span", null, m[1]), h("span", { class: "tr" }, m[2] > 0 && h("i", { style: "width:" + a + "%" }), b > 0 && h("i", { class: "then", style: "width:" + b + "%" })), h("span", { class: "tgr-n" }, pct(a))),
              g[0] + ", " + m[1], [[num(m[2]), T("today", "heute") + " (" + pct(a) + ")"], [num(m[3]), (m[0] === "texts" ? T("with those the AI has written, but not put into Stash", "mit denen, die die KI geschrieben, aber nicht in Stash eingetragen hat") : T("with the sure suggestions", "mit den sicheren Vorschlägen")) + " (" + pct(a + b) + ")"]]);
            marks.push(row);
            return row;
          })];
        }));
        rove(marks);
        return h("div", null, legend([["today", T("today", "heute")], ["then", T("with what the AI has ready", "mit dem, was die KI bereithält")]]), el);
      }, [T("What", "Was"), T("Today", "Heute"), "%", T("With the AI", "Mit KI"), "%"], rows, "");
    }

    /* People without a name who turn up most often. */
    function strangers(d) {
      var l = d.unknown.map(function (x) { return [x, kit.face(x, x.face, 76)]; }).filter(function (x) { return x[1]; });
      return h("section", { class: "tgr-card" }, h("h3", null, T("Unknown faces you see most often", "Unbekannte Gesichter, die am häufigsten vorkommen")),
        !l.length ? h("p", { class: "tgr-dim" }, T("No unknown face that turns up at least three times.", "Kein unbekanntes Gesicht, das mindestens dreimal vorkommt.")) :
        [h("p", null, T("Click one and give it a name. The AI then looks for this person everywhere.", "Klicke eines an und gib ihm einen Namen. Die KI sucht diese Person dann überall.")),
          h("div", { class: "tgr-strangers" }, l.map(function (x) { return h("button", { title: T("Seen in " + num(x[0].n) + " pictures and scenes", "In " + num(x[0].n) + " Bildern und Szenen gesehen"), onclick: function () { kit.single(x[0].row); } }, x[1], h("span", null, num(x[0].n) + " ×")); }))]);
    }

    // ------------------------------------------------------------ the page
    async function load(fresh) {
      if (loading) return;
      loading = true;
      if (box) box.classList.add("busy");
      try { data = await kit.api("stats", { fresh: fresh === true }); failed = false; } catch (e) { failed = true; kit.oops(e); }
      loading = false;
      kit.draw("stats");
    }
    function page(el) {
      hide();
      var d = data;
      if (!d) { el.appendChild(h("div", { class: "tgr-empty" }, failed ? h("button", { class: "tgr-b", onclick: function () { load(); } }, T("Try again", "Nochmal versuchen")) : T("Counting …", "Zählt …"))); return; }
      el.appendChild(box = h("div", { class: "tgr-stats" + (loading ? " busy" : "") }, figures(d),
        h("div", { class: "tgr-statm" }, list("tags", d.tags), list("people", d.people), h("div", { class: "tgr-charts" }, trust(d), taught(d), notable(d), complete(d), daily(d), strangers(d))),
        h("div", { class: "tgr-dim" }, T("Counted at ", "Gezählt um ") + kit.clockTime(d.at) + ". ", h("button", { class: "tgr-b link tight", onclick: function () { load(true); } }, "↻ " + T("count again", "neu zählen")))));
    }
    return { load: load, page: page, hide: hide };
  };
})();
