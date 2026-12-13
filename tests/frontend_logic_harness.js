// Test harness for frontend/app.js. Reads one JSON scenario from stdin, drives
// initApp() with a tiny fake DOM and an injected global fetch, prints JSON.
// Scenario: {base, lat, lon, response: {status, body, rawText, throws}}
"use strict";
const path = require("path");

function makeEl(tag) {
  const el = {
    tag, children: [], parent: null, _text: "", className: "", attrs: {},
    value: "", disabled: false, listeners: {},
    get firstChild() { return this.children[0] || null; },
    get textContent() { return this._text; },
    set textContent(v) { this._text = String(v); },
    appendChild(c) { c.parent = this; this.children.push(c); return c; },
    removeChild(c) { this.children = this.children.filter((x) => x !== c); return c; },
    setAttribute(k, v) { this.attrs[k] = v; },
    addEventListener(name, fn) { this.listeners[name] = fn; },
  };
  return el;
}

function dump(el) {
  return { tag: el.tag, className: el.className, attrs: el.attrs, text: el._text,
           children: el.children.map(dump) };
}

async function main() {
  let input = "";
  for await (const chunk of process.stdin) input += chunk;
  const sc = JSON.parse(input);

  globalThis.API_BASE_URL = sc.base === undefined ? "" : sc.base;
  const fetchCalls = [];
  globalThis.fetch = function (url) {
    fetchCalls.push(url);
    const r = sc.response || {};
    if (r.throws) return Promise.reject(new TypeError("network down"));
    return Promise.resolve({
      status: r.status,
      json() {
        if (r.rawText !== undefined) {
          try { return Promise.resolve(JSON.parse(r.rawText)); }
          catch (e) { return Promise.reject(e); }
        }
        return Promise.resolve(r.body);
      },
    });
  };

  const ids = ["report-form", "latitude", "longitude", "sample-button", "submit-button", "results"];
  const els = {};
  ids.forEach((id) => { els[id] = makeEl(id); });
  const doc = {
    getElementById: (id) => els[id] || null,
    createElement: (t) => makeEl(t),
  };

  const app = require(path.resolve(__dirname, "..", "frontend", "app.js"));
  app.initApp(doc);

  els.latitude.value = sc.lat;
  els.longitude.value = sc.lon;
  let prevented = false;
  const p = els["report-form"].listeners.submit({ preventDefault() { prevented = true; } });
  // Submit handler is promise-chained internally; wait for timers/microtasks.
  await new Promise((resolve) => setTimeout(resolve, 50));
  void p;

  // Disable the fetchReport timeout timers so node can exit.
  process.stdout.write(JSON.stringify({
    fetchCalls, prevented,
    submitDisabled: els["submit-button"].disabled,
    results: dump(els.results),
  }), () => process.exit(0));
}

main().catch((e) => { console.error(e); process.exit(1); });
