(function () {
  "use strict";
  var island = document.getElementById("graph-data");
  var svg = document.getElementById("fact-graph");
  var side = document.getElementById("graph-side");
  if (!island || !svg || !side) return;
  var data;
  try { data = JSON.parse(island.textContent); } catch (error) { return; }
  var nodes = data.nodes || [];
  if (!nodes.length) return;

  var SVG_NS = "http://www.w3.org/2000/svg";
  var W = 960, H = 600, STEPS = 220, MAX_CUTOFF = 260, LABELLED_NODES = 60, LABEL_CHARS = 28;
  var MIN_ZOOM = 0.3, MAX_ZOOM = 12;
  var labelled = nodes.length <= LABELLED_NODES;
  var hint = side.firstElementChild;
  var calm = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  var byNode = {};

  function svgElement(name, attributes) {
    var element = document.createElementNS(SVG_NS, name);
    for (var key in attributes) element.setAttribute(key, attributes[key]);
    return element;
  }
  function htmlElement(name, text, className) {
    var element = document.createElement(name);
    if (text) element.textContent = text;
    if (className) element.className = className;
    return element;
  }

  nodes.forEach(function (n, i) {
    n.index = i;
    var angle = n.slot * 0.7 + i * 0.013;
    var radius = 120 + (n.slot % 4) * 80;
    n.x = W / 2 + Math.cos(angle) * radius;
    n.y = H / 2 + Math.sin(angle) * radius;
    n.vx = 0; n.vy = 0; n.links = [];
    byNode[n.id] = n;
  });
  var links = (data.edges || []).filter(function (e) {
    return byNode[e.source] && byNode[e.target];
  }).map(function (e) {
    var link = { e: e, s: byNode[e.source], t: byNode[e.target] };
    link.s.links.push(link);
    link.t.links.push(link);
    return link;
  });

  var edgeLayer = svgElement("g", { "class": "flinks" });
  var nodeLayer = svgElement("g", { "class": "fnodes" });
  svg.appendChild(edgeLayer);
  svg.appendChild(nodeLayer);
  links.forEach(function (l) {
    l.el = svgElement("line", { "class": "flink", "data-edge": l.e.id });
    edgeLayer.appendChild(l.el);
  });
  nodes.forEach(function (n) {
    var name = n.label + " — " + n.type_label;
    var g = svgElement("g", { "class": "fnode", tabindex: n.index ? "-1" : "0", role: "button", "aria-pressed": "false", "data-node": n.id, "aria-label": name });
    var radius = (labelled ? 8 : 4) + Math.min(6, Math.sqrt(n.degree));
    g.appendChild(svgElement("circle", {
      r: String(radius),
      fill: "var(--series-" + n.slot + ")",
      stroke: "var(--surface-1)",
      "stroke-width": "2"
    }));
    if (labelled) {
      var text = svgElement("text", { "class": "flabel", x: String(radius + 4), y: "4" });
      text.textContent = n.label.length > LABEL_CHARS ? n.label.slice(0, LABEL_CHARS - 1) + "…" : n.label;
      g.appendChild(text);
    }
    var title = svgElement("title", {});
    title.textContent = name;
    g.appendChild(title);
    n.el = g;
    nodeLayer.appendChild(g);
  });

  // Fruchterman–Reingold, O(n²) per frame, cooled over a fixed frame count.
  // Capping k and pulling weakly to the centre keeps disconnected pieces of
  // a small graph off the canvas border.
  var k = Math.min(110, Math.sqrt((W * H) / nodes.length)), gravity = k / 250;
  var cutoff = Math.min(MAX_CUTOFF, k * 4);
  var temperature = W / 8, step = 0;
  function tick() {
    var i, j, a, b, dx, dy, d, f;
    for (i = 0; i < nodes.length; i++) {
      a = nodes[i];
      a.vx = (W / 2 - a.x) * gravity;
      a.vy = (H / 2 - a.y) * gravity;
    }
    for (i = 0; i < nodes.length; i++) {
      a = nodes[i];
      for (j = i + 1; j < nodes.length; j++) {
        b = nodes[j]; dx = a.x - b.x; dy = a.y - b.y;
        d = Math.sqrt(dx * dx + dy * dy) || 0.01;
        if (d < cutoff) {
          f = (k * k) / d;
          a.vx += dx / d * f; a.vy += dy / d * f;
          b.vx -= dx / d * f; b.vy -= dy / d * f;
        }
      }
    }
    links.forEach(function (l) {
      dx = l.s.x - l.t.x; dy = l.s.y - l.t.y;
      d = Math.sqrt(dx * dx + dy * dy) || 0.01;
      f = (d * d) / k;
      l.s.vx -= dx / d * f; l.s.vy -= dy / d * f;
      l.t.vx += dx / d * f; l.t.vy += dy / d * f;
    });
    nodes.forEach(function (n) {
      var length = Math.sqrt(n.vx * n.vx + n.vy * n.vy) || 0.01;
      var move = Math.min(length, temperature);
      n.x = Math.min(W - 12, Math.max(12, n.x + n.vx / length * move));
      n.y = Math.min(H - 12, Math.max(12, n.y + n.vy / length * move));
    });
    temperature *= 0.97;
    step += 1;
    if (step >= STEPS || (!calm && step % 4 === 0)) draw();
    if (step < STEPS) window.requestAnimationFrame(tick);
  }

  // The viewBox always equals the canvas size in CSS pixels and zoom moves
  // positions only, so radii, rings and labels keep their pixel size.
  var canvas = { w: W, h: H, fit: 1, ox: 0, oy: 0 };
  var view = { x: 0, y: 0, zoom: 1 };
  function measure() {
    var box = svg.getBoundingClientRect();
    canvas.w = box.width - 2 * svg.clientLeft || W;
    canvas.h = box.height - 2 * svg.clientTop || H;
    canvas.fit = Math.min(canvas.w / W, canvas.h / H);
    canvas.ox = (canvas.w - W * canvas.fit) / 2;
    canvas.oy = (canvas.h - H * canvas.fit) / 2;
    svg.setAttribute("viewBox", "0 0 " + canvas.w + " " + canvas.h);
  }
  function scale() { return canvas.fit * view.zoom; }
  function screenX(x) { return canvas.ox + (x - view.x) * scale(); }
  function screenY(y) { return canvas.oy + (y - view.y) * scale(); }
  function pointer(event) {
    var box = svg.getBoundingClientRect();
    return { x: event.clientX - box.left - svg.clientLeft, y: event.clientY - box.top - svg.clientTop };
  }
  function draw() {
    links.forEach(function (l) {
      l.el.setAttribute("x1", screenX(l.s.x)); l.el.setAttribute("y1", screenY(l.s.y));
      l.el.setAttribute("x2", screenX(l.t.x)); l.el.setAttribute("y2", screenY(l.t.y));
    });
    nodes.forEach(function (n) {
      n.el.setAttribute("transform", "translate(" + screenX(n.x) + "," + screenY(n.y) + ")");
    });
  }
  svg.addEventListener("wheel", function (event) {
    if (!(event.ctrlKey || event.metaKey || svg.matches(":focus-within"))) return;
    event.preventDefault();
    var at = pointer(event);
    var layoutX = view.x + (at.x - canvas.ox) / scale();
    var layoutY = view.y + (at.y - canvas.oy) / scale();
    view.zoom = Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, view.zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1)));
    view.x = layoutX - (at.x - canvas.ox) / scale();
    view.y = layoutY - (at.y - canvas.oy) / scale();
    draw();
  }, { passive: false });
  var drag = null;
  svg.addEventListener("pointerdown", function (event) {
    if (event.target.closest(".fnode")) return;
    drag = { x: event.clientX, y: event.clientY, vx: view.x, vy: view.y };
    svg.classList.add("panning");
  });
  window.addEventListener("pointermove", function (event) {
    if (!drag) return;
    view.x = drag.vx - (event.clientX - drag.x) / scale();
    view.y = drag.vy - (event.clientY - drag.y) / scale();
    draw();
  });
  window.addEventListener("pointerup", function () {
    drag = null;
    svg.classList.remove("panning");
  });
  window.addEventListener("resize", function () { measure(); draw(); });

  // One tab stop for the whole graph: arrow keys move it between nodes in
  // island order, so a 1 500-node canvas does not trap the Tab key.
  var current = nodes[0];
  function rove(node) {
    if (!node || node === current) return;
    current.el.setAttribute("tabindex", "-1");
    node.el.setAttribute("tabindex", "0");
    current = node;
  }
  nodeLayer.addEventListener("focusin", function (event) {
    rove(byNode[event.target.getAttribute("data-node")]);
  });
  nodeLayer.addEventListener("keydown", function (event) {
    var from = byNode[event.target.getAttribute("data-node")];
    if (!from) return;
    var moves = { ArrowRight: from.index + 1, ArrowLeft: from.index - 1, Home: 0, End: nodes.length - 1 };
    if (!(event.key in moves)) return;
    event.preventDefault();
    var target = nodes[(moves[event.key] + nodes.length) % nodes.length];
    rove(target);
    target.el.focus();
  });

  function citation(ref) {
    if (ref === null || ref === undefined) return htmlElement("span", "нет ссылки", "missing");
    var cite = htmlElement("a", "[" + ref + "]", "cite");
    cite.href = "#ref-" + ref;
    return cite;
  }
  function sideList(entries) {
    var list = htmlElement("ul", "", "side-links");
    entries.forEach(function (entry) {
      var item = htmlElement("li", entry.text + " ");
      item.appendChild(citation(entry.ref));
      list.appendChild(item);
    });
    return list;
  }
  function renderSide(node) {
    while (side.firstChild) side.removeChild(side.firstChild);
    if (!node) { side.appendChild(hint); return; }
    side.appendChild(htmlElement("h3", node.label));
    side.appendChild(htmlElement("p", node.type_label + " · связей на графе: " + node.links.length, "meta"));
    side.appendChild(sideList(node.links.map(function (l) {
      var outgoing = l.s === node;
      return { text: (outgoing ? "→ " : "← ") + l.e.label + ": " + (outgoing ? l.t.label : l.s.label), ref: l.e.ref };
    })));
    var observed = (data.observations || {})[node.id] || [];
    if (!observed.length) return;
    side.appendChild(htmlElement("h4", "Наблюдения"));
    side.appendChild(sideList(observed.map(function (o) {
      var value = o.value_text + (o.unit ? " " + o.unit : "");
      return { text: o.type_label + ": " + value + (o.condition_text ? " (" + o.condition_text + ")" : ""), ref: o.ref };
    })));
    var more = (data.observations_more || {})[node.id];
    if (more) side.appendChild(htmlElement("p", "Ещё " + more + " — в таблице наблюдений.", "meta"));
  }
  function update(focusId, visibleEdges) {
    var node = byNode[focusId] || null;
    var near = {};
    if (node) {
      near[node.id] = true;
      node.links.forEach(function (l) { near[l.s.id] = true; near[l.t.id] = true; });
    }
    var filtering = links.some(function (l) { return !visibleEdges[l.e.id]; });
    links.forEach(function (l) {
      l.el.classList.toggle("lit", Boolean(node) && (l.s === node || l.t === node));
      l.el.classList.toggle("hidden-by-filter", !visibleEdges[l.e.id]);
    });
    nodes.forEach(function (n) {
      var dim = node ? !near[n.id] : filtering && !n.links.some(function (l) { return visibleEdges[l.e.id]; });
      n.el.classList.toggle("dim", dim);
    });
    renderSide(node);
  }

  measure();
  draw();
  window.requestAnimationFrame(tick);
  window.__knowledgeGraph = { update: update };
})();
