"""Safe arithmetic calculator: parses with `ast` and evaluates a whitelist of nodes.
No names, attribute access, calls (except a few math functions) or comprehensions."""
from __future__ import annotations

import ast
import re
import math
import operator

from pydantic import BaseModel, Field

from .base import Tool, ToolContext

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UN = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {"round": round, "abs": abs, "min": min, "max": max, "sqrt": math.sqrt, "ceil": math.ceil, "floor": math.floor}


class CalculatorInput(BaseModel):
    expression: str = Field(..., max_length=300, description="Arithmetic expression, e.g. '12 * 45.5 * (1 - 0.1)'")


def safe_eval(expr: str) -> float:
    expr = expr.replace("^", "**").replace("×", "*").replace("÷", "/")
    expr = re.sub(r"(?<=\d),(?=\d{3}(?!\d))", "", expr)  # 1,200.50 -> 1200.50 but keep round(x, 2)
    tree = ast.parse(expr, mode="eval")

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > 100:
                raise ValueError("exponent too large")
            return _BIN[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UN:
            return _UN[type(node.op)](ev(node.operand))
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in _FUNCS and not node.keywords:
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ValueError(f"unsupported expression element: {type(node).__name__}")

    result = ev(tree)
    if isinstance(result, float):
        if math.isnan(result) or math.isinf(result):
            raise ValueError("result is not finite")
        result = round(result, 6)
    return result


def _run(inp: CalculatorInput, ctx: ToolContext):
    return {"expression": inp.expression, "value": safe_eval(inp.expression)}


TOOL = Tool(
    name="calculator",
    description="Evaluates arithmetic expressions exactly (totals, discounts, unit conversions, percentages).",
    when_to_use="The brief requires computing numbers (totals, costs, quantities x prices, percentages, differences). "
    "Not needed for agents that only look up and quote facts.",
    input_model=CalculatorInput,
    output_description={"expression": "string", "value": "number"},
    fn=_run,
    intent_cues=("calculat", "compute", "total", "sum", "how much", "cost", "multiply", "percentage", "percent", "discount", "convert", "add up", "arithmetic", "quantity"),
)
