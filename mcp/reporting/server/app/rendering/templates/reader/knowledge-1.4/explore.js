(function () {
  "use strict";
  var root = document.querySelector("[data-explore]");
  if (!root) return;
  var records = Array.prototype.slice.call(root.querySelectorAll("[data-record]"));
  var byId = {};
  var focus = null;

  function parse(element, name) {
    var raw = element.getAttribute(name);
    if (!raw) return [];
    try { return JSON.parse(raw); } catch (error) { return []; }
  }
  records.forEach(function (record) {
    record._set = record.getAttribute("data-set");
    record._facets = {};
    Array.prototype.forEach.call(record.attributes, function (attribute) {
      if (attribute.name.indexOf("data-f-") === 0) {
        record._facets[attribute.name.slice(7)] = parse(record, attribute.name);
      }
    });
    record._links = parse(record, "data-links");
    record._nodes = record.hasAttribute("data-nodes") ? parse(record, "data-nodes") : null;
    record._text = record.textContent.toLowerCase();
    byId[record.id] = record;
  });

  function activeFilters() {
    var filters = {};
    root.querySelectorAll("input[data-facet]:checked").forEach(function (input) {
      var key = input.getAttribute("data-facet");
      if (!filters[key]) filters[key] = { scope: input.getAttribute("data-scope"), values: [] };
      filters[key].values.push(input.value);
    });
    return filters;
  }
  function search() {
    var input = root.querySelector("[data-search]");
    return input ? input.value.trim().toLowerCase() : "";
  }
  // A facet only narrows records that carry it: an observation-type filter
  // must not hide answers or query rows, which have no observation type.
  function passesFacets(record, filters) {
    for (var key in filters) {
      var filter = filters[key];
      if (filter.scope !== record._set && filter.scope !== "all") continue;
      if (!(key in record._facets)) continue;
      var own = record._facets[key];
      if (!filter.values.some(function (value) { return own.indexOf(value) !== -1; })) return false;
    }
    return true;
  }
  function passesText(record, query) {
    if (query && record._text.indexOf(query) === -1) return false;
    return !(focus && record._nodes && record._nodes.indexOf(focus) === -1);
  }
  function scopedTo(filters, set) {
    for (var key in filters) if (filters[key].scope === set) return true;
    return false;
  }
  function apply() {
    var filters = activeFilters();
    var query = search();
    var own = {};
    records.forEach(function (record) { own[record.id] = passesFacets(record, filters); });
    var counts = {};
    var visibleEdges = {};
    records.forEach(function (record) {
      var visible = own[record.id] && passesText(record, query);
      var linkedSets = {};
      record._links.forEach(function (id) { if (byId[id]) linkedSets[byId[id]._set] = true; });
      Object.keys(linkedSets).forEach(function (set) {
        if (visible && set !== record._set && scopedTo(filters, set)) {
          visible = record._links.some(function (id) { return byId[id] && byId[id]._set === set && own[id]; });
        }
      });
      record.hidden = !visible;
      counts[record._set] = (counts[record._set] || 0) + (visible ? 1 : 0);
      if (visible && record._set === "relation") visibleEdges[record.getAttribute("data-edge")] = true;
    });
    root.querySelectorAll("[data-count]").forEach(function (element) {
      element.textContent = String(counts[element.getAttribute("data-count")] || 0);
    });
    root.querySelectorAll("[data-empty]").forEach(function (element) {
      element.hidden = (counts[element.getAttribute("data-empty")] || 0) > 0;
    });
    updateCharts();
    updateSummary(filters, query);
    root.querySelectorAll("[data-node]").forEach(function (node) {
      node.setAttribute("aria-pressed", String(node.getAttribute("data-node") === focus));
    });
    root.querySelectorAll(".dot[data-observation]").forEach(function (dot) {
      var row = byId["obs-" + dot.getAttribute("data-observation")];
      dot.classList.toggle("dim", Boolean(row && row.hidden));
    });
    if (graph) graph.update(focus, visibleEdges);
  }
  function facetInput(facet, value) {
    return root.querySelector('input[data-facet="' + facet + '"][value="' + CSS.escape(value) + '"]');
  }
  function updateCharts() {
    root.querySelectorAll("[data-chart]").forEach(function (chart) {
      var set = chart.getAttribute("data-set");
      var facet = chart.getAttribute("data-facet");
      if (!facet) return;
      var bars = chart.querySelectorAll("[data-bar]");
      var values = [];
      var top = 0;
      if (set) {
        bars.forEach(function (bar) {
          var value = bar.getAttribute("data-bar");
          var count = records.filter(function (record) {
            return record._set === set && !record.hidden && (record._facets[facet] || []).indexOf(value) !== -1;
          }).length;
          values.push(count);
          top = Math.max(top, count);
        });
      }
      bars.forEach(function (bar, index) {
        var counter = bar.querySelector("[data-bar-count]");
        if (set && counter) {
          counter.textContent = String(values[index]);
          bar.style.setProperty("--share", top ? values[index] / top : 0);
        }
        var input = facetInput(facet, bar.getAttribute("data-bar"));
        bar.setAttribute("aria-pressed", String(Boolean(input && input.checked)));
      });
    });
  }
  function updateSummary(filters, query) {
    var summary = root.querySelector("[data-active-summary]");
    if (!summary) return;
    var parts = [];
    Object.keys(filters).forEach(function (key) {
      var group = root.querySelector('[data-facet-group="' + key + '"]');
      parts.push((group ? group.getAttribute("data-label") : key) + ": " + filters[key].values.length);
    });
    if (query) parts.push("поиск: «" + query + "»");
    if (focus) parts.push("выделен узел графа");
    summary.textContent = parts.length ? "Активные фильтры — " + parts.join("; ") : "Фильтры не заданы";
  }

  root.addEventListener("change", function (event) {
    if (event.target.matches("input[data-facet]")) apply();
  });
  root.addEventListener("input", function (event) {
    if (event.target.matches("[data-search]")) apply();
  });
  root.addEventListener("click", function (event) {
    var bar = event.target.closest("[data-bar]");
    if (bar) {
      var input = facetInput(bar.closest("[data-chart]").getAttribute("data-facet"), bar.getAttribute("data-bar"));
      if (input) { input.checked = !input.checked; apply(); }
      return;
    }
    var node = event.target.closest("[data-node]");
    if (node) { toggleFocus(node); return; }
    if (event.target.closest("[data-reset]")) reset();
  });
  root.addEventListener("keydown", function (event) {
    var node = event.target.closest && event.target.closest("[data-node]");
    if (node && (event.key === "Enter" || event.key === " ")) {
      event.preventDefault();
      toggleFocus(node);
    }
  });
  function toggleFocus(node) {
    var id = node.getAttribute("data-node");
    focus = focus === id ? null : id;
    apply();
  }
  function reset() {
    root.querySelectorAll("input[data-facet]").forEach(function (input) { input.checked = false; });
    var input = root.querySelector("[data-search]");
    if (input) input.value = "";
    focus = null;
    apply();
  }
  // Set by graph.js, which the page runs first: apply() hands it the focused
  // node id and the ids of visible relation rows.
  var graph = window.__knowledgeGraph || null;
  root.classList.add("is-interactive");
  apply();
})();
