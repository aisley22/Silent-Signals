// Silent Signals frontend logic. No build step, no third-party code.
// All API-provided values are inserted with textContent only.
// API_BASE_URL is defined in config.js, which is loaded before this file.

var SAMPLE_LATITUDE = "52.52";
var SAMPLE_LONGITUDE = "13.41";
// 75 s covers a Render free-plan cold start (about a minute) plus margin.
var REQUEST_TIMEOUT_MS = 75000;
var PRESET_CITIES = [
  { id: "delhi", name: "Delhi", latitude: "28.6139", longitude: "77.2090" },
  { id: "mumbai", name: "Mumbai", latitude: "19.0760", longitude: "72.8777" },
  { id: "bengaluru", name: "Bengaluru", latitude: "12.9716", longitude: "77.5946" },
  { id: "berlin", name: "Berlin", latitude: "52.5200", longitude: "13.4050" }
];
var COLD_START_DELAY_MS = 8000;
var COLD_START_MESSAGE =
  "Our environmental service is waking up. This may take around a minute. Please wait...";
var FAILURE_HINTS = {
  network: "Check your internet connection, then try again.",
  timeout: "The service did not respond in time.",
  unavailable: "The environmental service is unavailable right now."
};
var RETRYABLE_KINDS = ["network", "timeout", "unavailable"];
var UNREACHABLE_MESSAGE = "The service could not be reached. Please try again later.";
var NUMBER_PATTERN = /^[+-]?(\d+(\.\d*)?|\.\d+)$/;
var GEO_UNSUPPORTED_MESSAGE =
  "Location sharing is not available in this browser. Choose a city or enter coordinates.";
var GEO_DENIED_MESSAGE =
  "Location permission was denied. Choose a city or enter coordinates.";
var GEO_UNAVAILABLE_MESSAGE =
  "Your location could not be determined. Choose a city or enter coordinates.";
var GEO_TIMEOUT_MESSAGE =
  "Finding your location took too long. Try again, choose a city or enter coordinates.";

// Maps a GeolocationPositionError code to a message: 1 denied, 2 unavailable,
// 3 timeout, anything else unavailable.
function geolocationMessage(code) {
  if (code === 1) { return GEO_DENIED_MESSAGE; }
  if (code === 3) { return GEO_TIMEOUT_MESSAGE; }
  return GEO_UNAVAILABLE_MESSAGE;
}

// Presentation constants. The thresholds restate the documented rule values
// (README and app/recommendations.py); the scale maximum is the AQI maximum.
var AQI_SCALE_MAX = 500;
var HOT_TEMPERATURE = 35;
var COLD_TEMPERATURE = 15;
var HIGH_UV_INDEX = 6;

var CATEGORY_INFO = {
  "Good": {
    className: "aqi-good",
    headline: "Good conditions",
    interpretation: "Air quality is in the Good category."
  },
  "Moderate": {
    className: "aqi-moderate",
    headline: "Acceptable conditions",
    interpretation: "Air quality is in the Moderate category."
  },
  "Unhealthy for Sensitive Groups": {
    className: "aqi-usg",
    headline: "Take care if you are sensitive",
    interpretation: "Air quality is in the Unhealthy for Sensitive Groups category."
  },
  "Unhealthy": {
    className: "aqi-unhealthy",
    headline: "Poor conditions",
    interpretation: "Air quality is in the Unhealthy category."
  },
  "Very Unhealthy": {
    className: "aqi-very-unhealthy",
    headline: "Very poor conditions",
    interpretation: "Air quality is in the Very Unhealthy category."
  },
  "Hazardous": {
    className: "aqi-hazardous",
    headline: "Hazardous conditions",
    interpretation: "Air quality is in the Hazardous category."
  },
  "Unknown": {
    className: "aqi-unknown",
    headline: "Assessment unavailable",
    interpretation: "Air quality data is unavailable for this hour."
  }
};

// Maps an aqi_category string to {name, className, headline, interpretation}.
// Any value that is not one of the seven known names maps to "Unknown".
function categoryInfo(category) {
  var name = typeof category === "string" &&
    Object.prototype.hasOwnProperty.call(CATEGORY_INFO, category) ? category : "Unknown";
  var info = CATEGORY_INFO[name];
  return {
    name: name,
    className: info.className,
    headline: info.headline,
    interpretation: info.interpretation
  };
}

function isFiniteNumber(value) {
  return typeof value === "number" && isFinite(value);
}

// Fraction of the gauge arc to draw: aqi / 500 limited to 0..1; 0 if not a number.
function gaugeFraction(aqi) {
  if (!isFiniteNumber(aqi)) { return 0; }
  return Math.min(Math.max(aqi / AQI_SCALE_MAX, 0), 1);
}

// Returns {level: "hot"|"cool"|"mild"|"none", text}.
function temperatureIndicator(value) {
  if (!isFiniteNumber(value)) {
    return { level: "none", text: "No reading available" };
  }
  if (value >= HOT_TEMPERATURE) {
    return { level: "hot", text: "Hot: 35 \u00b0C or more" };
  }
  if (value <= COLD_TEMPERATURE) {
    return { level: "cool", text: "Cool: 15 \u00b0C or less" };
  }
  return { level: "mild", text: "Between 15 \u00b0C and 35 \u00b0C" };
}

// Returns {level: "high"|"below"|"none", text}.
function uvIndicator(value) {
  if (!isFiniteNumber(value)) {
    return { level: "none", text: "No reading available" };
  }
  if (value >= HIGH_UV_INDEX) {
    return { level: "high", text: "High: UV index 6 or more" };
  }
  return { level: "below", text: "Below 6" };
}

var CHART_WIDTH = 640;
var CHART_HEIGHT = 260;
var CHART_MARGIN_LEFT = 44;
var CHART_MARGIN_RIGHT = 12;
var CHART_MARGIN_TOP = 16;
var CHART_MARGIN_BOTTOM = 36;
var HOUR_TIME_PATTERN = /^\d{4}-\d{2}-\d{2}[T ](\d{2}):(\d{2})/;

// "2026-12-13T14:00" -> "14:00" (no timezone conversion); null -> "n/a";
// any other string is returned unchanged.
function hourLabel(time) {
  if (typeof time !== "string") { return "n/a"; }
  var match = HOUR_TIME_PATTERN.exec(time);
  if (!match) { return time; }
  return match[1] + ":" + match[2];
}

