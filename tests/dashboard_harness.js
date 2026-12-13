// Node harness for frontend/app.js (the REAL file) with a richer fake DOM.
// No network, no browser. Reads one JSON object from stdin, prints one JSON
// object to stdout. Modes (field "mode"):
//
//   "exports"            -> {exports: {name: typeof}}
//   "ids"                -> {ids: [every id found in frontend/index.html]}
//   "call"               -> {fn, args}                 -> {result} | {error}
//   "pure"               -> {calls: [{fn, args}, ...]} -> {results: [{result}|{error}]}
//   "app" (default)      -> scenario below              -> snapshot
//
// JSON cannot carry every JS value, so args and results use tagged objects:
//   {"$num": "NaN" | "Infinity" | "-Infinity" | "-0"}, {"$undefined": true},
//   {"$date": "<iso string or ms>"}  (a string without zone is local time),
//   {"$fetch": <fetch script>}       (an injectable fake fetch, real timers),
//   {"$never": true}                 (a fetch that never settles; honours abort).
//
// Fetch script: {responses: [entry, ...]} or a single entry. Entry fields:
//   status, body, rawText (invalid JSON text -> json() rejects), throws (true,
//   fetch rejects), message, delayMs (settle later), manual (wait for a
//   resolve/reject step; also the default once the script runs out).
//
// App scenario:
//   base            API_BASE_URL global (default "")
//   responses       fetch script entries, consumed one per fetch call
//   geolocation     {mode, latitude, longitude, code}; mode is one of
//                   "manual" (default; wait for geo-success / geo-error steps),
//                   "success", "denied", "unavailable", "timeout", "throws",
//                   "absent" (navigator without geolocation),
//                   "no-navigator" (navigator option is null)
//   now             ISO string for the injected clock (default 2026-12-13T14:05:00,
//                   local time). The clock is fixed unless nowFollowsClock is true.
//   timeoutMs, coldStartMs   passed to initApp as options
//   noOptions       call initApp(doc) with no second argument
//   noNS            document without createElementNS (old-harness behaviour)
//   inputs          {latitude, longitude} initial values
//   dumpIds         extra element ids to include in the snapshot
//   steps           ordered list, each {op, ...}:
//     click {target}                 skipped (dispatched:false) if the target is
//                                    hidden or a disabled button; add force:true
//                                    to dispatch anyway. A click on a submit
//                                    button then dispatches submit on the form.
//     type {target, value}           sets value, dispatches "input"
//     set {target, value}            sets value without an event
//     submit                         dispatches "submit" on #report-form
//     focus / hover / blur {target}  focus, mouseover, blur
//     keydown {target, key}
//     dispatch {target, type, init}  any event
//     advance {ms}                   advance the manual clock, firing due timers
//     fire-timers                    fire every pending timer, in time order
//     resolve {call, ...entry}       settle a manual fetch (default: oldest pending)
//     reject {call, message}
//     geo-success {latitude, longitude} / geo-error {code}
//     set-now {iso}, wait, snapshot {name}
//   target: "id" | {id} | {preset: "Delhi"} | {selector, within, index, text}
//
// Snapshot: results, status, selectedLocation, lastUpdated (serialised trees),
// retryButton/submitButton/locateButton state, inputs, presets, fetchCalls,
// geoCalls, timers, clock, now, activeElement, listeners errors, stepLog,
// snapshots, plus any dumpIds. The fake DOM does not bubble events.
"use strict";
const fs = require("fs");
const path = require("path");

const FRONTEND = path.resolve(__dirname, "..", "frontend");
const SVG_NS = "http:" + "//www.w3.org/2000/svg";
const realSetImmediate = setImmediate;
const realSetTimeout = setTimeout;
const realClearTimeout = clearTimeout;

// ---------------------------------------------------------------- fake DOM

