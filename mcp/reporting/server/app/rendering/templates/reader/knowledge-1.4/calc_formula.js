(function () {
  "use strict";
  var MAX_LENGTH = 2000, MAX_DEPTH = 32, MAX_TOKENS = 400;
  var FUNCTIONS = { min: [2, 8], max: [2, 8], abs: [1, 1], log: [1, 1], exp: [1, 1], sqrt: [1, 1], interp: [5, 5] };
  // ASCII-only classes matched against the Python tokenizer's, so neither side's Unicode \s/\d quirks (BOM, Arabic-Indic digits) cause a divergence.
  var TOKEN = /^[ \t\r\n]*(?:([0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)|([A-Za-z_][A-Za-z0-9_]*)|([-+*/^(),]))/;

  function invalidError(message) { var e = new Error(message); e.code = "CALCULATOR_FORMULA_INVALID"; return e; }
  function domainError(message) { var e = new Error(message); e.code = "CALCULATOR_FORMULA_DOMAIN"; return e; }
  function blank(text) { return !/[^ \t\r\n]/.test(text); }
  function has(object, key) { return Object.prototype.hasOwnProperty.call(object, key); }

  // Anchored on the slice rather than a sticky regex, so this stays ES5 (no
  // "y" flag) like the rest of the reader's inlined scripts.
  function tokenize(text) {
    var tokens = [], position = 0;
    while (position < text.length) {
      var rest = text.slice(position);
      if (blank(rest)) break;
      var match = TOKEN.exec(rest);
      if (!match) throw invalidError("Unexpected character at " + position);
      if (match[1] !== undefined) {
        var value = parseFloat(match[1]);
        if (!isFinite(value)) throw invalidError("Number literal is out of range");
        tokens.push(["num", value]);
      } else if (match[2] !== undefined) {
        tokens.push(["name", match[2]]);
      } else {
        tokens.push(["op", match[3]]);
      }
      if (tokens.length > MAX_TOKENS) throw invalidError("Formula has more than " + MAX_TOKENS + " tokens");
      position += match[0].length;
    }
    tokens.push(["end", null]);
    return tokens;
  }

  function Parser(tokens) { this.tokens = tokens; this.index = 0; this.depth = 0; }
  Parser.prototype.peek = function () { return this.tokens[this.index]; };
  Parser.prototype.isOp = function (value) {
    var token = this.peek();
    return token[0] === "op" && token[1] === value;
  };
  Parser.prototype.take = function (kind, value) {
    var token = this.peek();
    if (token[0] !== kind || (value !== undefined && token[1] !== value)) throw invalidError("Unexpected token " + token[1]);
    this.index += 1;
    return token[1];
  };
  Parser.prototype.expression = function () {
    var node = this.term();
    while (this.isOp("+") || this.isOp("-")) node = ["bin", this.take("op"), node, this.term()];
    return node;
  };
  Parser.prototype.term = function () {
    var node = this.unary();
    while (this.isOp("*") || this.isOp("/")) node = ["bin", this.take("op"), node, this.unary()];
    return node;
  };
  // Unary minus recurses into itself (so "- - x" parses) before falling
  // through to power(), which is why "-2 ^ 2" binds as -(2 ^ 2), not (-2) ^ 2.
  Parser.prototype.unary = function () {
    if (this.isOp("-")) { this.take("op"); return ["neg", this.unary()]; }
    return this.power();
  };
  // power()'s exponent calls unary() (not atom()): that recursion is what
  // makes "^" right-associative, so "2 ^ 3 ^ 2" is 2 ^ (3 ^ 2) = 512.
  Parser.prototype.power = function () {
    var node = this.atom();
    if (this.isOp("^")) { this.take("op"); return ["bin", "^", node, this.unary()]; }
    return node;
  };
  Parser.prototype.atom = function () {
    this.depth += 1;
    if (this.depth > MAX_DEPTH) throw invalidError("Formula is nested too deeply");
    try {
      var token = this.peek(), kind = token[0], value = token[1];
      if (kind === "num") { this.take("num"); return ["num", value]; }
      if (kind === "name") {
        this.take("name");
        return this.isOp("(") ? this.call(value) : ["var", value];
      }
      if (kind === "op" && value === "(") {
        this.take("op", "(");
        var node = this.expression();
        this.take("op", ")");
        return node;
      }
      throw invalidError("Unexpected token " + value);
    } finally {
      this.depth -= 1;
    }
  };
  Parser.prototype.call = function (name) {
    if (!has(FUNCTIONS, name)) throw invalidError("Unknown function " + name);
    this.take("op", "(");
    var args = [this.expression()];
    while (this.isOp(",")) { this.take("op"); args.push(this.expression()); }
    this.take("op", ")");
    var arity = FUNCTIONS[name];
    if (args.length < arity[0] || args.length > arity[1]) throw invalidError(name + " takes a different number of arguments");
    return ["call", name, args];
  };

  function parse(text) {
    if (typeof text !== "string" || blank(text)) throw invalidError("Formula must be a non-empty string");
    if (text.length > MAX_LENGTH) throw invalidError("Formula is longer than " + MAX_LENGTH + " characters");
    var parser = new Parser(tokenize(text));
    var node = parser.expression();
    parser.take("end");
    return node;
  }

  function isFiniteNumber(value) { return typeof value === "number" && isFinite(value); }
  function finite(value) { if (!isFiniteNumber(value)) throw domainError("Result is not finite"); return value; }
  function numberOf(value, what) { if (!isFiniteNumber(value)) throw domainError(what + " is not a finite number"); return value; }
  function interp(x, x0, y0, x1, y1) {
    if (x0 === x1 || !(Math.min(x0, x1) <= x && x <= Math.max(x0, x1))) throw domainError("interp is defined only inside the observed range");
    return y0 + (y1 - y0) * (x - x0) / (x1 - x0);
  }
  function applyBuiltin(name, args) {
    if (name === "min") return Math.min.apply(null, args);
    if (name === "max") return Math.max.apply(null, args);
    if (name === "abs") return Math.abs(args[0]);
    if (name === "log") { if (args[0] <= 0) throw domainError("log requires a positive argument"); return Math.log(args[0]); }
    if (name === "exp") { var e = Math.exp(args[0]); if (!isFinite(e)) throw domainError("exp overflowed"); return e; }
    if (name === "sqrt") { if (args[0] < 0) throw domainError("sqrt requires a non-negative argument"); return Math.sqrt(args[0]); }
    return interp(args[0], args[1], args[2], args[3], args[4]);
  }
  function evaluateNode(node, values) {
    var kind = node[0];
    if (kind === "num") return node[1];
    if (kind === "var") {
      if (!has(values, node[1])) throw domainError("No value for " + node[1]);
      return numberOf(values[node[1]], node[1]);
    }
    if (kind === "neg") return finite(-evaluateNode(node[1], values));
    if (kind === "call") {
      var args = [];
      for (var i = 0; i < node[2].length; i++) args.push(evaluateNode(node[2][i], values));
      return finite(applyBuiltin(node[1], args));
    }
    var op = node[1], a = evaluateNode(node[2], values), b = evaluateNode(node[3], values);
    if (op === "+") return finite(a + b);
    if (op === "-") return finite(a - b);
    if (op === "*") return finite(a * b);
    if (op === "/") { if (b === 0) throw domainError("Division by zero"); return finite(a / b); }
    // Math.pow(-8, 0.5) is NaN in JS. formula.py's a**b instead returns a
    // Python complex number for the same input, which it then detects with
    // isinstance(result, complex) and raises on — both become a domain error.
    var power = Math.pow(a, b);
    if (isNaN(power)) throw domainError("Power of a negative base with a fractional exponent");
    return finite(power);
  }
  function evaluate(node, values) { return evaluateNode(node, values || {}); }

  // Mirrors app/rendering/knowledge_calculators.py's calc_number Jinja
  // filter, which the print templates use for the same values: keep the
  // two in lock step, a value must read the same printed as it does live.
  function format(value, spec) {
    if (!isFiniteNumber(value)) return String(value);
    if (spec === "scientific") return value.toExponential(3);
    var text = value.toPrecision(4);
    if (text.indexOf(".") !== -1 && text.indexOf("e") === -1) text = text.replace(/0+$/, "").replace(/\.$/, "");
    return text;
  }

  var globalScope = typeof window !== "undefined" ? window : globalThis;
  globalScope.AppFactoryCalcFormula = { parse: parse, evaluate: evaluate, format: format };
})();