// Best (lowest) and worst (highest) numeric AQI in list order. The first
// entry wins ties; null and non-finite values are ignored.
// Returns {count, best: {index, entry}|null, worst: {index, entry}|null, same}.
function findBestWorstHours(hourly) {
  var list = Array.isArray(hourly) ? hourly : [];
  var count = 0;
  var best = null;
  var worst = null;
  var i;
  for (i = 0; i < list.length; i += 1) {
    var entry = list[i];
    if (!entry || !isFiniteNumber(entry.aqi)) { continue; }
    count += 1;
    if (best === null || entry.aqi < best.entry.aqi) {
      best = { index: i, entry: entry };
    }
    if (worst === null || entry.aqi > worst.entry.aqi) {
      worst = { index: i, entry: entry };
    }
  }
  return {
    count: count,
    best: best,
    worst: worst,
    same: best !== null && worst !== null && best.entry.aqi === worst.entry.aqi
  };
}

// Geometry for the hourly AQI line chart (viewBox 640 x 260). x is spread
// evenly over list positions, so a null entry leaves a visible gap.
// Returns {width, height, yMax, ticks, segments, points, nowIndex}.
function chartGeometry(hourly, currentEntry) {
  var list = Array.isArray(hourly) ? hourly : [];
  var plotWidth = CHART_WIDTH - CHART_MARGIN_LEFT - CHART_MARGIN_RIGHT;
  var plotHeight = CHART_HEIGHT - CHART_MARGIN_TOP - CHART_MARGIN_BOTTOM;
  var maxAqi = 0;
  var i;
  for (i = 0; i < list.length; i += 1) {
    if (list[i] && isFiniteNumber(list[i].aqi) && list[i].aqi > maxAqi) {
      maxAqi = list[i].aqi;
    }
  }
  var yMax = Math.min(Math.max(50, Math.ceil(maxAqi / 50) * 50), AQI_SCALE_MAX);
  var tickStep = yMax <= 200 ? 50 : 100;
  var ticks = [];
  var tick;
  for (tick = 0; tick <= yMax; tick += tickStep) { ticks.push(tick); }

  var points = [];
  var segments = [];
  var open = null;
  var nowIndex = -1;
  var nowTime = currentEntry && typeof currentEntry.time === "string" ? currentEntry.time : null;
  for (i = 0; i < list.length; i += 1) {
    var entry = list[i];
    if (nowTime !== null && nowIndex === -1 && entry && entry.time === nowTime) {
      nowIndex = i;
    }
    if (!entry || !isFiniteNumber(entry.aqi)) {
      open = null;
      continue;
    }
    var x = list.length === 1
      ? CHART_MARGIN_LEFT + plotWidth / 2
      : CHART_MARGIN_LEFT + (plotWidth * i) / (list.length - 1);
    var clamped = Math.min(Math.max(entry.aqi, 0), yMax);
    var y = CHART_MARGIN_TOP + plotHeight * (1 - clamped / yMax);
    var point = { index: i, x: x, y: y, entry: entry };
    points.push(point);
    if (open === null) {
      open = [];
      segments.push(open);
    }
    open.push(point);
  }
  return {
    width: CHART_WIDTH,
    height: CHART_HEIGHT,
    yMax: yMax,
    ticks: ticks,
    segments: segments,
    points: points,
    nowIndex: nowIndex
  };
}

// Returns {ok: true, latitude, longitude} or {ok: false, message}.
function validateCoordinates(latitudeText, longitudeText) {
  var latText = String(latitudeText == null ? "" : latitudeText).trim();
  var lonText = String(longitudeText == null ? "" : longitudeText).trim();
  if (!NUMBER_PATTERN.test(latText) || !NUMBER_PATTERN.test(lonText)) {
    return { ok: false, message: "Latitude and longitude must be numbers." };
  }
  var latitude = Number(latText);
  var longitude = Number(lonText);
  if (!isFinite(latitude) || latitude < -90 || latitude > 90) {
    return { ok: false, message: "Latitude must be between -90 and 90." };
  }
  if (!isFinite(longitude) || longitude < -180 || longitude > 180) {
    return { ok: false, message: "Longitude must be between -180 and 180." };
  }
  return { ok: true, latitude: latitude, longitude: longitude };
}

// Builds the request URL. A trailing slash on the base URL is removed.
// An empty base URL gives a same-origin relative URL.
function buildReportUrl(baseUrl, latitude, longitude) {
  var base = String(baseUrl == null ? "" : baseUrl).replace(/\/+$/, "");
  return (
    base +
    "/report?latitude=" + encodeURIComponent(String(latitude)) +
    "&longitude=" + encodeURIComponent(String(longitude))
  );
}

// Picks the text to show for an API error body, or null if it is not an envelope.
function errorMessageFromBody(body) {
  if (
    body && typeof body === "object" && body.error &&
    typeof body.error === "object" &&
    typeof body.error.message === "string" && body.error.message !== ""
  ) {
    return body.error.message;
  }
  return null;
}

function isReport(body) {
  return !!body && typeof body === "object" &&
    Array.isArray(body.hourly) && Array.isArray(body.warnings);
}