function parseSelector(selector) {
  return String(selector).trim().split(/\s+/).map(function (part) {
    const compound = { tag: null, id: null, classes: [], attrs: [] };
    const re = /([#.]?)([\w-]+)|\[([\w:-]+)(?:=["']?([^\]"']*)["']?)?\]/g;
    let m;
    let first = true;
    while ((m = re.exec(part)) !== null) {
      if (m[3] !== undefined) {
        compound.attrs.push({ name: m[3], value: m[4] === undefined ? null : m[4] });
      } else if (m[1] === "#") { compound.id = m[2]; }
      else if (m[1] === ".") { compound.classes.push(m[2]); }
      else if (first) { compound.tag = m[2].toLowerCase(); }
      first = false;
    }
    return compound;
  });
}

function matchesCompound(el, c) {
  if (c.tag && el.localName.toLowerCase() !== c.tag) { return false; }
  if (c.id && el.getAttribute("id") !== c.id) { return false; }
  const classes = el.classList.tokens();
  for (const name of c.classes) { if (classes.indexOf(name) === -1) { return false; } }
  for (const a of c.attrs) {
    if (!el.hasAttribute(a.name)) { return false; }
    if (a.value !== null && el.getAttribute(a.name) !== a.value) { return false; }
  }
  return true;
}

function matchesChain(el, chain) {
  if (!matchesCompound(el, chain[chain.length - 1])) { return false; }
  let idx = chain.length - 2;
  let node = el.parentNode;
  while (idx >= 0 && node) {
    if (matchesCompound(node, chain[idx])) { idx -= 1; }
    node = node.parentNode;
  }
  return idx < 0;
}

function walk(el, out) {
  out.push(el);
  el.children.forEach(function (child) { walk(child, out); });
  return out;
}

function makeDocument(ctx) {
  const registry = {};   // id -> element (every id of index.html)
  const order = [];

  function makeEl(tag, ns) {
    const attrs = {};
    const listeners = {};
    const el = {
      localName: tag,
      tagName: ns ? tag : tag.toUpperCase(),
      namespaceURI: ns || null,
      children: [],
      parentNode: null,
      attrs: attrs,
      listeners: listeners,
      _text: "",
      _hidden: false,
      _disabled: false,
      value: "",
      get childNodes() { return this.children; },
      get firstChild() { return this.children[0] || null; },
      get lastChild() { return this.children[this.children.length - 1] || null; },
      get id() { return attrs.id === undefined ? "" : attrs.id; },
      set id(v) { attrs.id = String(v); },
      get className() { return attrs["class"] === undefined ? "" : attrs["class"]; },
      set className(v) { attrs["class"] = String(v); },
      get hidden() { return this._hidden; },
      set hidden(v) { this._hidden = !!v; },
      get disabled() { return this._disabled; },
      set disabled(v) { this._disabled = !!v; },
      get textContent() {
        return this._text + this.children.map(function (c) { return c.textContent; }).join("");
      },
      set textContent(v) {
        this.children.forEach(function (c) { c.parentNode = null; });
        this.children = [];
        this._text = v === null || v === undefined ? "" : String(v);
      },
      setAttribute(name, value) {
        name = String(name);
        if (name === "hidden") { this._hidden = true; return; }
        if (name === "disabled") { this._disabled = true; return; }
        attrs[name] = String(value);
      },
      getAttribute(name) {
        if (name === "hidden") { return this._hidden ? "" : null; }
        if (name === "disabled") { return this._disabled ? "" : null; }
        return Object.prototype.hasOwnProperty.call(attrs, name) ? attrs[name] : null;
      },
      hasAttribute(name) {
        if (name === "hidden") { return this._hidden; }
        if (name === "disabled") { return this._disabled; }
        return Object.prototype.hasOwnProperty.call(attrs, name);
      },
      removeAttribute(name) {
        if (name === "hidden") { this._hidden = false; return; }
        if (name === "disabled") { this._disabled = false; return; }
        delete attrs[name];
      },
      appendChild(child) {
        if (child.parentNode) { child.parentNode.removeChild(child); }
        child.parentNode = this;
        this.children.push(child);
        return child;
      },
      removeChild(child) {
        const i = this.children.indexOf(child);
        if (i === -1) { throw new Error("removeChild: not a child"); }
        this.children.splice(i, 1);
        child.parentNode = null;
        return child;
      },
      insertBefore(child, ref) {
        if (!ref) { return this.appendChild(child); }
        if (child.parentNode) { child.parentNode.removeChild(child); }
        const i = this.children.indexOf(ref);
        if (i === -1) { throw new Error("insertBefore: reference is not a child"); }
        child.parentNode = this;
        this.children.splice(i, 0, child);
        return child;
      },
      replaceChildren() {
        const self = this;
        this.children.forEach(function (c) { c.parentNode = null; });
        this.children = [];
        this._text = "";
        Array.prototype.forEach.call(arguments, function (c) { self.appendChild(c); });
      },
      remove() { if (this.parentNode) { this.parentNode.removeChild(this); } },
      addEventListener(type, fn) {
        if (typeof fn !== "function") { return; }
        (listeners[type] = listeners[type] || []).push(fn);
      },
      removeEventListener(type, fn) {
        listeners[type] = (listeners[type] || []).filter(function (f) { return f !== fn; });
      },
      dispatch(type, init) {
        const event = Object.assign({
          type: type,
          target: el,
          currentTarget: el,
          defaultPrevented: false,
          preventDefault() { this.defaultPrevented = true; },
          stopPropagation() {}
        }, init || {});
        (listeners[type] || []).slice().forEach(function (fn) {
          try { fn.call(el, event); }
          catch (err) { ctx.errors.push({ element: el.id || el.localName, type: type, message: String(err && err.message) }); }
        });
        return event;
      },
      dispatchEvent(event) { return this.dispatch(event.type, event); },
      focus() { ctx.doc.activeElement = el; el.dispatch("focus"); },
      blur() { if (ctx.doc.activeElement === el) { ctx.doc.activeElement = null; } el.dispatch("blur"); },
      click() {
        if (el.disabled && (el.localName === "button" || el.localName === "input")) { return; }
        const ev = el.dispatch("click");
        const type = el.getAttribute("type");
        if (el.localName === "button" && type === "submit" && !ev.defaultPrevented) {
          const form = registry["report-form"];
          if (form) { form.dispatch("submit"); }
        }
      },
      querySelectorAll(selector) {
        const chain = parseSelector(selector);
        return walk(el, []).filter(function (n) { return n !== el && matchesChain(n, chain); });
      },
      querySelector(selector) { return el.querySelectorAll(selector)[0] || null; }
    };
    el.classList = {
      tokens() { return el.className.split(/\s+/).filter(Boolean); },
      add() {
        const t = el.classList.tokens();
        Array.prototype.forEach.call(arguments, function (n) { if (t.indexOf(n) === -1) { t.push(n); } });
        el.className = t.join(" ");
      },
      remove() {
        const drop = Array.prototype.slice.call(arguments);
        el.className = el.classList.tokens().filter(function (n) { return drop.indexOf(n) === -1; }).join(" ");
      },
      contains(n) { return el.classList.tokens().indexOf(n) !== -1; },
      toggle(n) {
        if (el.classList.contains(n)) { el.classList.remove(n); return false; }
        el.classList.add(n); return true;
      }
    };
    return el;
  }

  const doc = {
    activeElement: null,
    createElement(tag) { return makeEl(String(tag), null); },
    getElementById(id) { return Object.prototype.hasOwnProperty.call(registry, id) ? registry[id] : null; },
    querySelectorAll(selector) {
      const chain = parseSelector(selector);
      const out = [];
      order.forEach(function (root) {
        walk(root, []).forEach(function (n) { if (matchesChain(n, chain)) { out.push(n); } });
      });
      return out;
    },
    querySelector(selector) { return doc.querySelectorAll(selector)[0] || null; }
  };
  if (!ctx.noNS) {
    doc.createElementNS = function (ns, tag) { return makeEl(String(tag), String(ns)); };
  }
  ctx.doc = doc;

  // Register every id found in index.html with its tag, attributes and any
  // text-only content.
  const html = fs.readFileSync(path.join(FRONTEND, "index.html"), "utf8");
  const tagRe = /<([a-zA-Z][\w-]*)((?:\s+[\w:-]+(?:="[^"]*")?)*)\s*>/g;
  let m;
  while ((m = tagRe.exec(html)) !== null) {
    const attrText = m[2] || "";
    const idMatch = /\sid="([^"]+)"/.exec(attrText);
    if (!idMatch) { continue; }
    const el = makeEl(m[1].toLowerCase(), null);
    const attrRe = /\s([\w:-]+)(?:="([^"]*)")?/g;
    let a;
    while ((a = attrRe.exec(attrText)) !== null) {
      if (a[1] === "hidden") { el._hidden = true; }
      else if (a[1] === "disabled") { el._disabled = true; }
      else { el.setAttribute(a[1], a[2] === undefined ? "" : a[2]); }
    }
    const rest = html.slice(tagRe.lastIndex);
    const close = new RegExp("^([^<]*)</" + m[1] + ">").exec(rest);
    if (close) {
      el._text = close[1].replace(/\s+/g, " ").trim();
    } else if (idMatch[1] === "results") {
      const inner = /^\s*<p class="([^"]*)">([^<]*)<\/p>/.exec(rest);
      if (inner) {
        const p = makeEl("p", null);
        p.className = inner[1];
        p._text = inner[2];
        el.appendChild(p);
      }
    }
    registry[idMatch[1]] = el;
    order.push(el);
  }
  ctx.registry = registry;
  ctx.order = order;
  return doc;
}

