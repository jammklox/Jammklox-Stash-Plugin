/* Tag Review - Check: which of the user's own tags and names does the AI doubt? The pictures themselves are shown in the grid. */
(window.TagReviewParts = window.TagReviewParts || {}).check = function (kit) {
  "use strict";
  var h = kit.h, T = kit.T, num = kit.num, S = kit.S, d = null, busy = false, least = 1;

  async function load() {
    busy = true; d = null; kit.draw("check");
    try { d = await kit.api("check.table", { filter: kit.keysOf(S.filter) }); } catch (e) { kit.oops(e); }
    busy = false; kit.draw("check");
  }
  function table(list, who) {
    var l = list.filter(function (x) { return x.doubt >= least; });
    if (!l.length) return h("p", { class: "tgr-dim" }, T("No doubts.", "Keine Zweifel."));
    return h("table", { class: "tgr-table" }, h("thead", null, h("tr", null, [[who ? T("Performer", "Darsteller") : "Tag"], [T("In Stash", "In Stash"), 1], [T("Doubtful", "Zweifelhaft"), 1, T("The AI gives less than 20 %.", "Die KI gibt weniger als 20 %.")],
      [T("AI finds again", "KI findet wieder"), 1, T("Of your own ones, the AI would have found this share itself. If it is low, its doubts mean little.", "Diesen Anteil deiner eigenen hätte die KI selbst gefunden. Ist er klein, bedeuten ihre Zweifel wenig.")], [""]].map(function (c) { return h("th", { class: c[1] ? "tgr-n" : null, title: c[2], text: c[0] }); }))),
      h("tbody", null, l.map(function (x) {
        return h("tr", null, h("td", null, who ? h("span", { class: "tgr-named" }, kit.mug(x.id, 48), h("b", { text: x.name })) : h("b", { text: x.name })), h("td", { class: "tgr-n" }, num(x.own)), h("td", { class: "tgr-n" }, num(x.doubt)), h("td", { class: "tgr-n" + (x.again < 50 ? " tgr-warn" : "") }, x.again + " %"),
          h("td", null, h("button", { class: "tgr-b", onclick: function () { kit.check(who ? { perf: { id: x.id, name: x.name } } : { tags: [x.id] }); } }, T("Check", "Prüfen"))));
      })));
  }
  function page(box) {
    box.appendChild(h("div", { class: "tgr-bar" }, kit.field(T("Only what matches", "Nur was passt zu"), kit.filters()), kit.field(T("Show with at least", "Zeigen ab"), kit.select(String(least), [["1", T("1 doubt", "1 Zweifel")], ["5", T("5 doubts", "5 Zweifeln")], ["20", T("20 doubts", "20 Zweifeln")], ["0", T("all", "alle")]], function (v) { least = +v; kit.draw("check"); })),
      h("p", { class: "tgr-dim self grow" }, T("Your own tags and names that do not seem to fit. Nothing is removed until you have looked at it. Tags in which the AI is weak come last.", "Deine eigenen Tags und Namen, die nicht zu passen scheinen. Entfernt wird nichts, bevor du es angesehen hast. Tags, in denen die KI schwach ist, stehen am Ende."))));
    var note = kit.filterNote();
    if (note) box.appendChild(h("div", { class: "tgr-hint" }, note));
    if (!d) { box.appendChild(h("div", { class: "tgr-empty" }, busy ? T("Comparing …", "Vergleicht …") : "")); return; }
    box.appendChild(h("div", { class: "tgr-cards wide" }, h("div", { class: "tgr-card" }, h("h3", null, "Tags"), table(d.tags)), h("div", { class: "tgr-card" }, h("h3", null, T("Performers", "Darsteller")), table(d.people, true))));
  }
  return { load: load, page: page };
};
