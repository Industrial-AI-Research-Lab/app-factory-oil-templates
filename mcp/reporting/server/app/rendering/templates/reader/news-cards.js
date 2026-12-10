(function () {
  "use strict";
  var root = document.querySelector("[data-explore]");
  if (!root) return;
  var groups = root.querySelectorAll("[data-group='domain']");

  function countVisible() {
    groups.forEach(function (group) {
      var counter = group.querySelector("[data-domain-count]");
      if (!counter) return;
      var visible = Array.prototype.filter.call(
        group.querySelectorAll("[data-record]"),
        function (record) { return !record.hidden; }
      ).length;
      counter.textContent = String(visible);
    });
  }
  // The filter script re-filters by toggling `hidden` on records; watching that
  // attribute keeps the counters right without hooking into its handlers.
  new MutationObserver(countVisible).observe(root, {
    attributes: true,
    attributeFilter: ["hidden"],
    subtree: true
  });
  countVisible();
})();