function dumpEl(el) {
  const out = {
    tag: el.localName,
    ns: el.namespaceURI,
    className: el.className,
    attrs: Object.assign({}, el.attrs),
    text: el._text,
    textContent: el.textContent,
    hidden: el._hidden,
    disabled: el._disabled
  };
  if (el.localName === "input") { out.value = el.value; }
  const names = Object.keys(el.listeners).filter(function (k) { return el.listeners[k].length > 0; });
  if (names.length > 0) {
    out.listeners = {};
    names.forEach(function (k) { out.listeners[k] = el.listeners[k].length; });
  }
  out.children = el.children.map(dumpEl);
  return out;
}

// -------------------------------------------------------- scheduler, fetch

function makeScheduler() {
  let clock = 0;
  let nextId = 1;
  let timers = [];
  const sched = {
    get clock() { return clock; },
    setTimeout(fn, ms) {
      const id = nextId++;
      const delay = Number(ms) > 0 ? Number(ms) : 0;
      timers.push({ id: id, at: clock + delay, delay: delay, fn: fn });
      return id;
    },
    clearTimeout(id) { timers = timers.filter(function (t) { return t.id !== id; }); },
    pending() {
      return timers.slice().sort(function (a, b) { return a.at - b.at || a.id - b.id; })
        .map(function (t) { return { id: t.id, at: t.at, delay: t.delay }; });
    },
    nextDue(limit, onlyIds) {
      let best = null;
      timers.forEach(function (t) {
        if (t.at > limit) { return; }
        if (onlyIds && onlyIds.indexOf(t.id) === -1) { return; }
        if (best === null || t.at < best.at || (t.at === best.at && t.id < best.id)) { best = t; }
      });
      return best;
    },
    take(t) {
      timers = timers.filter(function (x) { return x !== t; });
      if (t.at > clock) { clock = t.at; }
      return t;
    },
    setClock(v) { if (v > clock) { clock = v; } }
  };
  return sched;
}

