from node_support import CALC_FORMULA_JS, CALC_JS, requires_node, run_node

PAYLOAD = "<img src=x onerror=alert(1)>"
FAKE_DOM = """
const vm = require('node:vm');
const fs = require('node:fs');
const innerHtmlWrites = [];
const context = {
  eval: function () { throw new Error('eval is blocked in this harness'); },
  Function: function () { throw new Error('Function is blocked in this harness'); },
};
vm.createContext(context);
vm.runInContext(fs.readFileSync(process.argv[2], 'utf8'), context);
vm.runInContext(fs.readFileSync(process.argv[3], 'utf8'), context);

function byAttr(list, selector) {
  var match = /^\\[([a-zA-Z-]+)\\]$/.exec(selector);
  if (!match) return [];
  return list.filter(function (el) { return el._attrs[match[1]] !== undefined; });
}
function makeEl(attrs, children) {
  var el = {
    _attrs: attrs || {},
    textContent: '',
    hidden: true,
    value: (attrs && attrs.value) || '',
    selectedIndex: 0,
    getAttribute: function (name) {
      return this._attrs[name] !== undefined ? this._attrs[name] : null;
    },
    setAttribute: function (name, value) { this._attrs[name] = value; },
    removeAttribute: function (name) { delete this._attrs[name]; },
    addEventListener: function () {},
    querySelector: function (selector) {
      var found = byAttr(children || [], selector);
      return found.length ? found[0] : null;
    },
    querySelectorAll: function (selector) { return byAttr(children || [], selector); },
  };
  Object.defineProperty(el, 'innerHTML', {
    get: function () { return ''; },
    set: function (value) { innerHtmlWrites.push(value); },
  });
  return el;
}

var warning = makeEl({});
var outputEl = makeEl({ 'data-output': 'z' });
var sourceEl = makeEl({ 'data-prov-source': '' });
var refEl = makeEl({ 'data-prov-ref': '' });
var quoteEl = makeEl({ 'data-prov-quote': '' });
var elements = [
  makeEl({ 'data-input': 'ift' }),
  makeEl({ 'data-input': 'x', value: '5' }),
  makeEl({ 'data-prov': 'ift' }, [sourceEl, refEl, quoteEl]),
  outputEl,
];
var section = {
  getAttribute: function (name) { return name === 'data-calc' ? 'test_calc' : null; },
  querySelector: function (selector) {
    if (selector === '.calc-warning') return warning;
    var found = byAttr(elements, selector);
    return found.length ? found[0] : null;
  },
  querySelectorAll: function (selector) { return byAttr(elements, selector); },
};
var island = makeEl({});
island.textContent = JSON.stringify(JSON.parse(process.argv[4]));
var doc = {
  getElementById: function (id) { return id === 'calculator-data' ? island : null; },
  querySelectorAll: function (selector) { return selector === '.calc' ? [section] : []; },
};

context.AppFactoryCalc.init(doc);
process.stdout.write(JSON.stringify({
  outputText: outputEl.textContent,
  sourceText: sourceEl.textContent,
  quoteText: quoteEl.textContent,
  refHref: refEl.getAttribute('href'),
  innerHtmlWrites: innerHtmlWrites,
  warningHidden: warning.hidden,
  warningText: warning.textContent,
  evalBlocked: vm.runInContext("(function () { try { eval('1'); return false; } catch (e) { return true; } })()", context),
}));
"""


def island(formula="x + ift", output=None, rows=None):
    return [
        {
            "calculator_id": "test_calc",
            "formula": formula,
            "inputs": [
                {
                    "id": "ift",
                    "source": "collection",
                    "rows": (
                        rows
                        if rows is not None
                        else [
                            {
                                "value": 10,
                                "source_label": PAYLOAD,
                                "ref_number": 1,
                                "quote": PAYLOAD,
                            }
                        ]
                    ),
                },
                {"id": "x", "source": "user", "range": [0, 10], "default": 5},
            ],
            "thresholds": [],
            "samples": [],
            **({"output": output} if output is not None else {}),
        }
    ]


def run_calc(tmp_path, data):
    import json

    return run_node(tmp_path, FAKE_DOM, CALC_FORMULA_JS, CALC_JS, json.dumps(data))


@requires_node
def test_calc_js_writes_labels_as_text_and_computes_without_eval(tmp_path):
    from app.rendering.knowledge_calculators import calc_number

    result = run_calc(tmp_path, island(output={"id": "z", "format": "fixed"}))

    assert result["evalBlocked"] is True
    assert result["outputText"] == calc_number(15, "fixed")
    assert result["sourceText"] == PAYLOAD and result["quoteText"] == PAYLOAD
    assert result["refHref"] == "#ref-1"
    assert result["innerHtmlWrites"] == []
    assert result["warningHidden"] is True


@requires_node
def test_calc_js_recompute_guard_reports_the_error_instead_of_swallowing_it(
    tmp_path,
):
    # entry.output is missing: entry.output.format throws inside the
    # formula-succeeded branch, past the FormulaError-only inner catch.
    result = run_calc(tmp_path, island())

    assert result["outputText"] == "—"
    assert result["warningHidden"] is False
    assert result["warningText"].startswith("Ошибка вычисления: ")