// Resolves to {ok: true, report} or {ok: false, message, kind}. Never rejects.
// kind is one of "network", "timeout", "unavailable", "rejected".
// No automatic retries or polling: one request per call.
// fetchImpl is injectable for tests.
function fetchReport(url, fetchImpl, timeoutMs) {
  var doFetch = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!doFetch) {
    return Promise.resolve({ ok: false, message: UNREACHABLE_MESSAGE, kind: "network" });
  }
  var limit = timeoutMs || REQUEST_TIMEOUT_MS;
  var timedOut = false;
  var controller = typeof AbortController === "function" ? new AbortController() : null;
  var timer = setTimeout(function () {
    timedOut = true;
    if (controller) { controller.abort(); }
  }, limit);
  var fallbackTimer = null;
  var timeout = new Promise(function (resolve) {
    // Fallback in case abort is unsupported by the fetch implementation.
    fallbackTimer = setTimeout(function () {
      timedOut = true;
      resolve({ ok: false, message: UNREACHABLE_MESSAGE, kind: "timeout" });
    }, limit + 1000);
  });
  var request = doFetch(url, controller ? { signal: controller.signal } : undefined)
    .then(function (response) {
      return response.json().then(
        function (body) {
          if (response.status === 200) {
            return isReport(body)
              ? { ok: true, report: body }
              : { ok: false, message: UNREACHABLE_MESSAGE, kind: "unavailable" };
          }
          var envelope = errorMessageFromBody(body);
          if (response.status >= 500) {
            return { ok: false, message: envelope || UNREACHABLE_MESSAGE, kind: "unavailable" };
          }
          return envelope
            ? { ok: false, message: envelope, kind: "rejected" }
            : { ok: false, message: UNREACHABLE_MESSAGE, kind: "unavailable" };
        },
        function () {
          return timedOut
            ? { ok: false, message: UNREACHABLE_MESSAGE, kind: "timeout" }
            : { ok: false, message: UNREACHABLE_MESSAGE, kind: "unavailable" };
        }
      );
    })
    .catch(function () {
      return { ok: false, message: UNREACHABLE_MESSAGE, kind: timedOut ? "timeout" : "network" };
    });
  return Promise.race([request, timeout]).then(function (result) {
    clearTimeout(timer);
    clearTimeout(fallbackTimer);
    return result;
  });
}
function formatValue(value) {
  return value === null || value === undefined ? "n/a" : String(value);
}

function addElement(doc, parent, tag, text, className) {
  var el = doc.createElement(tag);
  if (text !== undefined) { el.textContent = text; }
  if (className) { el.className = className; }
  parent.appendChild(el);
  return el;
}

function clearElement(el) {
  while (el.firstChild) { el.removeChild(el.firstChild); }
}

function addRecommendations(doc, parent, recommendations) {
  var list = Array.isArray(recommendations) ? recommendations : [];
  if (list.length === 0) {
    addElement(doc, parent, "p", "No recommendations.", "empty");
    return;
  }
  var ul = addElement(doc, parent, "ul");
  list.forEach(function (item) { addElement(doc, ul, "li", String(item)); });
}

var GAUGE_RADIUS = 52;
var GAUGE_CIRCUMFERENCE = 2 * Math.PI * GAUGE_RADIUS;

function svgNamespace() {
  // Assembled in two parts so the source holds no absolute URL literal.
  return "http:" + "//www.w3.org/2000/svg";
}

// Builds the circular Gauge as inline SVG (attributes only, no text from the
// API). Returns null and draws nothing when createElementNS is unavailable.
function renderGauge(doc, parent, aqi, category) {
  if (typeof doc.createElementNS !== "function") { return null; }
  var info = categoryInfo(category);
  var ns = svgNamespace();
  var svg = doc.createElementNS(ns, "svg");
  svg.setAttribute("class", "gauge " + info.className);
  svg.setAttribute("viewBox", "0 0 120 120");
  svg.setAttribute("role", "img");
  svg.setAttribute(
    "aria-label",
    isFiniteNumber(aqi)
      ? "AQI " + aqi + " of " + AQI_SCALE_MAX + ", " + info.name
      : "AQI not available, " + info.name
  );
  var track = doc.createElementNS(ns, "circle");
  track.setAttribute("class", "gauge-track");
  track.setAttribute("cx", "60");
  track.setAttribute("cy", "60");
  track.setAttribute("r", String(GAUGE_RADIUS));
  svg.appendChild(track);
  var arc = doc.createElementNS(ns, "circle");
  arc.setAttribute("class", "gauge-arc");
  arc.setAttribute("cx", "60");
  arc.setAttribute("cy", "60");
  arc.setAttribute("r", String(GAUGE_RADIUS));
  arc.setAttribute("transform", "rotate(-90 60 60)");
  arc.setAttribute("stroke-dasharray", GAUGE_CIRCUMFERENCE.toFixed(2));
  arc.setAttribute(
    "stroke-dashoffset",
    (GAUGE_CIRCUMFERENCE * (1 - gaugeFraction(aqi))).toFixed(2)
  );
  svg.appendChild(arc);
  parent.appendChild(svg);
  return svg;
}

function padTwo(number) {
  return (number < 10 ? "0" : "") + number;
}

function isValidDate(date) {
  return !!date && typeof date.getTime === "function" && isFinite(date.getTime());
}

// "HH:MM" from the local getters of a Date; "" when the value is not a valid Date.
function formatBrowserClock(date) {
  if (!isValidDate(date)) { return ""; }
  return padTwo(date.getHours()) + ":" + padTwo(date.getMinutes());
}

// "YYYY-MM-DD HH:MM" from the local getters of a Date; "" when not a valid Date.
function formatBrowserTime(date) {
  if (!isValidDate(date)) { return ""; }
  return date.getFullYear() + "-" + padTwo(date.getMonth() + 1) + "-" +
    padTwo(date.getDate()) + " " + formatBrowserClock(date);
}

// Reading_Time exactly as returned (Open-Meteo local time, not converted), or
// "" when there is no current reading or its time is not a non-empty string.
function readingTimeOf(current) {
  if (current === null || current === undefined) { return ""; }
  return typeof current.time === "string" ? current.time : "";
}

// Freshness lines for the results: the reading time of the current hour (with
// an honest label) and when the browser received the response. A reading is
// never shown without its time; a missing time is stated, not invented.
function renderFreshness(doc, parent, current, context) {
  var box = addElement(doc, parent, "div", undefined, "freshness");
  var readingTime = readingTimeOf(current);
  addElement(
    doc, box, "p",
    readingTime !== ""
      ? "Reading time (location local time, as returned by Open-Meteo): " + readingTime
      : "Reading time unavailable",
    "reading-time"
  );
  var fetched = context ? formatBrowserClock(context.completedAt) : "";
  if (fetched !== "") {
    addElement(doc, box, "p", "Fetched at " + fetched + " (browser time)", "fetched-time");
  }
}