function settleMicrotasks() {
  let p = Promise.resolve();
  for (let i = 0; i < 8; i += 1) {
    p = p.then(function () { return new Promise(function (r) { realSetImmediate(r); }); });
  }
  return p;
}

function makeResponse(entry) {
  return {
    status: entry.status,
    ok: entry.status >= 200 && entry.status < 300,
    json() {
      if (entry.rawText !== undefined) {
        try { return Promise.resolve(JSON.parse(entry.rawText)); }
        catch (err) { return Promise.reject(err); }
      }
      return Promise.resolve(entry.body);
    }
  };
}

function makeFetch(script, later, calls) {
  const entries = Array.isArray(script) ? script : [];
  const controls = [];
  function fetchImpl(url, init) {
    const index = calls.length;
    const call = {
      index: index, url: String(url),
      hasSignal: !!(init && init.signal), state: "pending", aborted: false
    };
    calls.push(call);
    return new Promise(function (resolve, reject) {
      function finish(state, fn) {
        if (call.state !== "pending") { return false; }
        call.state = state;
        fn();
        return true;
      }
      const control = {
        resolve(entry) { return finish("resolved", function () { resolve(makeResponse(entry)); }); },
        reject(message) { return finish("rejected", function () { reject(new TypeError(message || "network down")); }); }
      };
      controls[index] = control;
      if (init && init.signal) {
        init.signal.addEventListener("abort", function () {
          if (call.state !== "pending") { return; }
          call.aborted = true;
          finish("aborted", function () {
            const err = new Error("The operation was aborted");
            err.name = "AbortError";
            reject(err);
          });
        });
      }
      const entry = entries[index];
      if (!entry || entry.manual) { return; }
      const run = function () {
        if (entry.throws) { control.reject(entry.message); }
        else { control.resolve(entry); }
      };
      if (entry.delayMs > 0) { later(run, entry.delayMs); } else { run(); }
    });
  }
  fetchImpl.controls = controls;
  return fetchImpl;
}

