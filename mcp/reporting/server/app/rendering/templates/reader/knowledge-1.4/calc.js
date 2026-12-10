(function () {
  "use strict";
  var SVG_NS = "http://www.w3.org/2000/svg";
  var SENSITIVITY_STEPS = 25;
  var INPUT_MESSAGE = "введите число";
  var DOMAIN_MESSAGE = "вне области определения";
  var INVALID_MESSAGE = "ошибка формулы";
  var RANGE_MESSAGE = "вне допустимого диапазона ";
  var WIRING_MESSAGE = "Формула недоступна в браузере: ";
  var CALC_ERROR_MESSAGE = "Ошибка вычисления: ";
  var WARNING_TEXT = "Расхождение вычислений: результаты в браузере не совпадают с проверенными образцами";
  var STATUS_OK = "ok";
  var STATUS_INCOMPLETE = "incomplete";
  var STATUS_OUT_OF_RANGE = "out-of-range";

  function uiError(message) { var e = new Error(message); e.code = "CALCULATOR_UI_MISMATCH"; return e; }

  function svgElement(name, attributes, text) {
    var element = document.createElementNS(SVG_NS, name);
    for (var key in attributes) {
      if (Object.prototype.hasOwnProperty.call(attributes, key)) element.setAttribute(key, attributes[key]);
    }
    if (text !== undefined) element.textContent = text;
    return element;
  }
  function elementsByAttribute(section, name) {
    var found = section.querySelectorAll("[" + name + "]"), map = {};
    for (var i = 0; i < found.length; i++) map[found[i].getAttribute(name)] = found[i];
    return map;
  }
  function compareThreshold(value, op, threshold) {
    if (op === "<") return value < threshold;
    if (op === "<=") return value <= threshold;
    if (op === ">") return value > threshold;
    return value >= threshold;
  }

  // A setup failure surfaces through the warning, not just silence: a dead
  // calculator must not look the same as one that simply has nothing to show.
  function wireCalculator(section, entry) {
    var warning = section.querySelector(".calc-warning");
    if (!entry) {
      if (warning) { warning.textContent = WIRING_MESSAGE + "CALCULATOR_DATA_MISSING"; warning.hidden = false; }
      return;
    }
    try {
      var ast = AppFactoryCalcFormula.parse(entry.formula);
      var controls = elementsByAttribute(section, "data-input");
      var provBlocks = elementsByAttribute(section, "data-prov");
      var output = section.querySelector("[data-output]");
      var sensitivitySvg = section.querySelector("[data-sens]");
      var thresholdEls = section.querySelectorAll("[data-threshold]");

      var updateProvenance = function (input, row) {
        var block = provBlocks[input.id];
        if (!block || !row) return;
        var sourceEl = block.querySelector("[data-prov-source]"), refEl = block.querySelector("[data-prov-ref]"), quoteEl = block.querySelector("[data-prov-quote]");
        if (sourceEl) sourceEl.textContent = row.source_label;
        if (refEl) { refEl.textContent = "[" + row.ref_number + "]"; refEl.setAttribute("href", "#ref-" + row.ref_number); }
        if (quoteEl) quoteEl.textContent = row.quote;
      };
      var currentValues = function () {
        var values = {}, status = STATUS_OK, range = null, j;
        for (j = 0; j < entry.inputs.length; j++) {
          var current = entry.inputs[j], control = controls[current.id];
          if (current.source === "collection") {
            var row = current.rows[control.selectedIndex];
            updateProvenance(current, row);
            if (!row) { status = STATUS_INCOMPLETE; continue; }
            values[current.id] = row.value;
          } else {
            var raw = control.value, parsed = raw === "" ? NaN : parseFloat(raw);
            if (raw === "" || isNaN(parsed)) { status = STATUS_INCOMPLETE; continue; }
            var outOfRange = current.range && (parsed < current.range[0] || parsed > current.range[1]);
            if (outOfRange) { status = STATUS_OUT_OF_RANGE; range = current.range; continue; }
            values[current.id] = parsed;
          }
        }
        return { values: values, status: status, range: range };
      };
      var setThresholds = function (result) {
        for (var j = 0; j < thresholdEls.length; j++) {
          var el = thresholdEls[j], mark = el.querySelector(".calc-mark"), spec = entry.thresholds[j];
          if (!mark) continue;
          if (result === null || !spec) { mark.textContent = ""; el.removeAttribute("data-state"); continue; }
          var reached = compareThreshold(result, spec.compare, spec.value);
          mark.textContent = reached ? "✓ достигнут" : "✗ не достигнут";
          el.setAttribute("data-state", reached ? "reached" : "not-reached");
        }
      };
      var clearSensitivity = function () {
        if (!sensitivitySvg) return;
        while (sensitivitySvg.firstChild) sensitivitySvg.removeChild(sensitivitySvg.firstChild);
      };
      // The island carries no chosen sensitivity input — only the static
      // print chart does (built server-side from the dataset's own choice)
      // — so the live curve always varies the calculator's first user input.
      var drawSensitivity = function (baseValues) {
        clearSensitivity();
        if (!sensitivitySvg) return;
        var target = null, j;
        for (j = 0; j < entry.inputs.length; j++) {
          if (entry.inputs[j].source === "user") { target = entry.inputs[j]; break; }
        }
        if (!target || !target.range) return;
        var low = target.range[0], high = target.range[1], points = [], s;
        for (s = 0; s < SENSITIVITY_STEPS; s++) {
          var x = low + (high - low) * s / (SENSITIVITY_STEPS - 1), values = {}, key;
          for (key in baseValues) values[key] = baseValues[key];
          values[target.id] = x;
          try { points.push({ x: x, y: AppFactoryCalcFormula.evaluate(ast, values) }); } catch (pointError) { /* an out-of-domain point is left out, not plotted as NaN */ }
        }
        if (points.length < 2) return;
        var minX = points[0].x, maxX = points[0].x, minY = points[0].y, maxY = points[0].y, p;
        for (p = 1; p < points.length; p++) {
          minX = Math.min(minX, points[p].x); maxX = Math.max(maxX, points[p].x);
          minY = Math.min(minY, points[p].y); maxY = Math.max(maxY, points[p].y);
        }
        var left = 44, right = 10, top = 10, bottom = 22, width = 480, height = 200;
        var spanX = maxX - minX || 1, spanY = maxY - minY || 1;
        var px = function (x) { return left + (x - minX) / spanX * (width - left - right); };
        var py = function (y) { return height - bottom - (y - minY) / spanY * (height - top - bottom); };
        sensitivitySvg.appendChild(svgElement("line", { "class": "calc-axis", x1: left, x2: width - right, y1: height - bottom, y2: height - bottom }));
        sensitivitySvg.appendChild(svgElement("line", { "class": "calc-axis", x1: left, x2: left, y1: top, y2: height - bottom }));
        var d = "", q;
        for (q = 0; q < points.length; q++) d += (q === 0 ? "M" : "L") + px(points[q].x).toFixed(1) + "," + py(points[q].y).toFixed(1) + " ";
        sensitivitySvg.appendChild(svgElement("path", { "class": "calc-curve", d: d, fill: "none" }));
        sensitivitySvg.appendChild(svgElement("text", { "class": "calc-tick", x: left, y: height - bottom + 14, "text-anchor": "start" }, AppFactoryCalcFormula.format(minX, "fixed")));
        sensitivitySvg.appendChild(svgElement("text", { "class": "calc-tick", x: width - right, y: height - bottom + 14, "text-anchor": "end" }, AppFactoryCalcFormula.format(maxX, "fixed")));
        sensitivitySvg.appendChild(svgElement("text", { "class": "calc-tick", x: left - 4, y: height - bottom, "text-anchor": "end" }, AppFactoryCalcFormula.format(minY, "fixed")));
        sensitivitySvg.appendChild(svgElement("text", { "class": "calc-tick", x: left - 4, y: top + 8, "text-anchor": "end" }, AppFactoryCalcFormula.format(maxY, "fixed")));
      };
      var recompute = function () {
        try {
          var state = currentValues();
          if (state.status === STATUS_OUT_OF_RANGE) {
            if (output) output.textContent = RANGE_MESSAGE + AppFactoryCalcFormula.format(state.range[0], "fixed") + "–" + AppFactoryCalcFormula.format(state.range[1], "fixed");
            setThresholds(null);
            clearSensitivity();
            return;
          }
          if (state.status === STATUS_INCOMPLETE) {
            if (output) output.textContent = INPUT_MESSAGE;
            setThresholds(null);
            clearSensitivity();
            return;
          }
          var result;
          try {
            result = AppFactoryCalcFormula.evaluate(ast, state.values);
          } catch (evalError) {
            if (output) output.textContent = evalError.code === "CALCULATOR_FORMULA_DOMAIN" ? DOMAIN_MESSAGE : INVALID_MESSAGE;
            setThresholds(null);
            clearSensitivity();
            return;
          }
          if (output) output.textContent = AppFactoryCalcFormula.format(result, entry.output.format);
          setThresholds(result);
          drawSensitivity(state.values);
        } catch (guardError) {
          if (output) output.textContent = "—";
          if (warning) { warning.textContent = CALC_ERROR_MESSAGE + (guardError.code || guardError.message || String(guardError)); warning.hidden = false; }
        }
      };
      var selfCheck = function () {
        var mismatch = false, j;
        for (j = 0; j < entry.samples.length; j++) {
          var sample = entry.samples[j];
          try {
            var value = AppFactoryCalcFormula.evaluate(ast, sample.inputs), expected = sample.outputs[entry.output.id];
            var diff = Math.abs(value - expected), tolerance = 1e-9 * Math.max(1, Math.abs(expected));
            if (!(diff <= tolerance)) { mismatch = true; break; }
          } catch (sampleError) { mismatch = true; break; }
        }
        if (mismatch && warning) { warning.textContent = WARNING_TEXT; warning.hidden = false; }
      };

      var i;
      for (i = 0; i < entry.inputs.length; i++) {
        if (!controls[entry.inputs[i].id]) throw uiError("Missing control for " + entry.inputs[i].id);
      }
      for (i = 0; i < entry.inputs.length; i++) {
        var input = entry.inputs[i];
        controls[input.id].addEventListener(input.source === "collection" ? "change" : "input", recompute);
      }
      recompute();
      try { selfCheck(); } catch (checkError) {}
    } catch (setupError) {
      if (warning) { warning.textContent = WIRING_MESSAGE + (setupError.code || String(setupError)); warning.hidden = false; }
    }
  }

  function init(doc) {
    var island = doc.getElementById("calculator-data"), data = [];
    if (island) {
      try { data = JSON.parse(island.textContent) || []; } catch (parseIslandError) { data = []; }
    }
    var byId = {}, i;
    for (i = 0; i < data.length; i++) byId[data[i].calculator_id] = data[i];
    var sections = doc.querySelectorAll(".calc");
    for (i = 0; i < sections.length; i++) {
      try { wireCalculator(sections[i], byId[sections[i].getAttribute("data-calc")]); } catch (wireError) {}
    }
  }

  var globalScope = typeof window !== "undefined" ? window : globalThis;
  globalScope.AppFactoryCalc = {
    parse: AppFactoryCalcFormula.parse,
    evaluate: AppFactoryCalcFormula.evaluate,
    format: AppFactoryCalcFormula.format,
    init: init,
  };
  if (typeof document !== "undefined") {
    try { init(document); } catch (initError) {}
  }
})();
