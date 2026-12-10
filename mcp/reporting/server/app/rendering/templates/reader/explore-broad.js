(function () {
  "use strict";
  var root = document.querySelector("[data-explore]");
  if (!root) return;
  var records = Array.prototype.slice.call(root.querySelectorAll("[data-record]"));
  var byId = {};
  var focus = null;
  var showExcluded = false;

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
    record._decision = record.getAttribute("data-decision");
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
  function passesFacets(record, filters) {
    for (var key in filters) {
      var filter = filters[key];
      if (filter.scope !== record._set && filter.scope !== "all") continue;
      var own = record._facets[key] || [];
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
  function excludedHidden(record) {
    return record._decision === "exclude" && !showExcluded;
  }
  function apply() {
    var filters = activeFilters();
    var query = search();
    var own = {};
    records.forEach(function (record) {
      own[record.id] = passesFacets(record, filters) && !excludedHidden(record);
    });
    var counts = {};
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
    syncMirrors();
    updateGroups();
  }
  function syncMirrors() {
    root.querySelectorAll("[data-mirror]").forEach(function (row) {
      var record = byId[row.getAttribute("data-mirror")];
      row.hidden = !record || record.hidden;
    });
  }
  function updateGroups() {
    root.querySelectorAll("[data-group='technology']").forEach(function (group) {
      var techId = group.getAttribute("data-tech");
      var count = Array.prototype.filter.call(
        group.querySelectorAll('[data-record][data-set="event"]'),
        function (record) { return !record.hidden; }
      ).length;
      root.querySelectorAll('[data-group-count="' + techId + '"]').forEach(function (span) {
        span.textContent = String(count);
      });
    });
  }
  function updateCharts() {
    root.querySelectorAll("[data-chart]").forEach(function (chart) {
      var set = chart.getAttribute("data-set");
      var facet = chart.getAttribute("data-facet");
      var bars = chart.querySelectorAll("[data-bar]");
      var values = [];
      var top = 0;
      bars.forEach(function (bar) {
        var value = bar.getAttribute("data-bar");
        var count = records.filter(function (record) {
          return record._set === set && !record.hidden && (record._facets[facet] || []).indexOf(value) !== -1;
        }).length;
        values.push(count);
        top = Math.max(top, count);
      });
      bars.forEach(function (bar, index) {
        bar.querySelector("[data-bar-count]").textContent = String(values[index]);
        bar.style.setProperty("--share", top ? values[index] / top : 0);
        var input = root.querySelector('input[data-facet="' + facet + '"][value="' + CSS.escape(bar.getAttribute("data-bar")) + '"]');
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
    if (event.target.matches("[data-show-excluded]")) {
      showExcluded = event.target.checked;
      apply();
    }
  });
  root.addEventListener("input", function (event) {
    if (event.target.matches("[data-search]")) apply();
  });
  root.addEventListener("click", function (event) {
    var cell = event.target.closest("[data-cell]");
    if (cell) {
      var pairs = [];
      try { pairs = JSON.parse(cell.getAttribute("data-facets")); } catch (error) { pairs = []; }
      pairs.forEach(function (pair) {
        var input = root.querySelector('input[data-facet="' + pair.facet + '"][value="' + CSS.escape(pair.value) + '"]');
        if (input) input.checked = true;
      });
      apply();
      return;
    }
    var toggle = event.target.closest("[data-view-toggle]");
    if (toggle) {
      var table = toggle.getAttribute("data-view-toggle") === "table";
      root.querySelector("[data-events-cards]").hidden = table;
      root.querySelector("[data-events-table]").hidden = !table;
      root.querySelectorAll("[data-view-toggle]").forEach(function (button) {
        button.setAttribute("aria-pressed", String(button === toggle));
      });
      return;
    }
    if (event.target.closest("[data-expand-all]") || event.target.closest("[data-collapse-all]")) {
      var open = Boolean(event.target.closest("[data-expand-all]"));
      root.querySelectorAll("[data-groups] details").forEach(function (group) { group.open = open; });
      return;
    }
    var header = event.target.closest("th[data-sort]");
    if (header) { sortTable(header); return; }
    var bar = event.target.closest("[data-bar]");
    if (bar) {
      var chart = bar.closest("[data-chart]");
      var input = root.querySelector('input[data-facet="' + chart.getAttribute("data-facet") + '"][value="' + CSS.escape(bar.getAttribute("data-bar")) + '"]');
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
  function sortTable(header) {
    var table = header.closest("table");
    var index = Array.prototype.indexOf.call(header.parentNode.children, header);
    var numeric = header.getAttribute("data-sort") === "number";
    var ascending = header.getAttribute("aria-sort") !== "ascending";
    var rows = Array.prototype.slice.call(table.tBodies[0].rows);
    rows.sort(function (a, b) {
      var x = a.cells[index].textContent.trim();
      var y = b.cells[index].textContent.trim();
      var result = numeric ? Number(x) - Number(y) : x.localeCompare(y, "ru");
      return ascending ? result : -result;
    });
    rows.forEach(function (row) { table.tBodies[0].appendChild(row); });
    table.querySelectorAll("th[data-sort]").forEach(function (cell) { cell.removeAttribute("aria-sort"); });
    header.setAttribute("aria-sort", ascending ? "ascending" : "descending");
  }
  function reset() {
    root.querySelectorAll("input[data-facet]").forEach(function (input) { input.checked = false; });
    var input = root.querySelector("[data-search]");
    if (input) input.value = "";
    focus = null;
    apply();
  }
  root.classList.add("is-interactive");
  apply();
})();