function neverFetch() {
  return function (url, init) {
    return new Promise(function (resolve, reject) {
      if (init && init.signal) {
        init.signal.addEventListener("abort", function () {
          const err = new Error("The operation was aborted");
          err.name = "AbortError";
          reject(err);
        });
      }
    });
  };
}

// ---------------------------------------------------------- JSON encoding

function decode(value) {
  if (Array.isArray(value)) { return value.map(decode); }
  if (value && typeof value === "object") {
    if (Object.prototype.hasOwnProperty.call(value, "$num")) {
      const t = value.$num;
      if (t === "NaN") { return NaN; }
      if (t === "Infinity") { return Infinity; }
      if (t === "-Infinity") { return -Infinity; }
      if (t === "-0") { return -0; }
      return Number(t);
    }
    if (value.$undefined) { return undefined; }
    if (Object.prototype.hasOwnProperty.call(value, "$date")) { return new Date(value.$date); }
    if (value.$never) { return neverFetch(); }
    if (Object.prototype.hasOwnProperty.call(value, "$fetch")) {
      const spec = value.$fetch;
      const script = spec && Array.isArray(spec.responses) ? spec.responses : [spec];
      return makeFetch(script, function (fn, ms) { realSetTimeout(fn, ms); }, []);
    }
    const out = {};
    Object.keys(value).forEach(function (k) { out[k] = decode(value[k]); });
    return out;
  }
  return value;
}

function encoder(key, value) {
  const raw = this[key];
  if (raw instanceof Date) { return { $date: isFinite(raw.getTime()) ? raw.toISOString() : "Invalid Date" }; }
  if (typeof raw === "number") {
    if (Number.isNaN(raw)) { return { $num: "NaN" }; }
    if (raw === Infinity) { return { $num: "Infinity" }; }
    if (raw === -Infinity) { return { $num: "-Infinity" }; }
    if (Object.is(raw, -0)) { return { $num: "-0" }; }
  }
  if (raw === undefined) { return { $undefined: true }; }
  return value;
}

