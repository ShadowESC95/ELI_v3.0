"""ELI's one calculator: the Labs tab, the CALCULATE action, the sums in a message and the figures of a task are all worked out here."""
from __future__ import annotations

import ast
import math
import operator
import re
import sys
from typing import Any, Dict, List, Optional

CONSTANTS: Dict[str, float] = {
    "pi": math.pi, "e": math.e, "inf": math.inf,
    "c": 2.99792458e8, "h": 6.62607015e-34, "hbar": 1.054571817e-34, "G": 6.67430e-11, "kB": 1.380649e-23,
    "NA": 6.02214076e23, "R": 8.314462618, "eps0": 8.8541878128e-12, "mu0": 1.25663706212e-6, "me": 9.1093837015e-31,
    "mp": 1.67262192369e-27, "mn": 1.67492749804e-27, "alpha": 7.2973525693e-3, "a0": 5.29177210903e-11, "g": 9.80665,
    "sigma": 5.670374419e-8, "F": 96485.33212, "eV": 1.602176634e-19, "u": 1.66053906660e-27,
}


def _angle(of):
    return lambda x: round(of(x), sys.float_info.dig)   # sin(pi) is 0, not what a float leaves of it


def _factorial(n):
    _short_enough(math.lgamma(n + 1) / math.log(10))
    return math.factorial(int(n) if float(n).is_integer() else n)


def _power(a, b):
    if isinstance(a, int) and isinstance(b, int) and b >= 0:
        _short_enough(b * math.log10(abs(a)) if a else 0)
        return a ** b
    comes_to = float(a) ** b
    if isinstance(comes_to, complex):
        raise ValueError("no real number")
    return comes_to


def _short_enough(digits: float) -> None:
    """9**9**9 would take the machine for hours: a whole number Python would not write out is not worked out."""
    if digits > sys.get_int_max_str_digits():
        raise ValueError("too large to write out")


FUNCTIONS = {"sqrt": math.sqrt, "ln": math.log, "log": math.log, "log10": math.log10, "exp": math.exp, "sin": _angle(math.sin),
             "cos": _angle(math.cos), "tan": _angle(math.tan), "radians": math.radians, "factorial": _factorial, "abs": abs,
             "round": round, "pow": _power}
_SIGNS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Mod: operator.mod,
          ast.Pow: _power}
_SAID_AS = {"×": "*", "·": "*", "÷": "/", "−": "-", "^": "**", "²": "**2", "³": "**3", "π": "pi", "ħ": "hbar", "ℏ": "hbar",
            "ε₀": "eps0", "μ₀": "mu0", "a₀": "a0"}
_NUMBER = r"\d+(?:\.\d+)?"
IN_WORDS = "+ - * / ** ( ) sqrt ln log10 exp sin cos tan radians factorial pi"   # "log" is left out: it means two things


def as_written(said: Any) -> str:
    """A sum as people write it, as this calculator reads it: 15% of 80, 2^10, 30°, 1,200 × 3, 5!"""
    out = re.sub(r"(?<=\d),(?=\d{3}\b)", "", str(said or ""))
    for sign, name in _SAID_AS.items():
        out = out.replace(sign, name)
    out = re.sub(rf"({_NUMBER})\s*(?:%|percent)\s+of\b", r"\1 / 100 *", out, flags=re.I)
    out = re.sub(rf"({_NUMBER})\s*(?:°|deg(?:rees?)?\b)", r"radians(\1)", out, flags=re.I)
    out = re.sub(rf"√\s*({_NUMBER})", r"sqrt(\1)", out).replace("√", "sqrt")
    return " ".join(re.sub(r"(\d+)!(?!=)", r"factorial(\1)", out).split())


def work_out(said: Any, known: Optional[List[float]] = None) -> float:
    """What a sum comes to; ValueError says why it can't be. Given what is `known`, it has to rest on that: what is added
    or taken away has to be known, and only a factor (a count, an hour's minutes, a constant) may come from elsewhere."""
    try:
        tree = ast.parse(as_written(said), mode="eval").body
    except (SyntaxError, ValueError):
        raise ValueError("it does not read as a sum") from None

    def value(node, factor: bool = False):
        """(what it comes to, whether a known number is in it)"""
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            is_known = known is None or node.value in known
            if not (is_known or factor):
                raise ValueError(f"{node.value} is not a known number")
            return node.value, is_known
        if isinstance(node, ast.Name) and node.id in CONSTANTS:
            if not (known is None or factor):
                raise ValueError(f"{node.id} is only a factor")
            return CONSTANTS[node.id], known is None
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            inner, rests = value(node.operand, factor)
            return -inner if isinstance(node.op, ast.USub) else inner, rests
        if isinstance(node, ast.BinOp) and type(node.op) in _SIGNS:
            scaled = isinstance(node.op, (ast.Mult, ast.Div))
            power = isinstance(node.op, ast.Pow)
            a, one = value(node.left, factor if power else scaled)
            b, other = value(node.right, power or scaled)
            if scaled and not factor and not (one or other):
                raise ValueError("rests on nothing known")
            return _SIGNS[type(node.op)](a, b), one if power else one or other
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in FUNCTIONS and node.args and not node.keywords:
            (a, rests), *more = [value(arg, factor or i > 0) for i, arg in enumerate(node.args)]
            return FUNCTIONS[node.func.id](a, *(int(b) if node.func.id == "round" else b for b, _ in more)), rests
        raise ValueError(f"it can't work out {ast.unparse(node)}")

    try:
        comes_to, rests = value(tree)
    except (ArithmeticError, RecursionError, TypeError) as why:
        raise ValueError(str(why)) from None
    if not rests:
        raise ValueError("rests on nothing known")
    if isinstance(comes_to, float) and not math.isfinite(comes_to) and "inf" not in str(said):
        raise ValueError("too large to work out")
    return comes_to


def worked_out(said: Any, known: Optional[List[float]] = None) -> Optional[float]:
    """work_out, with None for what is no sum."""
    try:
        return work_out(said, known)
    except ValueError:
        return None


def does_something(said: Any) -> bool:
    """Whether there is anything to work out in it: a number alone is what was left of a sum."""
    return bool(re.search(r"[\w)]\s*(?:[-+/%]|\*+)\s*[\w(-]|\w\(", as_written(said)))


def plain_number(value: float) -> str:
    """A number as a person writes it: 378, not 378.0, and 0.3, not 0.30000000000000004."""
    if isinstance(value, int) or float(value).is_integer():
        return str(int(value))
    return f"{value:.10g}" if abs(value) < 1 else repr(round(float(value), 10))
