// Silent Signals frontend logic. No build step, no third-party code.
// All API-provided values are inserted with textContent only.
// API_BASE_URL is defined in config.js, which is loaded before this file.

var SAMPLE_LATITUDE = "52.52";
var SAMPLE_LONGITUDE = "13.41";
var REQUEST_TIMEOUT_MS = 30000;
var UNREACHABLE_MESSAGE = "The service could not be reached. Please try again later.";
var NUMBER_PATTERN = /^[+-]?(\d+(\.\d*)?|\.\d+)$/;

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

// Resolves to {ok: true, report} or {ok: false, message}. Never rejects.
// fetchImpl is injectable for tests.
function fetchReport(url, fetchImpl, timeoutMs) {
  var doFetch = fetchImpl || (typeof fetch === "function" ? fetch : null);
  if (!doFetch) {
    return Promise.resolve({ ok: false, message: UNREACHABLE_MESSAGE });
  }
  var controller = typeof AbortController === "function" ? new AbortController() : null;
  var timer = setTimeout(function () {
    if (controller) { controller.abort(); }
  }, timeoutMs || REQUEST_TIMEOUT_MS);
  var timeout = new Promise(function (resolve) {
    // Fallback in case abort is unsupported by the fetch implementation.
    setTimeout(function () {
      resolve({ ok: false, message: UNREACHABLE_MESSAGE });
    }, (timeoutMs || REQUEST_TIMEOUT_MS) + 1000);
  });
  var request = doFetch(url, controller ? { signal: controller.signal } : undefined)
    .then(function (response) {
      return response.json().then(
        function (body) {
          if (response.status === 200) {
            return isReport(body)
              ? { ok: true, report: body }
              : { ok: false, message: UNREACHABLE_MESSAGE };
          }
          return { ok: false, message: errorMessageFromBody(body) || UNREACHABLE_MESSAGE };
        },
        function () {
          return { ok: false, message: UNREACHABLE_MESSAGE };
        }
      );
    })
    .catch(function () {
      return { ok: false, message: UNREACHABLE_MESSAGE };
    });
  return Promise.race([request, timeout]).then(function (result) {
    clearTimeout(timer);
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

function renderCurrent(doc, container, current) {
  var card = addElement(doc, container, "section", undefined, "card");
  addElement(doc, card, "h2", "Current conditions");
  if (current === null || current === undefined) {
    addElement(doc, card, "p", "No current-hour data is available.", "empty");
    return;
  }
  var dl = addElement(doc, card, "dl");
  [
    ["Time", current.time],
    ["AQI", current.aqi],
    ["AQI category", current.aqi_category],
    ["Temperature (\u00b0C)", current.temperature],
    ["UV index", current.uv_index]
  ].forEach(function (pair) {
    addElement(doc, dl, "dt", pair[0]);
    addElement(doc, dl, "dd", formatValue(pair[1]));
  });
  addElement(doc, card, "h3", "Recommendations");
  addRecommendations(doc, card, current.recommendations);
}

function renderHourly(doc, container, hourly) {
  var card = addElement(doc, container, "section", undefined, "card");
  addElement(doc, card, "h2", "Hourly forecast");
  if (!hourly || hourly.length === 0) {
    addElement(doc, card, "p", "No hourly data is available.", "empty");
    return;
  }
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
  if (!warnings || warnings.length === 0) { return; }
  var card = addElement(doc, container, "section", undefined, "card");
  addElement(doc, card, "h2", "Warnings");
  var ul = addElement(doc, card, "ul", undefined, "warnings");
  warnings.forEach(function (w) { addElement(doc, ul, "li", String(w)); });
}

// Renders a successful report into container.
function renderReport(container, report, doc) {
  var d = doc || document;
  clearElement(container);
  addElement(
    d, container, "p",
    "Location: " + formatValue(report.latitude) + ", " + formatValue(report.longitude)
  );
  renderCurrent(d, container, report.current);
  if (!report.hourly || report.hourly.length === 0) {
    var card = addElement(d, container, "section", undefined, "card");
    addElement(d, card, "h2", "Hourly forecast");
    addElement(d, card, "p", "No hourly data is available.", "empty");
  } else {
    renderHourly(d, container, report.hourly);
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

function initApp(doc) {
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

  sampleButton.addEventListener("click", function () {
    latInput.value = SAMPLE_LATITUDE;
    lonInput.value = SAMPLE_LONGITUDE;
  });

  form.addEventListener("submit", function (event) {
    event.preventDefault();
    var check = validateCoordinates(latInput.value, lonInput.value);
    if (!check.ok) {
      renderError(results, check.message, d);
      return;
    }
    setLoading(results, submitButton, true, d);
    fetchReport(buildReportUrl(baseUrl, check.latitude, check.longitude))
      .then(function (outcome) {
        if (outcome.ok) {
          renderReport(results, outcome.report, d);
        } else {
          renderError(results, outcome.message, d);
        }
      })
      .then(function () {
        setLoading(results, submitButton, false, d);
      });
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
    initApp: initApp
  };
}