function emit(object, code) {
  process.stdout.write(JSON.stringify(object, encoder), function () { process.exit(code || 0); });
}

// -------------------------------------------------------------- pure mode

async function callOne(app, spec) {
  try {
    if (typeof app[spec.fn] !== "function") { return { error: "not an exported function: " + spec.fn }; }
    const args = (spec.args || []).map(decode);
    const result = await app[spec.fn].apply(null, args);
    return { result: result };
  } catch (err) {
    return { error: String(err && err.message ? err.message : err) };
  }
}

function loadApp() {
  if (globalThis.API_BASE_URL === undefined) { globalThis.API_BASE_URL = ""; }
  return require(path.join(FRONTEND, "app.js"));
}

// --------------------------------------------------------------- app mode

function findTarget(ctx, target) {
  if (typeof target === "string") { target = { id: target }; }
  if (!target || typeof target !== "object") { throw new Error("step needs a target"); }
  if (target.id) {
    const el = ctx.doc.getElementById(target.id);
    if (!el) { throw new Error("no element with id " + target.id); }
    return el;
  }
  let pool;
  if (target.preset) {
    pool = walk(ctx.registry["city-presets"], []).filter(function (n) { return n.localName === "button" && n.textContent === target.preset; });
  } else if (target.selector) {
    const roots = target.within ? [ctx.doc.getElementById(target.within)] : ctx.order;
    pool = [];
    const chain = parseSelector(target.selector);
    roots.forEach(function (root) {
      if (!root) { throw new Error("no element with id " + target.within); }
      walk(root, []).forEach(function (n) { if (matchesChain(n, chain)) { pool.push(n); } });
    });
  } else {
    throw new Error("target needs id, preset or selector");
  }
  if (target.text !== undefined) { pool = pool.filter(function (n) { return n.textContent === target.text; }); }
  const el = pool[target.index || 0];
  if (!el) { throw new Error("no element matches " + JSON.stringify(target)); }
  return el;
}