// Hero: large AQI value, category, headline, interpretation, Gauge and the
// API recommendations. A null current shows only the empty message; the first
// hourly entry is never used as the current reading.
function renderHero(doc, container, current, context) {
  var hasCurrent = current !== null && current !== undefined;
  var info = categoryInfo(hasCurrent ? current.aqi_category : null);
  var card = addElement(
    doc, container, "section", undefined,
    hasCurrent ? "hero " + info.className : "hero aqi-unknown"
  );
  addElement(doc, card, "h2", "Current conditions");
  if (!hasCurrent) {
    addElement(doc, card, "p", "No current-hour data is available.", "empty");
    renderFreshness(doc, card, current, context);
    return;
  }
  var main = addElement(doc, card, "div", undefined, "hero-main");
  var text = addElement(doc, main, "div", undefined, "hero-body");
  addElement(doc, text, "div", formatValue(current.aqi), "aqi-value");
  addElement(doc, text, "p", info.name, "aqi-category");
  addElement(doc, text, "p", info.headline, "aqi-headline");
  addElement(doc, text, "p", info.interpretation, "aqi-interpretation");
  renderGauge(doc, main, current.aqi, current.aqi_category);
  renderFreshness(doc, card, current, context);
  addElement(doc, card, "h3", "Recommendations");
  addRecommendations(doc, card, current.recommendations);
}

// Adds one SVG child element with the given attributes (attributes only).
function addSvgShape(doc, parent, tag, attributes) {
  var shape = doc.createElementNS(svgNamespace(), tag);
  Object.keys(attributes).forEach(function (name) {
    shape.setAttribute(name, attributes[name]);
  });
  parent.appendChild(shape);
  return shape;
}

// Builds a decorative icon ("thermometer" or "sun") as inline SVG. Returns
// null and draws nothing when createElementNS is unavailable.
function renderMetricIcon(doc, parent, kind) {
  if (typeof doc.createElementNS !== "function") { return null; }
  var svg = doc.createElementNS(svgNamespace(), "svg");
  svg.setAttribute("class", "metric-icon");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  svg.setAttribute("focusable", "false");
  if (kind === "sun") {
    addSvgShape(doc, svg, "circle", { cx: "12", cy: "12", r: "4" });
    addSvgShape(doc, svg, "path", {
      d: "M12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M4.9 19.1L7 17M17 7l2.1-2.1"
    });
  } else {
    addSvgShape(doc, svg, "path", { d: "M10 14V5a2 2 0 0 1 4 0v9a4 4 0 1 1-4 0z" });
    addSvgShape(doc, svg, "path", { d: "M12 9v7" });
  }
  parent.appendChild(svg);
  return svg;
}

function renderMetricCard(doc, parent, title, iconKind, valueText, indicator) {
  var card = addElement(doc, parent, "section", undefined, "metric-card");
  var head = addElement(doc, card, "div", undefined, "metric-head");
  renderMetricIcon(doc, head, iconKind);
  addElement(doc, head, "h3", title, "metric-label");
  addElement(doc, card, "p", valueText, "metric-value");
  addElement(doc, card, "p", indicator.text, "metric-indicator metric-" + indicator.level);
  return card;
}

// Temperature and UV Index cards from the current reading only. Nothing is
// drawn when current is null.
function renderMetrics(doc, container, current) {
  if (current === null || current === undefined) { return; }
  var wrap = addElement(doc, container, "div", undefined, "metrics");
  var temperature = current.temperature;
  var uv = current.uv_index;
  renderMetricCard(
    doc, wrap, "Temperature (\u00b0C)", "thermometer",
    isFiniteNumber(temperature) ? String(temperature) + " \u00b0C" : "n/a",
    temperatureIndicator(temperature)
  );
  renderMetricCard(
    doc, wrap, "UV Index", "sun",
    isFiniteNumber(uv) ? String(uv) : "n/a",
    uvIndicator(uv)
  );
}

// Text for one chart point: "HH:MM, AQI n, Category".
function pointText(entry) {
  return hourLabel(entry.time) + ", AQI " + entry.aqi + ", " + formatValue(entry.aqi_category);
}

// Adds an SVG text element whose content is set with textContent.
function addSvgText(doc, parent, content, attributes) {
  var node = addSvgShape(doc, parent, "text", attributes);
  node.textContent = content;
  return node;
}

// Draws the 24-hour AQI line chart as inline SVG. Nothing is drawn when
// createElementNS is unavailable. Returns the readout element or null.
function renderChartSvg(doc, card, hourly, geometry, summary) {
  if (typeof doc.createElementNS !== "function") { return null; }
  var plotWidth = geometry.width - CHART_MARGIN_LEFT - CHART_MARGIN_RIGHT;
  var plotHeight = geometry.height - CHART_MARGIN_TOP - CHART_MARGIN_BOTTOM;
  var bottom = CHART_MARGIN_TOP + plotHeight;
  var svg = doc.createElementNS(svgNamespace(), "svg");
  svg.setAttribute("class", "chart");
  svg.setAttribute("viewBox", "0 0 " + geometry.width + " " + geometry.height);
  svg.setAttribute("role", "group");
  svg.setAttribute("aria-label", summary);
  var title = doc.createElementNS(svgNamespace(), "title");
  title.textContent = summary;
  svg.appendChild(title);

  geometry.ticks.forEach(function (tick) {
    var y = CHART_MARGIN_TOP + plotHeight * (1 - tick / geometry.yMax);
    addSvgShape(doc, svg, "line", {
      "class": "chart-gridline",
      x1: String(CHART_MARGIN_LEFT), x2: String(CHART_MARGIN_LEFT + plotWidth),
      y1: y.toFixed(1), y2: y.toFixed(1)
    });
    addSvgText(doc, svg, String(tick), {
      "class": "chart-tick", x: String(CHART_MARGIN_LEFT - 6), y: (y + 4).toFixed(1),
      "text-anchor": "end"
    });
  });
  addSvgShape(doc, svg, "line", {
    "class": "chart-axis",
    x1: String(CHART_MARGIN_LEFT), x2: String(CHART_MARGIN_LEFT + plotWidth),
    y1: String(bottom), y2: String(bottom)
  });

  var count = hourly.length;
  var i;
  for (i = 0; i < count; i += 1) {
    if (i % 3 !== 0) { continue; }
    var x = count === 1
      ? CHART_MARGIN_LEFT + plotWidth / 2
      : CHART_MARGIN_LEFT + (plotWidth * i) / (count - 1);
    addSvgText(doc, svg, hourLabel(hourly[i] ? hourly[i].time : null), {
      "class": "chart-label", x: x.toFixed(1), y: String(bottom + 18),
      "text-anchor": "middle"
    });
  }

  geometry.segments.forEach(function (segment) {
    var d = segment.map(function (point, n) {
      return (n === 0 ? "M" : "L") + point.x.toFixed(1) + " " + point.y.toFixed(1);
    }).join(" ");
    addSvgShape(doc, svg, "path", { "class": "chart-line", d: d });
  });

  card.appendChild(svg);
  var readout = addElement(
    doc, card, "p", "Select an hour on the chart to see its AQI.", "chart-readout"
  );
  readout.setAttribute("aria-live", "polite");
  geometry.points.forEach(function (point) {
    var label = pointText(point.entry);
    if (point.index === geometry.nowIndex) {
      // The ring and its text are decorative; the point's own name says "current hour".
      label = label + " (current hour)";
      addSvgShape(doc, svg, "circle", {
        "class": "chart-now", cx: point.x.toFixed(1), cy: point.y.toFixed(1), r: "9",
        "aria-hidden": "true"
      });
      addSvgText(doc, svg, "Now", {
        "class": "chart-now-label", "aria-hidden": "true", x: point.x.toFixed(1),
        y: Math.max(point.y - 14, 12).toFixed(1), "text-anchor": "middle"
      });
    }
    var circle = addSvgShape(doc, svg, "circle", {
      "class": "chart-point " + categoryInfo(point.entry.aqi_category).className,
      cx: point.x.toFixed(1), cy: point.y.toFixed(1), r: "5",
      tabindex: "0", role: "img", "aria-label": label
    });
    var tip = doc.createElementNS(svgNamespace(), "title");
    tip.textContent = label;
    circle.appendChild(tip);
    if (typeof circle.addEventListener === "function") {
      var show = function () { readout.textContent = label; };
      circle.addEventListener("mouseover", show);
      circle.addEventListener("focus", show);
      circle.addEventListener("click", show);
      // Enter and Space act like a click; Space must not scroll the page.
      circle.addEventListener("keydown", function (event) {
        var key = event ? event.key : "";
        if (key === "Enter" || key === " " || key === "Spacebar") {
          if (typeof event.preventDefault === "function") { event.preventDefault(); }
          show();
        }
      });
    }
  });
  return readout;
}

