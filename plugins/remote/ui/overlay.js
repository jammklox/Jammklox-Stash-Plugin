/* Remote Control - what the phone makes visible on the TV: short messages, a pointer, a frame around the thing the arrows are at, and black.
 * Used by the page for the TV and, if switched on, by normal pages of Stash. The looks are in agent.css. */
(function () {
  "use strict";
  var R = window.StashRemote, h = R.h, over = null;
  R.overlay = function () {
    if (over) return over;
    var ring = h("div", { cls: "rmt-ring" }), say = h("div", { cls: "rmt-say" }), black = h("div", { cls: "rmt-black", tabindex: "-1" }), point = h("div", { cls: "rmt-point" }), root, saying = 0, was = null;
    point.innerHTML = '<svg viewBox="0 0 24 24"><path d="M4 2.500l15.500 9-6.700 1.700 4 6.900-2.700 1.500-3.900-6.900L5.500 19.500z"/></svg><i></i>';
    root = h("div", { id: "rmt-over" }, ring, say, black, point);
    /* While something is in full screen, only what is inside of it can be seen. */
    function place() {
      var f = document.fullscreenElement, to = f && !/^(VIDEO|IFRAME|IMG|CANVAS)$/.test(f.tagName) ? f : document.body;
      if (root.parentNode !== to) to.appendChild(root);
    }
    function wake(e) { e.preventDefault(); e.stopPropagation(); R.screen.do("dark", false); }
    ["click", "keydown", "touchend"].forEach(function (t) { black.addEventListener(t, wake); });
    document.addEventListener("fullscreenchange", place);
    over = {
      /* level: 0 to 1 draws a bar */
      say: function (icon, text, level) {
        if (R.keep("quiet")) return;
        place();
        say.textContent = "";
        if (icon) say.appendChild(R.icon(icon));
        say.appendChild(h("span", { text: text }));
        if (level !== undefined && level !== null) say.appendChild(h("i", null, h("b", { style: { width: R.clamp(level, 0, 1) * 100 + "%" } })));
        say.classList.add("on");
        clearTimeout(saying); saying = setTimeout(function () { say.classList.remove("on"); }, 1500);
      },
      dark: function (on) {
        place();
        black.classList.toggle("on", on);
        if (on) { was = document.activeElement; black.focus({ preventScroll: true }); } else if (was && was.isConnected && was.focus) was.focus({ preventScroll: true });
      },
      ring: function (r) {
        ring.classList.toggle("on", !!r);
        if (r) { place(); ring.style.transform = "translate(" + (r.left - 5) + "px," + (r.top - 5) + "px)"; ring.style.width = r.width + 10 + "px"; ring.style.height = r.height + 10 + "px"; }
      },
      point: function (x, y, tap) {
        point.classList.toggle("on", x !== null);
        if (x === null) return;
        place();
        point.style.transform = "translate(" + x + "px," + y + "px)";
        if (tap) { point.classList.remove("tap"); void point.offsetWidth; point.classList.add("tap"); }
      }
    };
    return over;
  };
})();