async function runApp(sc) {
  const ctx = { errors: [], noNS: !!sc.noNS };
  const doc = makeDocument(ctx);
  const sched = makeScheduler();
  globalThis.setTimeout = sched.setTimeout;
  globalThis.clearTimeout = sched.clearTimeout;
  globalThis.API_BASE_URL = sc.base === undefined ? "" : sc.base;

  const fetchCalls = [];
  const fetchImpl = makeFetch(sc.responses || [], sched.setTimeout, fetchCalls);
  globalThis.fetch = fetchImpl;

  // Injectable clock.
  let nowDate = new Date(sc.now || "2026-12-13T14:05:00");
  const nowFn = function () {
    return sc.nowFollowsClock ? new Date(nowDate.getTime() + sched.clock) : new Date(nowDate.getTime());
  };

  // Injectable geolocation.
  const geoCalls = [];
  const geoPending = [];
  const geoCfg = sc.geolocation || {};
  const geoMode = geoCfg.mode || "manual";
  let nav;
  if (geoMode === "no-navigator") { nav = null; }
  else if (geoMode === "absent") { nav = {}; }
  else {
    nav = {
      geolocation: {
        getCurrentPosition(success, failure, options) {
          geoCalls.push({ options: options === undefined ? null : options, state: "pending" });
          const call = geoCalls[geoCalls.length - 1];
          if (geoMode === "throws") { call.state = "threw"; throw new Error("geolocation blocked"); }
          const pos = function () {
            return { coords: {
              latitude: geoCfg.latitude === undefined ? 48.8566 : geoCfg.latitude,
              longitude: geoCfg.longitude === undefined ? 2.3522 : geoCfg.longitude,
              accuracy: 25
            } };
          };
          const err = function (code) { return { code: code, message: "geolocation error " + code }; };
          const codes = { denied: 1, unavailable: 2, timeout: 3 };
          if (geoMode === "success") {
            Promise.resolve().then(function () { call.state = "success"; success(pos()); });
          } else if (codes[geoMode]) {
            Promise.resolve().then(function () { call.state = "error " + codes[geoMode]; failure(err(codes[geoMode])); });
          } else {
            geoPending.push({ call: call, success: success, failure: failure, pos: pos, err: err });
          }
        }
      }
    };
  }

  const app = loadApp();
  if (sc.noOptions) {
    app.initApp(doc);
  } else {
    const options = { navigator: nav, fetchImpl: fetchImpl, now: nowFn,
      setTimeout: sched.setTimeout, clearTimeout: sched.clearTimeout };
    if (sc.timeoutMs !== undefined) { options.timeoutMs = sc.timeoutMs; }
    if (sc.coldStartMs !== undefined) { options.coldStartMs = sc.coldStartMs; }
    app.initApp(doc, options);
  }

  if (sc.inputs) {
    if (sc.inputs.latitude !== undefined) { ctx.registry.latitude.value = sc.inputs.latitude; }
    if (sc.inputs.longitude !== undefined) { ctx.registry.longitude.value = sc.inputs.longitude; }
  }

  const stepLog = [];
  const snapshots = [];

  function snapshot(name) {
    const reg = ctx.registry;
    const state = function (id) {
      const el = reg[id];
      return el ? { hidden: el.hidden, disabled: el.disabled, attrs: Object.assign({}, el.attrs), text: el.textContent } : null;
    };
    const out = {
      name: name || "final",
      results: dumpEl(reg.results),
      status: dumpEl(reg.status),
      selectedLocation: dumpEl(reg["selected-location"]),
      lastUpdated: dumpEl(reg["last-updated"]),
      retryButton: state("retry-button"),
      submitButton: state("submit-button"),
      locateButton: state("locate-button"),
      sampleButton: state("sample-button"),
      inputs: { latitude: reg.latitude.value, longitude: reg.longitude.value },
      presets: dumpEl(reg["city-presets"]).children.map(function (b) {
        return { text: b.textContent, pressed: b.attrs["aria-pressed"], attrs: b.attrs };
      }),
      fetchCalls: fetchCalls.map(function (c) { return Object.assign({}, c); }),
      fetchUrls: fetchCalls.map(function (c) { return c.url; }),
      geoCalls: geoCalls.map(function (c) { return Object.assign({}, c); }),
      timers: sched.pending(),
      clock: sched.clock,
      now: nowFn().toISOString(),
      activeElement: doc.activeElement ? (doc.activeElement.id || doc.activeElement.localName) : null,
      listenerErrors: ctx.errors.slice(),
      stepLog: stepLog.slice(),
      dumps: {}
    };
    (sc.dumpIds || []).forEach(function (id) { if (reg[id]) { out.dumps[id] = dumpEl(reg[id]); } });
    return out;
  }

  async function advance(ms) {
    const target = sched.clock + ms;
    for (let n = 0; n < 10000; n += 1) {
      const next = sched.nextDue(target);
      if (!next) { break; }
      sched.take(next).fn();
      await settleMicrotasks();
    }
    sched.setClock(target);
  }

  async function fireAll() {
    const ids = sched.pending().map(function (t) { return t.id; });
    for (let n = 0; n < 10000; n += 1) {
      const next = sched.nextDue(Infinity, ids);
      if (!next) { break; }
      sched.take(next).fn();
      await settleMicrotasks();
    }
  }

  let failure = null;
  const steps = sc.steps || [];
  for (let i = 0; i < steps.length && failure === null; i += 1) {
    const step = steps[i];
    const log = { index: i, op: step.op, ok: true };
    stepLog.push(log);
    try {
      switch (step.op) {
        case "click": {
          const el = findTarget(ctx, step.target);
          const blocked = el.hidden || (el.disabled && (el.localName === "button" || el.localName === "input"));
          if (blocked && !step.force) { log.dispatched = false; log.reason = el.hidden ? "hidden" : "disabled"; break; }
          log.dispatched = true;
          if (step.force && el.disabled) { el.dispatch("click"); } else { el.click(); }
          break;
        }
        case "type": {
          const el = findTarget(ctx, step.target);
          el.value = String(step.value);
          el.dispatch("input");
          break;
        }
        case "set": findTarget(ctx, step.target).value = String(step.value); break;
        case "submit": ctx.registry["report-form"].dispatch("submit"); break;
        case "focus": findTarget(ctx, step.target).focus(); break;
        case "blur": findTarget(ctx, step.target).blur(); break;
        case "hover": findTarget(ctx, step.target).dispatch("mouseover"); break;
        case "keydown": findTarget(ctx, step.target).dispatch("keydown", { key: step.key }); break;
        case "dispatch": findTarget(ctx, step.target).dispatch(step.type, step.init); break;
        case "advance": await advance(Number(step.ms) || 0); break;
        case "fire-timers": await fireAll(); break;
        case "resolve":
        case "reject": {
          let index = step.call;
          if (index === undefined) {
            index = fetchCalls.findIndex(function (c) { return c.state === "pending"; });
          }
          const control = fetchImpl.controls[index];
          if (index === -1 || !control) { throw new Error("no pending fetch to " + step.op); }
          const done = step.op === "resolve" ? control.resolve(step) : control.reject(step.message);
          if (!done) { throw new Error("fetch call " + index + " is not pending"); }
          break;
        }
        case "geo-success":
        case "geo-error": {
          const pending = geoPending.shift();
          if (!pending) { throw new Error("no pending geolocation request"); }
          if (step.op === "geo-success") {
            pending.call.state = "success";
            const p = pending.pos();
            if (step.latitude !== undefined) { p.coords.latitude = step.latitude; }
            if (step.longitude !== undefined) { p.coords.longitude = step.longitude; }
            pending.success(p);
          } else {
            pending.call.state = "error " + step.code;
            pending.failure(pending.err(step.code));
          }
          break;
        }
        case "set-now": nowDate = new Date(step.iso); break;
        case "wait": break;
        case "snapshot": snapshots.push(snapshot(step.name)); break;
        default: throw new Error("unknown step op: " + step.op);
      }
      await settleMicrotasks();
    } catch (err) {
      log.ok = false;
      log.error = String(err && err.message ? err.message : err);
      failure = log.error;
    }
  }
  await settleMicrotasks();
  const final = snapshot("final");
  final.snapshots = snapshots;
  if (failure !== null) { final.error = failure; }
  return final;
}