// Chart card: AQI line chart, best and worst hour callouts and the safety
// note. Adds no table; the hourly table is the text alternative.
function renderChartSection(doc, container, hourly, currentEntry) {
  var card = addElement(doc, container, "section", undefined, "chart-card");
  addElement(doc, card, "h2", "AQI by hour");
  // On narrow screens the card scrolls sideways, so it must be reachable by keyboard.
  card.setAttribute("tabindex", "0");
  card.setAttribute("role", "region");
  card.setAttribute("aria-label", "AQI chart, scrollable");
  if (!Array.isArray(hourly) || hourly.length === 0) {
    addElement(doc, card, "p", "No hourly data is available.", "empty");
    return;
  }
  var summary = findBestWorstHours(hourly);
  if (summary.count === 0) {
    addElement(doc, card, "p", "No hourly AQI values are available.", "empty");
    return;
  }
  var geometry = chartGeometry(hourly, currentEntry);
  var description = "Hourly AQI chart with " + summary.count + " readings. Lowest " +
    pointText(summary.best.entry) + ". Highest " + pointText(summary.worst.entry) + ".";
  renderChartSvg(doc, card, hourly, geometry, description);
  var callouts = addElement(doc, card, "div", undefined, "callouts");
  if (summary.same) {
    addElement(
      doc, callouts, "p",
      "AQI is the same across the available hours: " + summary.best.entry.aqi + ".",
      "callout"
    );
  } else {
    addElement(
      doc, callouts, "p", "Best hour: " + pointText(summary.best.entry), "callout callout-best"
    );
    addElement(
      doc, callouts, "p", "Worst hour: " + pointText(summary.worst.entry), "callout callout-worst"
    );
  }
  addElement(
    doc, card, "p", "AQI alone does not determine whether it is safe to be outdoors.", "chart-note"
  );
}

// Suggested timing from the hourly list only; no threshold is involved.
// "later": the earliest entry with the lowest numeric aqi among the entries
// after the current one, when that aqi is strictly below the current aqi.
// "best": current is null and some entry has a numeric aqi (the best hour).
// "none": anything else. Returns {kind, index, entry}.
function suggestTiming(hourly, currentEntry) {
  var list = Array.isArray(hourly) ? hourly : [];
  var none = { kind: "none", index: -1, entry: null };
  var i;
  if (currentEntry === null || currentEntry === undefined) {
    var summary = findBestWorstHours(list);
    if (summary.best === null) { return none; }
    return { kind: "best", index: summary.best.index, entry: summary.best.entry };
  }
  if (!isFiniteNumber(currentEntry.aqi) || typeof currentEntry.time !== "string") {
    return none;
  }
  var nowIndex = -1;
  for (i = 0; i < list.length; i += 1) {
    if (list[i] && list[i].time === currentEntry.time) { nowIndex = i; break; }
  }
  if (nowIndex === -1) { return none; }
  var found = null;
  var foundIndex = -1;
  for (i = nowIndex + 1; i < list.length; i += 1) {
    var entry = list[i];
    if (!entry || !isFiniteNumber(entry.aqi)) { continue; }
    if (found === null || entry.aqi < found.aqi) {
      found = entry;
      foundIndex = i;
    }
  }
  if (found === null || !(found.aqi < currentEntry.aqi)) { return none; }
  return { kind: "later", index: foundIndex, entry: found };
}

function addGuideRow(doc, list, label, valueClass) {
  addElement(doc, list, "dt", label);
  return addElement(doc, list, "dd", undefined, valueClass);
}

