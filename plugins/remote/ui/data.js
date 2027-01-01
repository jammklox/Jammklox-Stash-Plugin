/* Remote Control - what the phone gets from Stash itself: search, saved filters, suggestions, the preview pictures for the time bar, and what
 * it changes there. The TV has no part in this, so a video keeps playing meanwhile. */
(function () {
  "use strict";
  var R = window.StashRemote, T = R.T, gql = R.gql;
  var SLIM = "id title date rating100 play_count resume_time files { basename duration height } paths { screenshot } studio { id name } performers { id name }";
  var D = R.data = { scenes: {}, slim: {}, change: function () { } };

  D.title = function (x) { return x ? x.title || x.name || (x.files && x.files[0] && x.files[0].basename) || (x.folder && x.folder.basename) || (x.primary_tag && x.primary_tag.name) || "#" + x.id : ""; };
  D.length = function (s) { return (s && s.files && s.files[0] && s.files[0].duration) || 0; };

  /* The kinds of things one can look for. */
  var K = D.kinds = {
    scenes: { q: "findScenes", list: "scenes", arg: "scene_filter", type: "SceneFilterType", mode: "SCENES", f: SLIM, name: function () { return T("Scenes", "Szenen"); } },
    performers: { q: "findPerformers", list: "performers", arg: "performer_filter", type: "PerformerFilterType", key: "performers", f: "id name disambiguation image_path scene_count image_count", name: function () { return T("Performers", "Darsteller"); } },
    tags: { q: "findTags", list: "tags", arg: "tag_filter", type: "TagFilterType", key: "tags", f: "id name image_path scene_count image_count scene_marker_count", name: function () { return "Tags"; } },
    markers: { q: "findSceneMarkers", list: "scene_markers", arg: "scene_marker_filter", type: "SceneMarkerFilterType", mode: "SCENE_MARKERS", f: "id title seconds end_seconds screenshot primary_tag { id name } scene { " + SLIM + " }", name: function () { return T("Markers", "Marker"); } },
    images: { q: "findImages", list: "images", arg: "image_filter", type: "ImageFilterType", mode: "IMAGES", f: "id title rating100 paths { thumbnail }", name: function () { return T("Pictures", "Bilder"); } },
    galleries: { q: "findGalleries", list: "galleries", arg: "gallery_filter", type: "GalleryFilterType", key: "galleries", f: "id title image_count paths { cover } files { basename } folder { basename }", name: function () { return T("Galleries", "Galerien"); } },
    studios: { q: "findStudios", list: "studios", arg: "studio_filter", type: "StudioFilterType", key: "studios", f: "id name image_path scene_count image_count", name: function () { return "Studios"; } },
    groups: { q: "findGroups", list: "groups", arg: "group_filter", type: "GroupFilterType", key: "groups", f: "id name front_image_path scene_count", name: function () { return T("Groups", "Gruppen"); } }
  };
  /* o: {q, sort, dir, filter, page, per, ids: true for the numbers only} */
  D.list = function (kind, o) {
    var k = K[kind];
    return gql("query Remote($f: FindFilterType, $x: " + k.type + ") { r: " + k.q + "(filter: $f, " + k.arg + ": $x) { count l: " + k.list + " { " + (o.ids ? "id" : k.f) + " } } }",
      { f: { q: o.q || "", page: o.page || 1, per_page: o.per || 30, sort: o.sort || "title", direction: o.dir || "ASC" }, x: o.filter || {} }).then(function (d) {
      if (kind === "scenes" && !o.ids) d.r.l.forEach(function (s) { D.slim[s.id] = s; });
      return { n: d.r.count, l: d.r.l };
    });
  };
  /* What belongs to a performer, a tag, a studio, a group or a gallery. */
  D.inside = function (kind, id) {
    var f = {}, k = K[kind].key;
    f[k] = { value: [String(id)], modifier: "INCLUDES" };
    if (/tags|studios|groups/.test(k)) f[k].depth = -1;
    return f;
  };

  // ------------------------------------------------------------ scenes
  /* All about one scene; what is known already comes at once, the rest calls D.change(). */
  D.scene = function (id, again) {
    var s = D.scenes[id];
    if (!id) return null;
    if (!s || again) {
      D.scenes[id] = D.scenes[id] || { id: id, wait: true };
      gql("query Remote($id: ID!) { findScene(id: $id) { " + SLIM + " organized o_counter interactive paths { sprite vtt } tags { id name } scene_markers { id title seconds end_seconds primary_tag { id name } } } }", { id: id }).then(function (d) {
        D.scenes[id] = d.findScene || { id: id, gone: true };
        if (d.findScene) D.slim[id] = d.findScene;
        D.change();
      }).catch(function () { delete D.scenes[id]; });
    }
    return D.scenes[id].wait ? D.slim[id] || D.scenes[id] : D.scenes[id];
  };
  /* Several for a list: returns nothing, but calls D.change() when they are there. */
  D.need = function (ids) {
    var miss = ids.filter(function (x) { return !D.slim[x] && !asked[x] && !/^m/.test(x); }).slice(0, 60), marks = ids.filter(function (x) { return /^m/.test(x) && !D.slim[x] && !asked[x]; }).slice(0, 60);
    miss.concat(marks).forEach(function (x) { asked[x] = 1; });
    if (miss.length) gql("query Remote($i: [ID!]) { findScenes(ids: $i, filter: {per_page: -1}) { scenes { " + SLIM + " } } }", { i: miss }).then(function (d) { d.findScenes.scenes.forEach(function (s) { D.slim[s.id] = s; }); D.change(); }).catch(function () {
      miss.forEach(function (x) { gql("query Remote($id: ID!) { findScene(id: $id) { " + SLIM + " } }", { id: x }).then(function (d) { D.slim[x] = d.findScene || { id: x, title: T("(deleted)", "(gelöscht)") }; D.change(); }, function () { }); });       // one deleted scene spoils the whole question
    });
    if (marks.length) gql("query Remote($i: [ID!]) { findSceneMarkers(ids: $i, filter: {per_page: -1}) { scene_markers { " + K.markers.f + " } } }", { i: marks.map(function (x) { return x.slice(1).split(":")[0]; }) }).then(function (d) {
      d.findSceneMarkers.scene_markers.forEach(function (m) { D.slim["m" + m.id + ":" + m.scene.id] = m; }); D.change();
    }).catch(function () { });
  };
  var asked = {};

  // ------------------------------------------------------------ changes
  D.set = function (id, what) { return gql("mutation Remote($i: SceneUpdateInput!) { sceneUpdate(input: $i) { id } }", { i: Object.assign({ id: id }, what) }); };
  D.oh = function (id, less) { return gql("mutation Remote($id: ID!) { r: " + (less ? "sceneDeleteO" : "sceneAddO") + "(id: $id) { count } }", { id: id }).then(function (d) { return d.r.count; }); };
  D.tag = function (id, tag, on) {                          // asks for the tags first, so nothing that changed meanwhile gets lost
    return gql("query Remote($id: ID!) { findScene(id: $id) { tags { id } } }", { id: id }).then(function (d) {
      var l = d.findScene.tags.map(function (t) { return t.id; }).filter(function (t) { return t !== tag; });
      return D.set(id, { tag_ids: on ? l.concat(tag) : l });
    });
  };
  D.mark = function (id, tag, from, to, title) { return gql("mutation Remote($i: SceneMarkerCreateInput!) { sceneMarkerCreate(input: $i) { id } }", { i: { scene_id: id, primary_tag_id: tag, seconds: from, end_seconds: to || null, title: title || "", tag_ids: [] } }); };
  D.image = function (id) { return gql("query Remote($id: ID!) { findImage(id: $id) { id title rating100 o_counter paths { thumbnail image } visual_files { __typename } } }", { id: id }).then(function (d) { return d.findImage; }); };
  D.setImage = function (id, what) { return gql("mutation Remote($i: ImageUpdateInput!) { imageUpdate(input: $i) { id } }", { i: Object.assign({ id: id }, what) }); };
  D.ohImage = function (id) { return gql("mutation Remote($id: ID!) { r: imageIncrementO(id: $id) }", { id: id }).then(function (d) { return d.r; }); };

  // ------------------------------------------------------------ the preview pictures for the time bar: many small ones in one file
  D.sprite = function (s) {
    if (!s || !s.paths || !s.paths.vtt || !s.paths.sprite) return null;
    if (s.sprite === undefined) {
      s.sprite = null;
      fetch(s.paths.vtt, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.text() : ""; }).then(function (t) {
        var l = [], re = /([\d:.]+) --> ([\d:.]+)[^\n]*\n[^#\n]*#xywh=(\d+),(\d+),(\d+),(\d+)/g, m;
        function sec(x) { return x.split(":").reduce(function (a, b) { return a * 60 + parseFloat(b); }, 0); }
        while ((m = re.exec(t))) l.push({ a: sec(m[1]), z: sec(m[2]), x: +m[3], y: +m[4], w: +m[5], h: +m[6] });
        if (l.length) { s.sprite = l; l.W = Math.max.apply(null, l.map(function (c) { return c.x + c.w; })); l.H = Math.max.apply(null, l.map(function (c) { return c.y + c.h; })); new Image().src = s.paths.sprite; D.change(); }
      }).catch(function () { });
    }
    return s.sprite;
  };
  /* The style of the picture at a time, `wide` pixels wide. */
  D.frame = function (s, t, wide) {
    var l = D.sprite(s), c, k;
    if (!l) return null;
    c = l.filter(function (x) { return t < x.z; })[0] || l[l.length - 1]; k = wide / c.w;
    return { width: wide + "px", height: c.h * k + "px", backgroundImage: "url('" + s.paths.sprite + "')", backgroundSize: l.W * k + "px " + l.H * k + "px", backgroundPosition: -c.x * k + "px " + -c.y * k + "px" };
  };

  // ------------------------------------------------------------ saved filters
  D.saved = function () {
    return D.savedList || (D.savedList = gql("{ findSavedFilters { id name mode find_filter { q sort direction } object_filter } }").then(function (d) {
      return d.findSavedFilters.filter(function (f) { return /^(SCENES|SCENE_MARKERS|IMAGES)$/.test(f.mode) && f.name; }).sort(function (a, b) { return a.name.localeCompare(b.name); });
    }));
  };
  var RES = { "144p": "VERY_LOW", "240p": "LOW", "360p": "R360P", "480p": "STANDARD", "540p": "WEB_HD", "720p": "STANDARD_HD", "1080p": "FULL_HD", "1440p": "QUAD_HD", "4k": "FOUR_K", "5k": "FIVE_K", "6k": "SIX_K", "7k": "SEVEN_K", "8k": "EIGHT_K", Huge: "HUGE" }, types = {};
  /* Stash keeps a filter the way its page shows it. A question needs another form, and which one follows from the type of each field. */
  D.convert = function (kind, saved) {
    var t = K[kind].type;
    types[t] = types[t] || gql("query Remote($n: String!) { __type(name: $n) { inputFields { name type { name kind ofType { name } } } } }", { n: t }).then(function (d) {
      var o = {}; d.__type.inputFields.forEach(function (f) { o[f.name] = f.type.kind === "LIST" ? "list" : f.type.name || f.type.ofType.name; }); return o;
    });
    return types[t].then(function (F) {
      var out = {};
      Object.keys(saved || {}).forEach(function (k) { var x = F[k] ? one(F[k], saved[k]) : undefined; if (x !== undefined) out[k] = x; });
      return out;
    });
  };
  function ids(l) { return (Array.isArray(l) ? l : []).map(function (x) { return String(x && typeof x === "object" ? x.id : x); }); }
  function one(type, c) {
    var v, m, o, none;
    if (!c || typeof c !== "object" || Array.isArray(c)) return type === "Boolean" ? c === true || c === "true" : c;
    v = c.value; m = c.modifier; none = /NULL$/.test(m);
    o = v && typeof v === "object" && !Array.isArray(v) ? v : {};
    if (type === "Boolean") return v === true || v === "true";
    if (type === "String") return String(v);
    if (type === "HierarchicalMultiCriterionInput") return { value: ids(o.items || v), excludes: ids(o.excluded), modifier: m, depth: m === "EQUALS" ? 0 : o.depth || 0 };
    if (type === "MultiCriterionInput") return { value: ids(o.items || v), excludes: ids(o.excluded), modifier: m };
    if (type === "ResolutionCriterionInput") return RES[v] ? { value: RES[v], modifier: m } : undefined;
    if (type === "OrientationCriterionInput") return { value: [].concat(v).map(function (x) { return String(x).toUpperCase(); }) };
    if (/DuplicationCriterionInput/.test(type)) return v && typeof v === "object" ? v : { duplicated: v === true || v === "true" };
    if (type === "PhashDistanceCriterionInput") return { value: String(o.value || ""), distance: o.distance || 0, modifier: m };
    if (/StashIDs?CriterionInput/.test(type)) return Object.assign({ modifier: m }, o.endpoint ? { endpoint: o.endpoint } : {}, o.stashID ? { stash_id: o.stashID } : {}, o.stash_id ? { stash_id: o.stash_id } : {}, o.stash_ids ? { stash_ids: o.stash_ids } : {});
    if (type === "list") return v;
    if (/^(Int|Float)Criterion/.test(type)) { o = { value: none ? 0 : Number(o.value === undefined ? v : o.value), modifier: m, value2: o.value2 === undefined || o.value2 === null || o.value2 === "" ? undefined : Number(o.value2) }; return isNaN(o.value) ? undefined : o; }
    if (/^(Date|Timestamp)Criterion/.test(type)) return { value: none ? "" : String(o.value === undefined ? v : o.value), value2: o.value2 ? String(o.value2) : undefined, modifier: m };
    if (type === "StringCriterionInput") return { value: none ? "" : String(o.value === undefined ? v : o.value), modifier: m };
    return Object.assign({ modifier: m }, Object.keys(o).length ? o : { value: v });
  }

  // ------------------------------------------------------------ suggestions
  function luck() { return "random_" + Math.floor(Math.random() * 1e8); }
  D.shelves = {
    similar: { name: function () { return T("Like this one", "Ähnlich wie dieses"); }, get: function (s) { return similar(s); } },
    resume: { name: function () { return T("Keep watching", "Weiterschauen"); }, o: function () { return { filter: { resume_time: { value: 5, modifier: "GREATER_THAN" } }, sort: "last_played_at", dir: "DESC" }; } },
    unseen: { name: function () { return T("Not seen yet", "Noch nicht gesehen"); }, o: function () { return { filter: { play_count: { value: 0, modifier: "EQUALS" } }, sort: luck() }; } },
    best: { name: function () { return T("Best rated", "Am besten bewertet"); }, o: function () { return { filter: { rating100: { value: 79, modifier: "GREATER_THAN" } }, sort: luck() }; } },
    fresh: { name: function () { return T("New", "Neu"); }, o: function () { return { sort: "created_at", dir: "DESC" }; } },
    old: { name: function () { return T("Not seen for a long time", "Lange nicht gesehen"); }, o: function () { return { filter: { play_count: { value: 0, modifier: "GREATER_THAN" }, last_played_at: { value: new Date(Date.now() - 60 * 864e5).toISOString().slice(0, 10) + " 00:00", modifier: "LESS_THAN" } }, sort: luck() }; } },
    luck: { name: function () { return T("Anything", "Irgendwas"); }, o: function () { return { sort: luck() }; } }
  };
  D.shelf = function (id, s) {
    var x = D.shelves[id];
    return x.get ? x.get(s) : D.list("scenes", Object.assign({ per: 14 }, x.o())).then(function (r) { return r.l; });
  };
  /* A tag that few scenes have says more than one that nearly all have. A shared performer counts like a rare tag. */
  function similar(s) {
    var who = s.performers || [], tags = s.tags || [], bits = [], vars = { r: luck() }, head = ["$r: String"], f = "id title date rating100 play_count resume_time files { basename duration height } paths { screenshot } studio { id name } performers { id name } tags { id }";
    if (!who.length && !tags.length && !s.studio) return Promise.resolve([]);
    if (tags.length) { head.push("$t: [ID!]"); vars.t = tags.map(function (x) { return x.id; }); bits.push("t: findTags(ids: $t) { tags { id scene_count } }", "a: findScenes(scene_filter: {tags: {value: $t, modifier: INCLUDES}}, filter: {per_page: 120, sort: $r}) { scenes { " + f + " } }"); }
    if (who.length) { head.push("$p: [ID!]"); vars.p = who.map(function (x) { return x.id; }); bits.push("b: findScenes(scene_filter: {performers: {value: $p, modifier: INCLUDES}}, filter: {per_page: 40, sort: $r}) { scenes { " + f + " } }"); }
    if (s.studio) { head.push("$s: [ID!]"); vars.s = [s.studio.id]; bits.push("c: findScenes(scene_filter: {studios: {value: $s, modifier: INCLUDES}}, filter: {per_page: 20, sort: $r}) { scenes { " + f + " } }"); }
    bits.push("n: findScenes(filter: {per_page: 0}) { count }");
    return gql("query Remote(" + head.join(", ") + ") { " + bits.join(" ") + " }", vars).then(function (d) {
      var worth = {}, all = {}, n = Math.max(2, d.n.count);
      ((d.t || {}).tags || []).forEach(function (t) { worth[t.id] = Math.log(n / Math.max(1, t.scene_count)) + 0.05; });
      ["a", "b", "c"].forEach(function (k) { ((d[k] || {}).scenes || []).forEach(function (x) { all[x.id] = x; }); });
      delete all[s.id];
      return Object.keys(all).map(function (k) {
        var x = all[k], p = 0;
        x.tags.forEach(function (t) { p += worth[t.id] || 0; });
        x.performers.forEach(function (y) { if (who.some(function (z) { return z.id === y.id; })) p += Math.log(n) * 0.7; });
        if (s.studio && x.studio && x.studio.id === s.studio.id) p += 0.6;
        D.slim[x.id] = x;
        return [p / Math.sqrt(3 + x.tags.length), x];
      }).sort(function (a, b) { return b[0] - a[0]; }).slice(0, 14).map(function (x) { return x[1]; });
    });
  }

  // ------------------------------------------------------------ Beta Safe: its helper censors every picture on the way. Without it, they are blurred here, as Beta Safe does in Stash.
  D.safe = function (tvOn) {
    var m = /(?:^|; )beta_safe=([^;]*)/.exec(document.cookie), mine = m ? m[1] : "", root = document.documentElement;
    if (mine === "1") { if (D.helper === undefined) { D.helper = null; root.classList.add("blur"); fetch("/beta-safe-api/status", { credentials: "same-origin" }).then(function (r) { D.helper = /json/.test(r.headers.get("Content-Type") || ""); root.classList.toggle("blur", !D.helper); }, function () { D.helper = false; }); } }
    else root.classList.toggle("blur", !!tvOn && mine !== "0");
  };
})();
