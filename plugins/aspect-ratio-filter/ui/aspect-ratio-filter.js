/* Aspect Ratio Filter - the section "Aspect ratio" in the sidebar of Stash's own lists of pictures and scenes.
 * The choice is kept as one of Stash's "custom field" conditions with the name "Aspect ratio". So it is in the address, in the labels above
 * the list and in saved filters without any work here, and nothing is ever written to a picture. Stash itself cannot answer it. When the
 * page asks for a list with such a condition, we ask Stash's database which items match (querySQL, only ever SELECT), and then ask Stash
 * for exactly these. */
(function () {
  "use strict";
  var P = window.PluginApi, R = P && P.React;
  if (!R || !P.patch) return;
  var e = R.createElement, FIELD = "Aspect ratio", DEV = 3, MAX_DEV = 25, MOST = 12;
  var KEEP = 60000, STEP = 5000;                       // ms that answers of Stash are used again; ids per request
  var german = false;
  function T(en, de) { return german ? de : en; }

  // ------------------------------------------------------------ one entry: {n: "16:9", m: exact | dev | wider | narrower, d: 3, eq, both}
  /* "21:9" is a name and not a number: the screens sold under it have 2560x1080 (64:27) and 3440x1440 (43:18). */
  var ALSO = { "21:9": ["64:27", "43:18"], "9:21": ["27:64", "18:43"] };

  function value(n) { var p = n.split(":"); return p[0] / p[1]; }
  function flip(n) { return n.split(":").reverse().join(":"); }
  function gcd(a, b) { return b ? gcd(b, a % b) : a; }
  /* 16:9, 16/9, 2.35, 2,35:1 or 1920x1080 -> "16:9". Everything else -> "" */
  function name(text) {
    var m = /^(\d{1,5}(?:[.,]\d{1,4})?)(?:\s*([:\/x×])\s*(\d{1,5}(?:[.,]\d{1,4})?))?$/.exec(String(text).trim().toLowerCase());
    if (!m) return "";
    var a = +m[1].replace(",", "."), b = m[3] ? +m[3].replace(",", ".") : 1;
    if (!(a > 0 && b > 0) || a / b > 50 || b / a > 50) return "";
    if (/[x×]/.test(m[2] || "") && a % 1 === 0 && b % 1 === 0) { var g = gcd(a, b); a /= g; b /= g; }
    return a + ":" + b;
  }
  function text(x) {
    var t = x.m === "exact" ? x.n + " exact" : x.m === "dev" ? x.n + " ±" + x.d + "%" : x.eq ? x.n + " or " + x.m : x.m + " than " + x.n;
    return t + (x.both ? " ⇄" : "");
  }
  function entry(t) {
    var s = String(t).trim().toLowerCase().replace(/\s+/g, " "), x = { n: "", m: "exact", d: DEV, eq: false, both: /⇄$/.test(s) }, m;
    s = s.replace(/ ?⇄$/, "");
    if ((m = /^(wider|narrower) than (.+)$/.exec(s))) { x.m = m[1]; s = m[2]; }
    else if ((m = /^(.+) or (wider|narrower)$/.exec(s))) { x.m = m[2]; x.eq = true; s = m[1]; }
    else if ((m = /^(.+?) ?± ?(\d+(?:\.\d+)?) ?%$/.exec(s))) { x.m = "dev"; x.d = Math.min(100, +m[2]); s = m[1]; }
    else s = s.replace(/ exact$/, "");
    x.n = name(s);
    return x.n ? x : null;
  }

  // ------------------------------------------------------------ does a size match? The same in JavaScript and in SQL, so change both.
  function same(x, w, h) {                             // to the pixel: 1366x768 is 16:9, because 1366 * 9 / 16 is 768 when rounded
    return [x.n].concat(ALSO[x.n] || []).some(function (n) { var r = value(n); return Math.abs(w - h * r) <= 0.5001 || Math.abs(h - w / r) <= 0.5001; });
  }
  function fits(x, w, h) {
    var r = value(x.n), long = Math.max(w, h), short = Math.min(w, h);
    if (x.both) { w = r >= 1 ? long : short; h = r >= 1 ? short : long; }
    var is = same(x, w, h), q = w / h, d = 1 + x.d / 100;
    return x.m === "exact" ? is : x.m === "dev" ? is || q >= r / d && q <= r * d : is ? x.eq : x.m === "wider" ? q > r : q < r;
  }
  var W = "coalesce(i.width, v.width)", H = "coalesce(i.height, v.height)";
  function sqlFits(x) {
    var r = value(x.n), w = W, h = H, d = 1 + x.d / 100;
    if (x.both) { w = (r >= 1 ? "max(" : "min(") + W + ", " + H + ")"; h = (r >= 1 ? "min(" : "max(") + W + ", " + H + ")"; }
    var is = "(" + [x.n].concat(ALSO[x.n] || []).map(function (n) {
      return "abs(" + w + " - " + h + " * " + value(n) + ") <= 0.5001 or abs(" + h + " - " + w + " / " + value(n) + ") <= 0.5001";
    }).join(" or ") + ")", q = w + " * 1.0 / " + h;
    if (x.m === "exact") return is;
    if (x.m === "dev") return "(" + is + " or " + q + " between " + r / d + " and " + r * d + ")";
    q += (x.m === "wider" ? " > " : " < ") + r;
    return x.eq ? "(" + is + " or " + q + ")" : "(" + q + " and not " + is + ")";
  }

  /* A rule is a list of {not, list: [entries]}: every part has to hold, and a part holds if one of its entries (or, with "not", none) fits. */
  function ruleFits(rule, w, h) {
    return w > 0 && h > 0 && rule.every(function (c) { return c.list.some(function (x) { return fits(x, w, h); }) !== c.not; });
  }
  function ruleSql(rule) {
    return [W + " > 0", H + " > 0"].concat(rule.map(function (c) { return (c.not ? "not " : "") + "(" + c.list.map(sqlFits).join(" or ") + ")"; })).join(" and ");
  }
  function mine(c) { return !!c && c.field === FIELD; }
  function ruleOf(conditions) {
    return conditions.map(function (c) {
      var not = c.modifier === "EXCLUDES" || c.modifier === "NOT_EQUALS";
      if (!not && c.modifier !== "INCLUDES" && c.modifier !== "EQUALS") throw new Error(T("only “includes” and “excludes” work here.", "hier gehen nur „beinhaltet“ und „schließt aus“."));
      return { not: not, list: (c.value || []).map(function (t) {
        var x = entry(t);
        if (!x) throw new Error(T("cannot read ", "unverständlich: ") + "“" + String(t).slice(0, 40) + "”");
        return x;
      }) };
    });
  }

  // ------------------------------------------------------------ Stash's tables; the orders are those of pkg/sqlite/image.go and scene.go
  var IMAGES = {
    t: "images", files: "images_files", fk: "image_id", find: "findImages", filter: "image_filter", ids: "image_ids", type: "FindImagesResultType", op: "FindImages", input: "ImageFilterType",
    counts: { file_count: "images_files", tag_count: "images_tags", performer_count: "performers_images" },
    own: ["id", "created_at", "updated_at", "date", "rating", "o_counter"], other: {}, day: "images.date"
  };
  var SCENES = {
    t: "scenes", files: "scenes_files", fk: "scene_id", find: "findScenes", filter: "scene_filter", ids: "scene_ids", type: "FindScenesResultType", op: "FindScenes", input: "SceneFilterType",
    counts: { file_count: "scenes_files", tag_count: "scenes_tags", performer_count: "performers_scenes", play_count: "scenes_view_dates", o_counter: "scenes_o_dates" },
    day: "coalesce(nullif(scenes.production_date, ''), scenes.date)",
    own: ["id", "created_at", "updated_at", "date", "production_date", "rating", "organized", "code", "play_duration", "resume_time"],
    other: {
      bitrate: "v.bit_rate", framerate: "v.frame_rate", duration: "v.duration", interactive: "v.interactive", interactive_speed: "v.interactive_speed",
      last_played_at: "(select max(view_date) from scenes_view_dates x where x.scene_id = scenes.id)", last_o_at: "(select max(o_date) from scenes_o_dates x where x.scene_id = scenes.id)",
      studio: "(select name from studios where studios.id = scenes.studio_id) collate NATURAL_CI"
    }
  };
  var LISTS = { FindImages: { kind: IMAGES }, FindImagesMetadata: { kind: IMAGES, sums: true }, FindScenes: { kind: SCENES } };

  /* What is shown is the first file of an item, so that one counts. Clips among the pictures are videos. */
  function source(K, listed) {
    return " from " + (listed ? "json_each(?) o cross join " + K.t + " on " + K.t + ".id = o.value" : K.t) +
      " join " + K.files + " p on p." + K.fk + " = " + K.t + ".id and p.\"primary\" = 1 join files on files.id = p.file_id" +
      " left join folders on folders.id = files.parent_folder_id left join image_files i on i.file_id = p.file_id left join video_files v on v.file_id = p.file_id";
  }
  /* Stash's order as SQL. null: one that we don't know, then Stash has to sort. */
  function order(K, f) {
    var s = f.sort || "id", d = f.direction === "DESC" ? " desc" : " asc", id = K.t + ".id", natural = " collate NATURAL_CI", by, m;
    if ((m = /^random_(\d{1,20})$/.exec(s))) {
      var n = "(" + id + " + " + (BigInt(m[1]) % BigInt(100000000)) + ")";
      by = "mod(" + n + " * " + n + " * 52959209 + " + n + " * 1047483763, 2147483647)";
    }
    else if (K.own.indexOf(s) >= 0) by = K.t + "." + s;
    else if (Object.prototype.hasOwnProperty.call(K.counts, s)) by = "(select count(*) from " + K.counts[s] + " x where x." + K.fk + " = " + id + ")";
    else if (Object.prototype.hasOwnProperty.call(K.other, s)) by = K.other[s];
    else if (s === "path") by = "coalesce(folders.path, '') || coalesce(files.basename, '')" + natural;
    else if (s === "title") by = "coalesce(" + K.t + ".title, files.basename)" + natural + d + ", folders.path" + natural;
    else if (s === "file_mod_time") by = "files.mod_time";
    else if (s === "filesize") by = "(select coalesce(sum(y.size), 0) from " + K.files + " x join files y on y.id = x.file_id where x." + K.fk + " = " + id + ")";
    else if (s === "performer_age") {                  // the youngest first, or the oldest first; without an age always last
      by = "(select coalesce(" + (d === " asc" ? "min" : "max") + "(julianday(" + K.day + ") - julianday(q.birthdate)), " + (d === " asc" ? "9223372036854775807" : "null") +
        ") from performers q join " + K.counts.performer_count + " x on x.performer_id = q.id where x." + K.fk + " = " + id + ")";
    }
    else if (s === "resolution") by = "min(" + W + ", " + H + ")";
    return by ? by + d + ", coalesce(" + K.t + ".title, " + id + ")" + natural + " asc" : null;
  }

  // ------------------------------------------------------------ asking
  /* Answers that can be used again, for example while somebody turns pages: for a minute, or longer if it took Stash long to find them.
   * Any change made on the page empties this. */
  var kept = new Map(), link = null;                   // link: how the page itself asks Stash (address and headers)
  function keep(key, make, time) {
    var k = kept.get(key);
    if (k && Date.now() - k.at < k.time) return k.p;
    var p = make(), now = { at: Date.now(), p: p, time: time || KEEP };
    kept.delete(key); kept.set(key, now);
    p.then(function () { now.time = Math.max(now.time, 30 * (Date.now() - now.at)); }, function () { if (kept.get(key) === now) kept.delete(key); });
    while (kept.size > 8) kept.delete(kept.keys().next().value);
    return p;
  }
  function answer(data) { return new Response(JSON.stringify(data), { status: 200, headers: { "Content-Type": "application/json" } }); }

  async function post(via, body, signal) {
    var r = await via.ask.call(window, via.input, Object.assign({}, via.init, { body: JSON.stringify(body), signal: signal }));
    if (!r.ok) throw Object.assign(new Error("HTTP " + r.status), { response: r });        // e.g. 401: Stash's page knows what to do
    var d = await r.json();
    if (d.errors) throw new Error(String(d.errors[0].message).slice(-300));                // the end: Stash repeats the whole question before
    return d.data;
  }
  /* Without "operationName", so that other plugins that listen to Stash's requests don't take this for a change. */
  async function sql(via, question, args, signal) {
    var d = await post(via, { query: "mutation ($sql: String!, $args: [Any]) { querySQL(sql: $sql, args: $args) { rows } }", variables: { sql: question, args: args || [] } }, signal);
    return d.querySQL.rows || [];
  }
  /* The ids that match all other conditions, as {ids: JSON list, not: false}, in Stash's order or by id (much faster). If more than half of
   * the library matches, it is quicker to ask for the others: {ids: ..., not: true}. */
  function listed(via, K, f, rest, ordered) {
    var find = { q: f.q, per_page: STEP, sort: ordered ? f.sort : "id", direction: ordered ? f.direction : "ASC" }, item = K.t;
    async function page(filter, n, per) {
      var v = { filter: Object.assign({}, find, { page: n }, per === undefined ? {} : { per_page: per }) };
      v[K.filter] = filter;
      var d = (await post(via, { operationName: K.op, variables: v, query: "query " + K.op + "($filter: FindFilterType, $" + K.filter + ": " + K.input + ", $" + K.ids + ": [Int!]) { " + K.find +
        "(filter: $filter, " + K.filter + ": $" + K.filter + ", " + K.ids + ": $" + K.ids + ") { " + (n === 1 ? "count " : "") + item + " { id } } }" }))[K.find];
      return { count: d.count, ids: d[item].map(function (x) { return +x.id; }) };
    }
    async function all(filter, first) {
      var pages = [first.ids], last = Math.ceil(first.count / STEP), next = 2;
      async function run() { while (next <= last) { var n = next++; pages[n - 1] = (await page(filter, n)).ids; } }
      await Promise.all([run(), run(), run()]);
      return JSON.stringify(Array.from(new Set([].concat.apply([], pages))));
    }
    return keep(JSON.stringify([K.t, find, rest]), async function () {
      var first = await page(rest, 1);
      if (first.count > 2 * STEP && !ordered && !f.q) {
        var total = (await page({}, 1, 0)).count, others = first.count > total / 2 ? await page({ NOT: rest }, 1) : null;
        // An empty field, like no rating, is neither "more than 3 stars" nor "not more than 3 stars". Then the numbers don't add up.
        if (others && others.count + first.count === total) return { ids: await all({ NOT: rest }, others), not: true };
      }
      return { ids: await all(rest, first), not: false };
    });
  }

  async function list(via, L, q, signal) {
    var K = L.kind, v = q.variables, f = v.filter || {}, res = {};
    try {
      var where = " where " + ruleSql(ruleOf(v[K.filter].custom_fields.filter(mine))), rest = without(v[K.filter]);
      // Tag Review's color filter can bring an order of its own ("most first")
      var by = (rest.custom_fields || []).some(function (c) { return c.field === "Color"; }) ? null : order(K, f);
      var set = !by || f.q || Object.keys(rest).length ? await listed(via, K, f, rest, !by) : null, args = set ? [set.ids] : [], from = source(K, set && !set.not);
      if (set && set.not) where += " and " + K.t + ".id not in (select value from json_each(?))";
      var sums = keep(JSON.stringify(["sums", K.t, where, f.q, rest]), function () {
        return sql(via, "select count(*), sum(files.size), sum(1.0 * " + W + " * " + H + ") / 1000000, sum(v.duration)" + from + where, args);
      });
      if (L.sums) {
        var s = (await sums)[0];
        res[K.find] = { __typename: K.type, megapixels: s[2] || 0, filesize: s[1] || 0 };
        return answer({ data: res });
      }
      var per = f.per_page === null || f.per_page === undefined ? 25 : Math.floor(+f.per_page), at = Math.max(1, Math.floor(+f.page) || 1);
      var rows = await sql(via, "select " + K.t + ".id" + from + where + " order by " + (by || "o.key") + (per < 0 ? "" : " limit " + per + " offset " + (at - 1) * per), args, signal);
      var sum = (await sums)[0], total = { count: sum[0], filesize: sum[1] || 0 }, d;
      if (K === SCENES) total.duration = sum[3] || 0;
      if (rows.length) {
        var vars = {};
        vars[K.ids] = rows.map(function (r) { return r[0]; });
        d = await post(via, Object.assign({}, q, { variables: vars }), signal);
        res[K.find] = Object.assign({}, d[K.find], total);
      } else {                                         // Stash takes an empty list for "everything", so don't ask
        res[K.find] = Object.assign({ __typename: K.type }, total);
        res[K.find][K.t] = [];
      }
      return answer({ data: res });
    } catch (x) {
      if (x.name === "AbortError") throw x;
      if (x.response) return x.response;
      return answer({ errors: [{ message: T("Aspect ratio filter: ", "Seitenverhältnis-Filter: ") + x.message }] });
    }
  }

  function without(filter) {
    var r = Object.assign({}, filter), c = (r.custom_fields || []).filter(function (x) { return !mine(x); });
    if (c.length) r.custom_fields = c; else delete r.custom_fields;
    return r;
  }
  /* The other sections of the sidebar ask for "performers with such pictures" and the like. Stash would look for a custom field that nobody
   * has and find nothing. So they get all conditions but ours, and offer a few names too many instead of none. */
  function clean(o) {
    if (Array.isArray(o)) return o.map(clean);
    if (!o || typeof o !== "object") return o;
    var r = Array.isArray(o.custom_fields) ? without(o) : Object.assign({}, o);
    Object.keys(r).forEach(function (k) { r[k] = clean(r[k]); });
    [["images_filter", "image_count"], ["scenes_filter", "scene_count"]].forEach(function (p) {
      if (o[p[0]] && Object.keys(o[p[0]]).length && !Object.keys(r[p[0]]).length) {       // nothing left: Stash's page then asks like this
        delete r[p[0]];
        if (!r[p[1]]) r[p[1]] = { value: 0, modifier: "GREATER_THAN" };
      }
    });
    return r;
  }

  /* Has to be the last one that takes over fetch: Tag Review's color filter does the same and doesn't know our condition. So this is called
   * again when the page is drawn for the first time, because all plugins are loaded by then. */
  function listen() {
    var ask = window.fetch;
    if (ask.aspectRatio) return;
    window.fetch = function (input, init) {
      var self = this, args = arguments, body = init && init.body, q;
      if (typeof body !== "string" || body.indexOf('"operationName"') < 0) return ask.apply(self, args);
      if (/"query":\s*"\s*mutation/.test(body)) {
        kept.clear();
        return ask.apply(self, args).then(function (r) { kept.clear(); return r; });
      }
      var via = link = { ask: ask, input: input, init: init };
      if (body.indexOf('"' + FIELD + '"') < 0) return ask.apply(self, args);
      try { q = JSON.parse(body); } catch (x) { return ask.apply(self, args); }
      var L = LISTS[q.operationName], c = L && q.variables && q.variables[L.kind.filter];
      if (c && (c.custom_fields || []).some(mine)) return list(via, L, q, init.signal);
      return ask.call(self, input, Object.assign({}, init, { body: JSON.stringify(Object.assign({}, q, { variables: clean(q.variables) })) }));
    };
    window.fetch.aspectRatio = true;
  }
  listen();

  // ------------------------------------------------------------ the choice <-> Stash's conditions
  function read(filter) {
    var c = filter.criteriaFor("custom_fields")[0], own = ((c && c.value) || []).filter(mine), l = [];
    own.forEach(function (x) { (x.value || []).forEach(function (t) { var y = entry(t); if (y) l.push(y); }); });
    return { list: l, how: own.length > 1 ? "all" : own.length && /EXCLUDES|NOT_EQUALS/.test(own[0].modifier) ? "none" : "any" };
  }
  function conditions(s) {
    var t = s.list.map(text);
    if (s.how === "all") return t.map(function (x) { return { field: FIELD, modifier: "INCLUDES", value: [x] }; });
    return t.length ? [{ field: FIELD, modifier: s.how === "none" ? "EXCLUDES" : "INCLUDES", value: t }] : [];
  }
  function write(filter, s) {
    var old = filter.criteriaFor("custom_fields")[0], all = ((old && old.value) || []).filter(function (c) { return !mine(c); }).concat(conditions(s));
    if (!all.length) return filter.replaceCriteria("custom_fields", []);
    var c = filter.makeCriterion("custom_fields");
    c.value = all;
    return filter.replaceCriteria("custom_fields", [c]);
  }

  // ------------------------------------------------------------ the picture: a rectangle in a quarter circle, around it what the library has
  var PRESETS = [
    ["32:9", "Double-wide screen", "Doppelt breiter Bildschirm"],
    ["3:1", "Panorama", "Panorama", IMAGES], ["2.39:1", "Cinema, wide (Scope)", "Kino, breit (Scope)", SCENES],
    ["21:9", "Ultra-wide screen", "Ultrabreiter Bildschirm"],
    ["19.5:9", "Phone screen, screenshots", "Handybildschirm, Screenshots"],
    ["2:1", "Two squares, VR, some phones", "Zwei Quadrate, VR, manche Handys"],
    ["1.85:1", "Cinema", "Kino", SCENES],
    ["16:9", "TV, video, phone video", "Fernseher, Video, Handyvideo"],
    ["16:10", "Laptop, tablet", "Laptop, Tablet"],
    ["3:2", "Cameras", "Kameras"],
    ["7:5", "Prints (13 × 18), nearly A4", "Abzüge (13 × 18), fast A4", IMAGES],
    ["4:3", "Phone photos, old TV", "Handyfotos, altes Fernsehen"],
    ["5:4", "Instagram, large format", "Instagram, Großformat"],
    ["1:1", "Square", "Quadrat"]
  ];
  var SNAP = PRESETS.reduce(function (l, p) { return l.concat(p[0] === "1:1" ? [p[0]] : [p[0], flip(p[0])]); }, []).sort(function (a, b) { return value(a) - value(b); });
  var BINS = 60, X0 = 6, Y0 = 190, RAD = 148;

  function sizes(K) {                                  // [[width, height, how many], ...] of the whole library
    return keep("sizes " + K.t, function () {
      return sql(link, "select " + W + ", " + H + ", count(*)" + source(K) + " where " + W + " > 0 and " + H + " > 0 group by 1, 2");
    }, 600000);
  }
  function count(rows, rule) {
    var n = 0;
    for (var i = 0; i < rows.length; i++) if (ruleFits(rule, rows[i][0], rows[i][1])) n += rows[i][2];
    return n;
  }
  function spot(a, r) { return (X0 + Math.cos(a) * r).toFixed(1) + " " + (Y0 - Math.sin(a) * r).toFixed(1); }

  function Fan(p) {
    var svg = R.useRef(null), box = R.useRef(null), cur = p.cur, rule = ruleOf(conditions(p.s)), sig = JSON.stringify(rule), quarter = Math.PI / 2;
    var bars = R.useMemo(function () {                 // per direction: all, and those that match
      var all = [], hit = [], most = 1, i;
      for (i = 0; i < BINS; i++) all.push(0), hit.push(0);
      (p.rows || []).forEach(function (r) {
        var b = Math.min(BINS - 1, Math.floor(Math.atan2(r[1], r[0]) / quarter * BINS));
        all[b] += r[2];
        if (rule.length && ruleFits(rule, r[0], r[1])) hit[b] += r[2];
      });
      all.forEach(function (n) { most = Math.max(most, n); });
      function path(l) {
        return l.map(function (n, b) {
          if (!n) return "";
          var a = (b + 0.12) / BINS * quarter, z = (b + 0.88) / BINS * quarter, far = RAD + 5 + 1.5 + 30 * Math.sqrt(n / most);
          return "M" + spot(a, RAD + 5) + "L" + spot(a, far) + "L" + spot(z, far) + "L" + spot(z, RAD + 5) + "Z";
        }).join("");
      }
      return [path(all), path(hit)];
    }, [p.rows, sig]);
    var area = R.useMemo(function () {                 // the directions that match, as pieces of the circle
      var d = "", from = -1, n = 360;
      for (var i = 0; i <= n; i++) {
        var a = (i + 0.5) / n * quarter, on = i < n && rule.length > 0 && ruleFits(rule, 1e6 * Math.cos(a), 1e6 * Math.sin(a));
        if (on && from < 0) from = i;
        if (!on && from >= 0) { d += "M" + X0 + " " + Y0 + "L" + spot(from / n * quarter, RAD) + "A" + RAD + " " + RAD + " 0 0 0 " + spot(i / n * quarter, RAD) + "Z"; from = -1; }
      }
      return d;
    }, [sig]);

    function point(ev) {                               // box: where the picture was when the drag began, things above it may get taller
      var b = box.current, k = 196 / b.width;
      var a = Math.atan2(Math.max(0, Y0 - (ev.clientY - b.top) * k), Math.max(0, (ev.clientX - b.left) * k - X0));
      a = Math.min(1.5, Math.max(0.07, a));
      var near = SNAP.map(function (n) { return [Math.abs(Math.atan(1 / value(n)) - a), n]; }).sort(function (x, y) { return x[0] - y[0]; })[0], r = 1 / Math.tan(a);
      p.set(near[0] < 0.02 ? near[1] : r >= 1 ? +r.toFixed(2) + ":1" : "1:" + +(1 / r).toFixed(2));
    }
    function key(ev) {
      var r = cur ? value(cur.n) : 1, n;
      if (ev.key === "ArrowRight") n = SNAP.find(function (x) { return value(x) > r * 1.0001; });
      else if (ev.key === "ArrowLeft") n = SNAP.slice().reverse().find(function (x) { return value(x) < r * 0.9999; });
      else if (ev.key === "ArrowUp" || ev.key === "ArrowDown") { r *= ev.key === "ArrowUp" ? 1.01 : 1 / 1.01; n = name(r >= 1 ? r.toFixed(2) + ":1" : "1:" + (1 / r).toFixed(2)); }
      else return;
      ev.preventDefault(); ev.stopPropagation();       // otherwise Stash turns the page
      if (n) p.set(n);
    }
    var r = cur ? value(cur.n) : 16 / 9, a = Math.atan(1 / r), w = Math.cos(a) * RAD, h = Math.sin(a) * RAD;
    return e("svg", {
      ref: svg, className: "arf-fan" + (cur ? "" : " none"), viewBox: "0 0 196 196", tabIndex: 0, role: "slider",
      "aria-label": T("Shape. Left and right: next preset, up and down: a little wider or narrower.", "Form. Links und rechts: nächste Vorgabe, hoch und runter: etwas breiter oder schmaler."),
      "aria-valuemin": 0, "aria-valuemax": 50, "aria-valuenow": +r.toFixed(3), "aria-valuetext": cur ? cur.n : T("none", "keine"), onKeyDown: key,
      onPointerDown: function (ev) { ev.currentTarget.setPointerCapture(ev.pointerId); box.current = svg.current.getBoundingClientRect(); point(ev); },
      onPointerMove: function (ev) { if (ev.buttons & 1 && box.current) point(ev); },
      onPointerUp: function () { box.current = null; }
    },
      e("title", null, T("Drag to change the shape. Around it: the shapes in your whole library.", "Ziehen ändert die Form. Außen herum: die Formen in deiner ganzen Bibliothek.")),
      e("path", { className: "arc", d: "M" + X0 + " " + Y0 + "L" + spot(0, RAD) + "A" + RAD + " " + RAD + " 0 0 0 " + spot(quarter, RAD) + "Z" }),
      e("path", { className: "area", d: area }), e("path", { className: "all", d: bars[0] }), e("path", { className: "hit", d: bars[1] }),
      p.s.list.map(function (x, i) {                   // a line for every ratio, because an exact one has no area
        return [x.n].concat(x.both ? [flip(x.n)] : []).map(function (n, k) { return e("path", { key: i + "-" + k, className: "ray", d: "M" + X0 + " " + Y0 + "L" + spot(Math.atan(1 / value(n)), RAD + 4) }); });
      }),
      e("rect", { x: X0, y: Y0 - h, width: w, height: h }),
      e("circle", { cx: X0 + w, cy: Y0 - h, r: 5.5 }),
      cur && e("text", { x: X0 + w / 2, y: Y0 - h / 2 + 5 }, cur.n));
  }

  // ------------------------------------------------------------ the section
  function Shape(p) {
    var r = value(p.n), s = 20 / Math.max(r, 1 / r);
    return e("i", { className: "arf-shape", "aria-hidden": true }, e("i", { style: { width: Math.max(4, r >= 1 ? 20 : s) + "px", height: Math.max(4, r >= 1 ? s : 20) + "px" } }));
  }
  function Choice(p) {                                 // buttons in a row, one of them is on
    return e("div", { className: "arf-any", role: "group", "aria-label": p.label }, p.of.map(function (o) {
      return e("button", { key: o[0], type: "button", className: p.value === o[0] ? "on" : "", "aria-pressed": p.value === o[0], title: o[2], onClick: function () { p.set(o[0]); } }, o[1]);
    }));
  }

  function Body(p) {
    var K = p.kind, now = read(p.filter), sig = JSON.stringify(now);
    var st = R.useState({ s: now, at: 0, next: Object.assign({ m: "dev", d: DEV, eq: false, both: false }, now.list[0], { n: "" }), tall: !!now.list[0] && value(now.list[0].n) < 1 }), v = st[0], set = st[1];
    var info = R.useState(null), rows = info[0], setRows = info[1], field = R.useState(null), typed = field[0], setTyped = field[1];
    var props = R.useRef(p), sent = R.useRef(sig), timer = R.useRef(0), latest = R.useRef(v.s), busy = R.useRef(0);
    props.current = p;
    latest.current = timer.current ? latest.current : v.s;

    R.useEffect(function () {                          // changed from outside: a label was removed, a saved filter opened, "back"
      busy.current = 0;
      if (sig === sent.current) return;
      sent.current = sig;
      clearTimeout(timer.current); timer.current = 0;
      set(function (o) { return Object.assign({}, o, { s: now, at: 0 }, now.list[0] ? { tall: value(now.list[0].n) < 1 } : {}); });
    }, [sig]);
    R.useEffect(function () {
      var on = true;
      if (link) sizes(K).then(function (r) { if (on) setRows(r); }, function () { /* the filter works without the numbers */ });
      return function () { on = false; if (timer.current) { clearTimeout(timer.current); busy.current = 0; send(); } };
    }, []);

    /* One change at a time: Stash writes every filter into the address and reads it from there again, and two changes at once can make it
     * jump back and forth between them for ever. So the next one waits until the page shows the last one (2 s at most). */
    function send() {
      if (Date.now() - busy.current < 2000) { timer.current = setTimeout(send, 50); return; }
      timer.current = 0;
      var f = write(props.current.filter, latest.current), next = JSON.stringify(read(f));
      if (next === JSON.stringify(read(props.current.filter))) return;
      sent.current = next;
      busy.current = Date.now();
      props.current.setFilter(f);
    }
    function change(s, more, wait) {
      latest.current = Object.assign({}, latest.current, s);
      set(function (o) { return Object.assign({}, o, more, { s: latest.current }); });
      clearTimeout(timer.current);
      timer.current = setTimeout(send, wait || 0);
    }

    var cur = v.s.list[v.at], x = cur || v.next;       // x: what the buttons below show. Without a ratio it is meant for the next one.
    var tall = cur && !cur.both && cur.n !== "1:1" ? value(cur.n) < 1 : v.tall && !x.both;
    /* Other properties for the chosen entry; with a ratio also the first one. */
    function edit(o, wait, more) {
      var y = Object.assign({}, x, o), l = v.s.list.slice();
      more = Object.assign({ next: Object.assign({}, y, { n: "" }) }, more);
      if (!y.n) return set(function (z) { return Object.assign({}, z, more); });
      l[Math.min(v.at, l.length)] = y;
      change({ list: l }, more, wait);
    }
    function ratio(n, wait) { edit({ n: n }, wait, value(n) === 1 ? {} : { tall: value(n) < 1 }); }
    function preset(n) { if (cur && cur.n === n) drop(v.at); else ratio(n); }
    function drop(i) {
      var l = v.s.list.filter(function (_, k) { return k !== i; });
      change({ list: l }, { at: Math.max(0, Math.min(l.length - 1, v.at > i ? v.at - 1 : v.at)) });
    }
    /* Turned by 90 degrees, "wider than 16:9" becomes "narrower than 9:16". */
    function way(to) {
      var both = to === "both", turn = !!cur && (to === "tall" ? value(cur.n) > 1 : value(cur.n) < 1), o = { both: both };
      if (turn) { o.n = flip(cur.n); o.m = { wider: "narrower", narrower: "wider" }[cur.m] || cur.m; }
      edit(o, 0, { tall: to === "tall" });
    }
    function own() {
      var n = name(typed || "");
      if (n) { setTyped(null); ratio(n); }
    }

    var many = v.s.list.length > 1, wrong = typed !== null && typed.trim() !== "" && !name(typed), names = PRESETS.filter(function (q) { return !q[3] || q[3] === K; });
    var style = JSON.stringify([x.m, x.d, x.eq, x.both, tall]);
    var counts = R.useMemo(function () {
      return rows && names.map(function (q) { return count(rows, [{ not: false, list: [Object.assign({}, x, { n: tall ? flip(q[0]) : q[0] })] }]); });
    }, [rows, style]);
    var short = R.useMemo(function () { return new Intl.NumberFormat(german ? "de" : "en", { notation: "compact", maximumFractionDigits: 1 }); }, []);

    return e("div", { className: "arf" },
      e("div", { className: "arf-list" }, v.s.list.map(function (y, i) {
        return e("span", { key: i, className: "arf-c" + (i === v.at ? " on" : "") },
          e("button", { type: "button", "aria-pressed": i === v.at, onClick: function () { set(function (o) { return Object.assign({}, o, { at: i }); }); } }, label(y)),
          e("button", { type: "button", className: "x", "aria-label": T("Remove ", "Entfernen: ") + label(y), onClick: function () { drop(i); } }, "×"));
      }), cur ? v.s.list.length < MOST && e("button", { type: "button", className: "arf-plus", onClick: function () { set(function (o) { return Object.assign({}, o, { at: v.s.list.length, next: Object.assign({}, cur, { n: "" }) }); }); } }, "+ " + T("Ratio", "Verhältnis"))
        : e("span", { className: "arf-dim" }, v.s.list.length ? T("choose another one", "noch eins auswählen") : T("Choose a format or drag the corner.", "Format wählen oder an der Ecke ziehen."))),
      e(Choice, {
        label: T("Direction", "Richtung"), value: x.both ? "both" : tall ? "tall" : "wide", set: way,
        of: [["wide", T("Landscape", "Quer")], ["tall", T("Portrait", "Hoch")], ["both", T("Both", "Beides"), T("The same shape, no matter which way it is turned", "Dieselbe Form, egal wie herum")]]
      }),
      e(Fan, { cur: cur, s: v.s, rows: rows, set: function (n) { ratio(n, 450); } }),
      e("div", { className: "arf-quick" }, names.map(function (q, i) {
        var n = tall ? flip(q[0]) : q[0], c = counts && counts[i];
        return e("button", { key: q[0], type: "button", className: cur && cur.n === n ? "on" : "", "aria-pressed": !!cur && cur.n === n, onClick: function () { preset(n); },
          title: T(q[1], q[2]) + (counts ? "\n" + T(c.toLocaleString("en") + " in the whole library with the setting below", c.toLocaleString("de") + " in der ganzen Bibliothek mit der Einstellung unten") : "") },
          e(Shape, { n: n }), e("b", null, n), e("small", null, counts ? short.format(c) : " "));
      })),
      e("label", { className: "arf-own" }, e("span", null, T("Other", "Andere")),
        e("input", { type: "text", className: "form-control bg-secondary text-white", value: typed === null ? (cur ? cur.n : "") : typed, placeholder: "2.35, 1920x800", "aria-invalid": wrong,
          onChange: function (ev) { setTyped(ev.target.value); }, onBlur: function () { own(); if (!name(typed || "")) setTyped(null); }, onKeyDown: function (ev) { if (ev.key === "Enter") own(); } })),
      e(Choice, {
        label: T("How exactly", "Wie genau"), value: x.m, set: function (m) { edit({ m: m }); },
        of: [["exact", T("Exact", "Genau"), T("To the pixel", "Auf den Pixel genau")], ["dev", "± %", T("With a deviation", "Mit Abweichung")],
          ["wider", T("Wider", "Breiter"), T("All wider formats", "Alle breiteren Formate")], ["narrower", T("Narrower", "Schmaler"), T("All narrower formats", "Alle schmaleren Formate")]]
      }),
      x.m === "dev" && e("label", { className: "arf-slide" }, e("span", null, T("Deviation", "Abweichung")), e("output", null, "± " + x.d + " %"),
        e("input", { type: "range", min: 1, max: Math.max(MAX_DEV, x.d), value: x.d, onChange: function (ev) { edit({ d: +ev.target.value }, 450); } })),
      (x.m === "wider" || x.m === "narrower") && e("label", { className: "arf-check" }, e("input", { type: "checkbox", checked: x.eq, onChange: function (ev) { edit({ eq: ev.target.checked }); } }),
        T((x.n || "The ratio") + " itself too", (x.n || "Das Verhältnis") + " selbst auch")),
      v.s.list.length > 0 && e(Choice, {
        label: T("What to do with it", "Was damit geschieht"), value: !many && v.s.how === "all" ? "any" : v.s.how, set: function (h) { change({ how: h }); },
        of: many ? [["any", T("One of them", "Eins davon")], ["all", T("All", "Alle"), T("For a range: wider than 4:3 and narrower than 16:9", "Für einen Bereich: breiter als 4:3 und schmaler als 16:9")], ["none", T("None", "Keins"), T("Everything else", "Alles andere")]]
          : [["any", T("Show", "Zeigen")], ["none", T("Hide", "Ausblenden"), T("Everything else", "Alles andere")]]
      }));
  }
  function label(x) {
    return (x.m === "wider" ? (x.eq ? "≥ " : "> ") : x.m === "narrower" ? (x.eq ? "≤ " : "< ") : x.m === "exact" ? "= " : "") + x.n + (x.m === "dev" ? " ±" + x.d + "%" : "") + (x.both ? " ⇄" : "");
  }

  function Section(p) {
    var B = P.libraries.Bootstrap, F = P.libraries.FontAwesomeSolid, I = P.libraries.ReactFontAwesome.FontAwesomeIcon;
    german = /^de/i.test(P.libraries.Intl.useIntl().locale);
    var active = read(p.filter), o = R.useState(active.list.length > 0 || localStorage.getItem("aspect-ratio-open") === "1"), open = o[0];
    return e("div", { className: "sidebar-section arf-section", "data-type": "aspect-ratio" },
      e("div", { className: "collapse-header" }, e(B.Button, { className: "minimal collapse-button", "aria-expanded": open, onClick: function () { localStorage.setItem("aspect-ratio-open", open ? "0" : "1"); o[1](!open); } },
        e(I, { icon: open ? F.faChevronDown : F.faChevronRight, fixedWidth: true, className: "fa-icon" }), e("span", null, T("Aspect ratio", "Seitenverhältnis")),
        !open && active.list.length > 0 && e("span", { className: "arf-dot" }, (active.how === "none" ? "≠ " : "") + active.list.map(label).join(", ")))),
      e(B.Collapse, { in: open, mountOnEnter: true, unmountOnExit: true }, e("div", null, e(Body, p))));
  }

  /* Stash gives the sections no filter of their own, so it comes from one of Stash's sections. */
  function patch(name, kind) {
    P.patch.before(name, function (props) {
      var kids = R.Children.toArray(props.children), from = kids.find(function (k) { return k.props && k.props.filter && k.props.setFilter; });
      if (!from) return [props];
      var at = kids.findIndex(function (k) { return k.props && k.props.sectionID === "folder"; }), all = kids.slice();
      all.splice(at < 0 ? all.length : at, 0, e(Section, { key: "aspect-ratio", kind: kind, filter: from.props.filter, setFilter: from.props.setFilter }));
      return [Object.assign({}, props, { children: all })];
    });
  }
  patch("FilteredImageList.SidebarSections", IMAGES);
  patch("FilteredSceneList.SidebarSections", SCENES);
  P.patch.before("App", function () { listen(); return Array.prototype.slice.call(arguments); });
})();