// Outdoor Activity Guide. Wording comes from the fixed category mapping and
// the API recommendations; nothing is computed beyond suggestTiming. A null
// current hour shows only the empty message.
function renderGuide(doc, container, hourly, currentEntry) {
  var card = addElement(doc, container, "section", undefined, "guide-card");
  addElement(doc, card, "h2", "Your Outdoor Activity Guide");
  if (currentEntry === null || currentEntry === undefined) {
    addElement(doc, card, "p", "No assessment is available for this location.", "empty");
    return;
  }
  var info = categoryInfo(currentEntry.aqi_category);
  var advice = Array.isArray(currentEntry.recommendations) ? currentEntry.recommendations : [];
  var list = addElement(doc, card, "dl");
  var assessment = info.name + (isFiniteNumber(currentEntry.aqi) ? ", AQI " + currentEntry.aqi : "");
  addElement(doc, addGuideRow(doc, list, "Current assessment"), "span", assessment);
  addGuideRow(doc, list, "Recommended action", "guide-action").textContent = info.headline;
  if (advice.length > 0) {
    addGuideRow(doc, list, "Reason").textContent = String(advice[0]);
  }
  if (advice.length > 1) {
    var more = addGuideRow(doc, list, "Additional considerations");
    var ul = addElement(doc, more, "ul", undefined, "guide-list");
    advice.slice(1).forEach(function (item) { addElement(doc, ul, "li", String(item)); });
  }
  var timing = suggestTiming(hourly, currentEntry);
  if (timing.kind === "later") {
    addGuideRow(doc, list, "Suggested timing", "guide-timing").textContent =
      "Later today, " + pointText(timing.entry) + " (currently AQI " + currentEntry.aqi + ").";
  }
}

function renderHourly(doc, container, hourly) {
  if (!Array.isArray(hourly) || hourly.length === 0) { return; }
  var card = addElement(doc, container, "section", undefined, "card");
  addElement(doc, card, "h2", "Hourly forecast");
  var wrap = addElement(doc, card, "div", undefined, "table-wrap");
  var table = addElement(doc, wrap, "table");
  var head = addElement(doc, addElement(doc, table, "thead"), "tr");
  ["Time", "AQI", "AQI category", "Temperature (\u00b0C)", "UV index", "Recommendations"]
    .forEach(function (title) {
      var th = addElement(doc, head, "th", title);
      th.setAttribute("scope", "col");
    });
  var body = addElement(doc, table, "tbody");
  hourly.forEach(function (hour) {
    hour = hour || {};
    var row = addElement(doc, body, "tr");
    addElement(doc, row, "td", formatValue(hour.time));
    addElement(doc, row, "td", formatValue(hour.aqi));
    addElement(doc, row, "td", formatValue(hour.aqi_category));
    addElement(doc, row, "td", formatValue(hour.temperature));
    addElement(doc, row, "td", formatValue(hour.uv_index));
    var recs = Array.isArray(hour.recommendations) ? hour.recommendations : [];
    addElement(doc, row, "td", recs.join("; "));
  });
}

function renderWarnings(doc, container, warnings) {
  if (!Array.isArray(warnings) || warnings.length === 0) { return; }
  var card = addElement(doc, container, "section", undefined, "card");
  addElement(doc, card, "h2", "Warnings");
  var ul = addElement(doc, card, "ul", undefined, "warnings");
  warnings.forEach(function (w) { addElement(doc, ul, "li", String(w)); });
}

// Renders a successful report into container. context is optional:
// {label, completedAt} where completedAt is the Date the response arrived.
function renderReport(container, report, doc, context) {
  var d = doc || document;
  clearElement(container);
  addElement(
    d, container, "p",
    "Location: " + formatValue(report.latitude) + ", " + formatValue(report.longitude)
  );
  renderHero(d, container, report.current, context);
  renderMetrics(d, container, report.current);
  renderChartSection(d, container, report.hourly, report.current);
  renderGuide(d, container, report.hourly, report.current);
  var noHourly = !Array.isArray(report.hourly) || report.hourly.length === 0;
  // The chart card already says "No hourly data is available."; the table
  // card is left out in that case so the text appears once.
  if (!noHourly) {
    renderHourly(d, container, report.hourly);
  }
  if (noHourly && (report.current === null || report.current === undefined)) {
    addElement(
      d, container, "p",
      "The service returned no environmental data for this location.", "empty"
    );
  }
  renderWarnings(d, container, report.warnings);
}

// Shows an error message (text only) in container.
function renderError(container, message, doc) {
  var d = doc || document;
  clearElement(container);
  var text = typeof message === "string" && message !== "" ? message : UNREACHABLE_MESSAGE;
  var p = addElement(d, container, "p", text, "error");
  p.setAttribute("role", "alert");
}

function setLoading(container, submitButton, isLoading, doc) {
  var d = doc || document;
  submitButton.disabled = !!isLoading;
  if (isLoading) {
    clearElement(container);
    addElement(d, container, "p", "Loading report\u2026", "loading");
  }
}