// ------------------------------------------------------------------- main

async function main() {
  let input = "";
  for await (const chunk of process.stdin) { input += chunk; }
  input = input.replace(/^\uFEFF/, "");
  const sc = input.trim() === "" ? {} : JSON.parse(input);
  const mode = sc.mode || "app";

  if (mode === "ids") {
    const ctx = { errors: [] };
    makeDocument(ctx);
    emit({ ids: Object.keys(ctx.registry) });
    return;
  }
  if (mode === "exports") {
    const app = loadApp();
    const out = {};
    Object.keys(app).sort().forEach(function (k) { out[k] = typeof app[k]; });
    emit({ exports: out });
    return;
  }
  if (mode === "call") {
    emit(await callOne(loadApp(), sc));
    return;
  }
  if (mode === "pure") {
    const app = loadApp();
    const results = [];
    for (const spec of sc.calls || []) { results.push(await callOne(app, spec)); }
    emit({ results: results });
    return;
  }
  if (mode === "app") {
    const snap = await runApp(sc);
    emit(snap, snap.error ? 2 : 0);
    return;
  }
  emit({ error: "unknown mode: " + mode }, 2);
}

main().catch(function (err) {
  process.stderr.write(String(err && err.stack ? err.stack : err) + "\n");
  process.exit(1);
});
