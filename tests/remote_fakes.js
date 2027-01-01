/* The services behind Tag Review and Body Quiz, as far as tests/test_remote.py needs them. Loaded into the page before Stash; it answers their
 * addresses itself, with pictures of the test Stash and one scene (window.film). window.asked holds what the page sent. */
(function () {
  "use strict";
  if (window.asked) return;
  const film = window.film;
  const real = window.fetch, asked = window.asked = [];
  const json = (d, status) => Promise.resolve(new Response(JSON.stringify(d), { status: status || 200, headers: { "Content-Type": "application/json" } }));
  const copy = x => JSON.parse(JSON.stringify(x));

  // ------------------------------------------------------------ Tag Review
  const TAGS = [[101, "Beach", 95], [102, "Sunset", 88], [103, "Boat", 60], [104, "Dog", 35], [105, "Umbrella", 12]], USED = TAGS.map(t => ({ id: t[0], name: t[1], used: 9, n: 40, yes: 20, on: true }));
  const item = (row, more) => Object.assign({ row, id: row, kind: 0, w: 800, h: 600, dur: 0, more: [] }, more);
  let undo = null, n = 0;
  const step = label => { n++; undo = { id: n, label, ts: Date.now() / 1000 }; return n; };
  const next = q => {
    const row = q.row || [1, 2, 3, 4, 5, 6].filter(r => !(q.skip || []).includes(r))[0];
    if (!row) return { item: null, left: 0 };
    const scene = row === 3;
    return { left: 6, item: item(row, { kind: scene ? 1 : 0, id: scene ? film : row, dur: scene ? 600 : 0, more: row === 2 ? [7, 8] : [], file: "picture-" + row + ".jpg", zip: false, details: "", desc: row === 1 ? "Two people at the sea. It is evening." : null, written: 0, mine: false,
      has: [{ id: 7, name: "Outdoor" }], who: { has: [], faces: row === 1 ? [{ face: 5, box: [.3, .2, .5, .5], t: 0, perf: null, seen: 0, cand: [{ id: 1, name: "Anna", p: 91 }, { id: 2, name: "Berta", p: 22 }] }] : [] },
      tags: TAGS.map(t => ({ id: t[0], name: t[1], p: t[2], m: 5, n: 40, at: scene ? 30 : null })), low: 3 }) };
  };
  const service = {
    state: () => ({ items: { pictures: [20, 20], scenes: [13, 13], left_out: 0, failed: 0 }, tags: USED, learning: false, few: false, ready: true, busy: null, scan: { state: "idle", done: 0, failed: 0, total: 0 }, settings: {}, viewer: false, undo, faces: 9, describer: false,
      inbox: { new: 0, clear: 0 }, funscript: {}, genders: {}, words: {}, job: null, slow_by: [], private: 0, descs: 0, descs_open: 0, descs_in: 0 }),
    next, tags: () => ({ tags: USED.concat([{ id: 201, name: "Lighthouse", used: 3, on: false }, { id: 202, name: "Lake", used: 5, on: false }]) }),
    solo: () => ({ action: step("saved"), texts: [] }), delete: () => ({}), undo: () => { const l = undo ? undo.label : ""; undo = null; return { label: l }; },
    "swipe.cards": q => ({ left: null, cards: [item(1, { tag: 101, name: "Beach", p: 95 }), item(2, { perf: 1, name: "Anna", p: 71, face: 5, box: [.3, .2, .5, .5], t: 0, more: [7] }), item(3, { kind: 1, id: film, dur: 600, tag: 102, name: "Sunset", p: 64, at: 30 }), item(4, { tag: 103, name: "Boat", p: 55 }),
      item(5, { tag: 104, name: "Dog", p: 40 }), item(6, { tag: 101, name: "Beach", p: 90 })].filter(c => !(q.skip || []).includes(c.row)) }),
    "swipe.save": q => ({ actions: q.answers.map(a => step(a.yes ? "yes" : "no")) }),
    batch: () => ({ items: [1, 2, 3, 4].map(r => item(r, { p: { 101: 90 - r }, have: [], who: { has: [], faces: [] } })), stacks: 4, open: 4, hist: new Array(20).fill(1), acc: { 101: { right: 90, margin: 4, n: 60 } } }),
    save: () => ({ action: step("page") }), "persons.looks": () => ({ looks: {} }), people: () => ({ list: [] })
  };

  // ------------------------------------------------------------ Body Quiz
  const WHO = [{ id: 1, name: "Anna" }, { id: 2, name: "Berta" }, { id: 3, name: "Carla" }, { id: 4, name: "Dora" }], pic = i => "/image/" + i + "/thumbnail";
  const ROUNDS = [
    [{ type: "who", images: [pic(1)], choices: WHO, hints: true }, b => b.performer_id === 1, { performer: WHO[0], answer: { performer_id: 1 } }],
    [{ type: "who", images: [pic(2)], choices: null, text: true, hints: false }, b => b.performer_id === 2 || b.text === "Berta", { performer: WHO[1], answer: { performer_id: 2 } }],
    [{ type: "same", images: [pic(3), pic(4)] }, b => b.same === true, { performer: WHO[0], answer: { same: true }, performers: [WHO[0], WHO[0]] }],
    [{ type: "match", images: [pic(1), pic(2), pic(3)], choices: WHO.slice(0, 3) }, b => b.pairs[0] === 2 && b.pairs[1] === 1 && b.pairs[2] === 3, { performer: WHO[0], answer: { pairs: [2, 1, 3] }, pairs: [WHO[1], WHO[0], WHO[2]] }],
    [{ type: "find", images: [pic(5), pic(6), pic(7), pic(8)], performer: WHO[2] }, b => b.index === 2, { performer: WHO[2], answer: { index: 2 }, performers: WHO }]
  ];
  const settings = { name: "Mixed", rounds: ROUNDS.length, autocomplete: true, lives: 3, auto_next: 0, right: { messages: ["Yes!"], message: true, effects: [] }, wrong: { messages: ["No."], message: true, performer: true, effects: [] } };
  let game = null;
  const sum = () => ({ score: game.score, correct: game.correct, total: ROUNDS.length, best_streak: 2, recorded: false, reason: null, story: null });
  const now = () => ({ id: 7, mode: "who", score: game.score, streak: 0, best_streak: 0, correct: game.correct, total: game.at + 1, lives: 3, shields: null, on_fire: false, round: game.at + 1, rounds: ROUNDS.length, time_left: null, level: 0, finished: false, story: null });
  const round = () => copy(Object.assign({ no: game.at + 1, limit: 0, zoomable: false }, ROUNDS[game.at][0]));
  const quiz = {
    status: () => ({ settings: { block_streams: true } }), "game/meta": () => ({ parts: {}, modes: { who: "Who is it?" }, ready: { parts: {}, indexed: 20, with_performers: 20, last_sync: 0 } }),
    "game/presets": () => ({ presets: [{ id: "mixed", name: "Mixed", mode: "who", wrapper: "none", parts: [] }, { id: "easy", name: "Easy", mode: "who", wrapper: "none", parts: [] }] }), "game/players": () => ({ players: [] }), "game/stickers": () => ({ stickers: [] }),
    "game/pool-info": () => ({ performers: 4, pictures: 20 }), "game/start": () => { game = { at: 0, score: 0, correct: 0 }; return { settings, session: now(), round: round() }; },
    "game/s/7/next": () => { game.at++; return game.at < ROUNDS.length ? { state: now(), round: round() } : { state: now(), round: null, summary: sum() }; },
    "game/s/7/answer": b => {
      const ok = ROUNDS[game.at][1](b); if (ok) { game.correct++; game.score += 100; }
      return Object.assign({ correct: ok, fraction: ok ? 1 : 0, timeout: false, points: ok ? 100 : 0, ms: 900, events: [], solution: ROUNDS[game.at][2], chosen: null, reveal: [], clip: null, state: now() }, game.at === ROUNDS.length - 1 ? { summary: sum() } : {});
    },
    "game/s/7/hint": () => ({ hint: "Blond" }), "game/s/7/names": q => ({ names: WHO.filter(p => p.name.toLowerCase().includes(q)) }), "game/s/7/end": () => ({ summary: sum(), state: now() })
  };

  window.fetch = function (u, o) {
    const at = new URL(typeof u === "string" ? u : u.url, location.href), body = o && o.body && typeof o.body === "string" ? JSON.parse(o.body) : undefined, a = at.port === "9996" && at.pathname.replace("/api/", ""), b = at.pathname.startsWith("/beta-safe-api/") && at.pathname.replace("/beta-safe-api/", "");
    if (!a && !b) return real.apply(this, arguments);
    const f = a ? service[a] : quiz[b];
    if (!/^(state|status)$/.test(a || b)) asked.push([a || b, body === undefined ? at.searchParams.get("q") : body]);
    return f ? json(copy(f(body === undefined ? (at.searchParams.get("q") || "").toLowerCase() : body))) : json({ error: "unknown: " + (a || b) }, 404);
  };
})();