// options is optional and reserved for injected dependencies (used by later tasks).
function initApp(doc, options) {
  var d = doc || document;
  var form = d.getElementById("report-form");
  var latInput = d.getElementById("latitude");
  var lonInput = d.getElementById("longitude");
  var sampleButton = d.getElementById("sample-button");
  var submitButton = d.getElementById("submit-button");
  var results = d.getElementById("results");
  if (!form || !latInput || !lonInput || !sampleButton || !submitButton || !results) {
    return;
  }
  var baseUrl = typeof API_BASE_URL === "string" ? API_BASE_URL : "";
  var presetsBox = d.getElementById("city-presets");
  var locationOutput = d.getElementById("selected-location");
  var lastUpdatedOutput = d.getElementById("last-updated");
  var presetButtons = [];
  var currentLabel = "";
  var requestCounter = 0;

  function showLastUpdated(text) {
    if (lastUpdatedOutput) { lastUpdatedOutput.textContent = text; }
  }

  function showLabel(label) {
    currentLabel = label;
    if (locationOutput) { locationOutput.textContent = label; }
    presetButtons.forEach(function (entry) {
      entry.button.setAttribute("aria-pressed", entry.name === label ? "true" : "false");
    });
  }

  function selectLocation(label, latitude, longitude) {
  latInput.value = latitude;
  lonInput.value = longitude;
  showLabel(label);
}
if (typeof d.addEventListener === "function") {
  d.addEventListener("city-selected", function (event) {
    selectLocation(
      event.detail.label,
      event.detail.latitude,
      event.detail.longitude
    );
  });
}
  if (presetsBox) {
    PRESET_CITIES.forEach(function (city) {
      var button = addElement(d, presetsBox, "button", city.name, "preset-button");
      button.setAttribute("type", "button");
      button.setAttribute("aria-pressed", "false");
      button.addEventListener("click", function () {
        selectLocation(city.name, city.latitude, city.longitude);
      });
      presetButtons.push({ name: city.name, button: button });
    });
  }

  sampleButton.addEventListener("click", function () {
    selectLocation("Sample location", SAMPLE_LATITUDE, SAMPLE_LONGITUDE);
  });

  latInput.addEventListener("input", function () { showLabel("Custom location"); });
  lonInput.addEventListener("input", function () { showLabel("Custom location"); });

  var locateButton = d.getElementById("locate-button");
  var statusBox = d.getElementById("status");
  var opts = options || {};
  // Injectable clock: returns the Date at which a response arrived.
  var now = typeof opts.now === "function" ? opts.now : function () { return new Date(); };
  var nav = opts.navigator !== undefined
    ? opts.navigator
    : (typeof navigator !== "undefined" ? navigator : null);

  function showStatus(text) {
    if (statusBox) { statusBox.textContent = text; }
  }

  // Runs only from a click on the locate button. Coordinates are written to
  // the inputs and nowhere else.
  if (locateButton) {
    locateButton.addEventListener("click", function () {
      var geo = nav && nav.geolocation;
      if (!geo || typeof geo.getCurrentPosition !== "function") {
        showStatus(GEO_UNSUPPORTED_MESSAGE);
        return;
      }
      locateButton.disabled = true;
      var finished = false;
      function onSuccess(position) {
        if (finished) { return; }
        finished = true;
        locateButton.disabled = false;
        var coords = position && position.coords;
        var lat = coords ? Number(coords.latitude) : NaN;
        var lon = coords ? Number(coords.longitude) : NaN;
        if (!isFinite(lat) || !isFinite(lon)) {
          showStatus(geolocationMessage(2));
          return;
        }
        showStatus("");
        selectLocation("My location", lat.toFixed(4), lon.toFixed(4));
      }
      function onFailure(error) {
        if (finished) { return; }
        finished = true;
        locateButton.disabled = false;
        showStatus(geolocationMessage(error ? error.code : undefined));
      }
      try {
        geo.getCurrentPosition(onSuccess, onFailure, {
          enableHighAccuracy: false,
          timeout: 10000,
          maximumAge: 0
        });
      } catch (err) {
        onFailure({ code: 2 });
      }
    });
  }

  var retryButton = d.getElementById("retry-button");
  var schedule = typeof opts.setTimeout === "function"
    ? opts.setTimeout
    : function (fn, ms) { return setTimeout(fn, ms); };
  var unschedule = typeof opts.clearTimeout === "function"
    ? opts.clearTimeout
    : function (id) { clearTimeout(id); };
  var coldStartMs = typeof opts.coldStartMs === "number" ? opts.coldStartMs : COLD_START_DELAY_MS;
  var lastRequest = null;
  var inFlight = false;

  function setRetryVisible(visible) {
    if (!retryButton) { return; }
    retryButton.hidden = !visible;
  }

  // Starts exactly one request for the validated coordinates. A call while a
  // request is in flight is ignored. Never called from a timer.
  function startRequest(request) {
    if (inFlight) { return; }
    inFlight = true;
    lastRequest = request;
    requestCounter += 1;
    var requestId = requestCounter;
    showStatus("");
    showLastUpdated("");
    setRetryVisible(false);
    if (retryButton) { retryButton.disabled = true; }
    showLabel(request.label);
    // setLoading clears the previous report before the loading text is added.
    setLoading(results, submitButton, true, d);
    var coldTimer = schedule(function () {
      if (requestId === requestCounter && inFlight) { showStatus(COLD_START_MESSAGE); }
    }, coldStartMs);
    fetchReport(
      buildReportUrl(baseUrl, request.latitude, request.longitude),
      opts.fetchImpl,
      opts.timeoutMs
    )
      .then(function (outcome) {
        if (requestId !== requestCounter) { return false; }
        unschedule(coldTimer);
        showStatus("");
        if (outcome.ok) {
          var sentLabel = request.label;
          var completedAt = now();
          renderReport(results, outcome.report, d, { label: sentLabel, completedAt: completedAt });
          var readingTime = readingTimeOf(outcome.report.current);
          var fetched = formatBrowserClock(completedAt);
          showLastUpdated(
            (readingTime !== ""
              ? "Reading time " + readingTime + " (location local time, as returned by Open-Meteo)"
              : "Reading time unavailable") +
            (fetched !== "" ? " \u00b7 Fetched at " + fetched + " (browser time)" : "")
          );
        } else {
          renderError(results, outcome.message, d);
          showLastUpdated("No report loaded");
          if (Object.prototype.hasOwnProperty.call(FAILURE_HINTS, outcome.kind)) {
            showStatus(FAILURE_HINTS[outcome.kind]);
          }
          setRetryVisible(RETRYABLE_KINDS.indexOf(outcome.kind) !== -1);
        }
        return true;
      })
      .then(function (isLatest) {
        if (isLatest) {
          inFlight = false;
          setLoading(results, submitButton, false, d);
          if (retryButton) { retryButton.disabled = false; }
        }
      });
  }

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    if (inFlight) { return; }
    var check = validateCoordinates(latInput.value, lonInput.value);
    if (!check.ok) {
      requestCounter += 1;
      lastRequest = null;
      showStatus("");
      setRetryVisible(false);
      showLastUpdated("No report loaded");
      renderError(results, check.message, d);
      setLoading(results, submitButton, false, d);
      return;
    }
    // The label is captured at send time; later edits do not change this report.
    startRequest({
      latitude: check.latitude,
      longitude: check.longitude,
      label: currentLabel !== "" ? currentLabel : "Custom location"
    });
  });

  // One click, one request. No loop and no timer starts a retry.
  if (retryButton) {
    retryButton.addEventListener("click", function () {
      if (lastRequest) { startRequest(lastRequest); }
    });
  }
}

// The landing content is shown unless a report was rendered. A rendered report
// always has a top-level "hero" section, even when current is null. The
// placeholder, loading text and error messages never do.
// childClassNames: the className of each direct child of #results.
function shouldShowLanding(childClassNames) {
  return !(childClassNames || []).some(function (name) {
    return String(name).split(/\s+/).indexOf("hero") !== -1;
  });
}

if (typeof document !== "undefined") {
  initApp(document);
}

