import importlib.util
import json
import sys
from pathlib import Path

from node_support import CALC_FORMULA_JS, requires_node, run_node
from reader_support import KNOWLEDGE, fixture_json

PYTHON_FORMULA = (
    Path(__file__).resolve().parents[4]
    / "mcp"
    / "domain-research"
    / "server"
    / "app"
    / "calculators"
    / "formula.py"
)
HARNESS = """
const vm = require('node:vm');
const src = require('node:fs').readFileSync(process.argv[2], 'utf8');
const cases = JSON.parse(require('node:fs').readFileSync(process.argv[3], 'utf8'));
const context = {};
vm.createContext(context);
vm.runInContext(src, context);
const out = cases.map(c => { try { return {value: context.AppFactoryCalcFormula.evaluate(context.AppFactoryCalcFormula.parse(c.formula), c.values)}; } catch (e) { return {error: e.code || String(e)}; } });
process.stdout.write(JSON.stringify(out));
"""
FORMAT_HARNESS = """
const vm = require('node:vm');
const src = require('node:fs').readFileSync(process.argv[2], 'utf8');
const cases = JSON.parse(require('node:fs').readFileSync(process.argv[3], 'utf8'));
const context = {};
vm.createContext(context);
vm.runInContext(src, context);
const out = cases.map(c => context.AppFactoryCalcFormula.format(c.value, c.format));
process.stdout.write(JSON.stringify(out));
"""


def load_python_formula():
    spec = importlib.util.spec_from_file_location("domain_formula", PYTHON_FORMULA)
    module = importlib.util.module_from_spec(spec)
    # dataclass resolves the module by name while the class body runs.
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


formula_py = load_python_formula()


def python_outcome(case):
    try:
        formula = formula_py.parse_formula(case["formula"])
        return {"value": formula_py.evaluate(formula, case["values"])}
    except formula_py.FormulaError as error:
        return {"error": error.code}


def js_outcomes(cases, tmp_path):
    data = tmp_path / "cases.json"
    data.write_text(json.dumps(cases), encoding="utf-8")
    return run_node(tmp_path, HARNESS, CALC_FORMULA_JS, data)


def assert_js_matches_python(cases, tmp_path):
    for result, case in zip(js_outcomes(cases, tmp_path), cases, strict=True):
        expected = python_outcome(case)
        label = case["formula"][:60]
        if "error" in expected:
            assert result == expected, label
        else:
            assert "value" in result, (label, result)
            tolerance = 1e-9 * max(1.0, abs(expected["value"]))
            assert abs(result["value"] - expected["value"]) <= tolerance, label


def rejects(case):
    return "error" in python_outcome(case)


def case(formula, values=None):
    return {"formula": formula, "values": values or {}}


@requires_node
def test_js_evaluator_reproduces_bundle_samples(tmp_path):
    bundle = fixture_json(KNOWLEDGE / "calculator-capillary.json")
    cases = [
        case(bundle["spec"]["formula"], s["inputs"])
        for s in bundle["dataset"]["samples"]
    ]
    results = js_outcomes(cases, tmp_path)
    for result, sample in zip(results, bundle["dataset"]["samples"], strict=True):
        assert abs(result["value"] - sample["outputs"]["nc"]) <= 1e-9 * max(
            1.0, abs(sample["outputs"]["nc"])
        )
    assert_js_matches_python(cases, tmp_path)


@requires_node
def test_js_evaluator_matches_python_grammar_corner_cases(tmp_path):
    cases = [
        case("2 ^ 3 ^ 2"),
        case("-2 ^ 2"),
        case("(-8) ^ 0.5"),
        case("interp(2, 1, 10, 3, 30)"),
        case("min(a, b, 3) + max(1, a) - abs(-2)", {"a": 5, "b": 4}),
        case("1 / x", {"x": 0}),
        case("interp(x, 1, 10, 3, 30)", {"x": 3.5}),
        case("a b"),
        case("1 +"),
        case("log(x)", {"x": 0}),
        case("exp(x)", {"x": 1000}),
        case("x", {}),
        case("1e400"),
    ]
    assert {rejects(c) for c in cases} == {True, False}
    assert_js_matches_python(cases, tmp_path)


@requires_node
def test_js_tokenizer_rejects_the_same_unicode_whitespace_and_digits_as_python(
    tmp_path,
):
    cases = [
        case("1\x1c+1"),
        case("1\x85+1"),
        case("٣+1"),
        case("1﻿+1"),
        case("1 +1"),
        case("1\t+\r\n1"),
    ]
    assert {rejects(c) for c in cases} == {True, False}
    assert_js_matches_python(cases, tmp_path)


@requires_node
def test_js_enforces_the_same_token_length_and_depth_limits_as_python(tmp_path):
    tokens, length, depth = (
        formula_py.MAX_TOKENS,
        formula_py.MAX_LENGTH,
        formula_py.MAX_DEPTH,
    )
    limits = {
        "tokens": [
            case("+".join(["1"] * (tokens // 2))),
            case("+".join(["1"] * (tokens // 2 + 1))),
        ],
        "length": [case("1" + " " * (length - 1)), case("1" + " " * length)],
        "depth": [case("(" * d + "1" + ")" * d) for d in (depth - 1, depth, depth + 1)],
    }
    for name, cases in limits.items():
        assert {rejects(c) for c in cases} == {True, False}, name
        assert_js_matches_python(cases, tmp_path)


@requires_node
def test_js_accepts_exactly_the_python_function_table(tmp_path):
    cases = [case("foo(1)")]
    for name, (low, high) in formula_py.FUNCTIONS.items():
        for count in (max(low - 1, 0), low, high, high + 1):
            cases.append(case(f"{name}({', '.join(['2'] * count)})"))
    assert {rejects(c) for c in cases} == {True, False}
    assert_js_matches_python(cases, tmp_path)


@requires_node
def test_js_format_matches_the_python_calc_number_filter(tmp_path):
    from app.rendering.knowledge_calculators import calc_number

    cases = [
        {"value": 7.999999999999999e-05, "format": "scientific"},
        {"value": 0.1234567, "format": "fixed"},
        {"value": 12345.678, "format": "fixed"},
        {"value": -1234.5, "format": "fixed"},
        {"value": 9999.5, "format": "fixed"},
        {"value": 0, "format": "fixed"},
        {"value": -0.0, "format": "fixed"},
        {"value": 123.45, "format": "scientific"},
    ]
    data = tmp_path / "format-cases.json"
    data.write_text(json.dumps(cases), encoding="utf-8")
    results = run_node(tmp_path, FORMAT_HARNESS, CALC_FORMULA_JS, data)
    for result, item in zip(results, cases, strict=True):
        assert result == calc_number(item["value"], item["format"])