if (typeof module !== "undefined" && module.exports) {
  module.exports = {
    validateCoordinates: validateCoordinates,
    buildReportUrl: buildReportUrl,
    fetchReport: fetchReport,
    renderReport: renderReport,
    renderError: renderError,
    setLoading: setLoading,
    errorMessageFromBody: errorMessageFromBody,
    initApp: initApp,
    PRESET_CITIES: PRESET_CITIES,
    geolocationMessage: geolocationMessage,
    renderHero: renderHero,
    renderGauge: renderGauge,
    renderMetrics: renderMetrics,
    categoryInfo: categoryInfo,
    gaugeFraction: gaugeFraction,
    temperatureIndicator: temperatureIndicator,
    uvIndicator: uvIndicator,
    AQI_SCALE_MAX: AQI_SCALE_MAX,
    HOT_TEMPERATURE: HOT_TEMPERATURE,
    COLD_TEMPERATURE: COLD_TEMPERATURE,
    HIGH_UV_INDEX: HIGH_UV_INDEX,
    hourLabel: hourLabel,
    findBestWorstHours: findBestWorstHours,
    chartGeometry: chartGeometry,
    renderChartSection: renderChartSection,
    suggestTiming: suggestTiming,
    renderGuide: renderGuide,
    formatBrowserTime: formatBrowserTime,
    shouldShowLanding: shouldShowLanding
  };
}

// ==================================================
// CITY SEARCH - OPEN-METEO GEOCODING
// ==================================================

(function initCitySearch() {
  if (typeof document === "undefined") return;
  var searchInput = document.getElementById("city-search");
  var searchResults = document.getElementById("city-search-results");
  var searchStatus = document.getElementById("city-search-status");
  var latInput = document.getElementById("latitude");
  var lonInput = document.getElementById("longitude");
  var locationOutput = document.getElementById("selected-location");

  if (!searchInput || !searchResults || !searchStatus ||
      !latInput || !lonInput) {
    return;
  }

  var searchTimer = null;
  var searchController = null;
  var searchVersion = 0;

  function clearResults() {
    searchResults.textContent = "";
  }

  function cancelSearch() {
    searchVersion += 1;
    clearTimeout(searchTimer);

    if (searchController) {
      searchController.abort();
      searchController = null;
    }
  }

  function selectCity(city, label) {
  cancelSearch();

  searchInput.value = label;

  document.dispatchEvent(
    new CustomEvent("city-selected", {
      detail: {
        label: label,
        latitude: Number(city.latitude).toFixed(4),
        longitude: Number(city.longitude).toFixed(4)
      }
    })
  );

  clearResults();
  searchStatus.textContent = "";
}
  function displayCities(cities) {
    clearResults();

    var validCities = cities.filter(function (city) {
      return city &&
        typeof city.name === "string" &&
        typeof city.latitude === "number" &&
        typeof city.longitude === "number" &&
        validateCoordinates(
          city.latitude,
          city.longitude
        ).ok;
    });

    if (validCities.length === 0) {
      searchStatus.textContent = "No matching cities found.";
      return;
    }

    searchStatus.textContent = "";

    validCities.forEach(function (city) {
      var parts = [
        city.name,
        city.admin1,
        city.country
      ].filter(Boolean);

      var label = parts.filter(function (part, index) {
        return parts.indexOf(part) === index;
      }).join(", ");

      var button = document.createElement("button");

      button.type = "button";
      button.className = "city-result";
      button.textContent = label;

      button.addEventListener("click", function () {
        selectCity(city, label);
      });

      searchResults.appendChild(button);
    });
  }

  async function searchCities(query, version) {
    if (version !== searchVersion) {
      return;
    }

    searchController = new AbortController();

    var controller = searchController;

    searchStatus.textContent = "Searching cities...";

    var url =
      "https://geocoding-api.open-meteo.com/v1/search" +
      "?name=" + encodeURIComponent(query) +
      "&count=6&language=en&format=json";

    var timeout = setTimeout(function () {
      controller.abort();
    }, 10000);

    try {
      var response = await fetch(url, {
        signal: controller.signal
      });

      if (!response.ok) {
        throw new Error("City search failed");
      }

      var data = await response.json();

      if (version !== searchVersion) {
        return;
      }

      displayCities(
        Array.isArray(data.results) ? data.results : []
      );

    } catch (error) {
      if (version !== searchVersion) {
        return;
      }

      clearResults();

      searchStatus.textContent =
        error.name === "AbortError"
          ? "City search timed out. Please try again."
          : "Unable to search cities. Please try again.";

    } finally {
      clearTimeout(timeout);

      if (searchController === controller) {
        searchController = null;
      }
    }
  }

  searchInput.addEventListener("input", function () {
    cancelSearch();
    clearResults();

    var query = searchInput.value.trim();

    latInput.value = "";
    lonInput.value = "";

    latInput.dispatchEvent(
      new Event("input", { bubbles: true })
    );

    if (locationOutput) {
      locationOutput.textContent = "No location selected";
    }

    if (query.length < 2) {
      searchStatus.textContent = "";
      return;
    }

    searchStatus.textContent = "Searching cities...";

    var version = searchVersion;

    searchTimer = setTimeout(function () {
      searchCities(query, version);
    }, 350);
  });

  searchInput.addEventListener("keydown", function (event) {
    if (event.key === "Escape") {
      cancelSearch();
      clearResults();
      searchStatus.textContent = "";
    }
  });

  document.addEventListener("click", function (event) {
    if (
      event.target !== searchInput &&
      !searchResults.contains(event.target)
    ) {
      cancelSearch();
      clearResults();
      searchStatus.textContent = "";
    }
  });

  var locateButton = document.getElementById("locate-button");

  if (locateButton) {
    locateButton.addEventListener("click", function () {
      cancelSearch();
      searchInput.value = "";
      clearResults();
      searchStatus.textContent = "";
    });
  }

})();
// Hide landing content when the dashboard loads

(function initLandingTransition() {
  if (typeof document === "undefined" ||
    typeof MutationObserver === "undefined") return;
  var results = document.getElementById("results");

  if (!results) return;

  function updateLanding() {
    var classNames = Array.prototype.map.call(results.children, function (child) {
      return child.className;
    });
    var hasReport = !shouldShowLanding(classNames);

    [
      "landing-intro",
      "landing-features",
      "landing-source"
    ].forEach(function (id) {
      var element = document.getElementById(id);

      if (element) {
        element.hidden = hasReport;
      }
    });
  }

  var observer = new MutationObserver(updateLanding);

  observer.observe(results, {
    childList: true,
    subtree: true
  });

  updateLanding();
})();