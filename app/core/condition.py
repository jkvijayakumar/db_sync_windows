"""Generic conditional value rules for target field mapping.

This generalizes the CUTOFF_TIME pattern from the original attendance_sync.py
script (before 1:30pm -> check-in, after -> check-out) into a reusable,
configurable rule any mapping can attach to any target column - not limited
to time, and not limited to two hardcoded outcomes' worth of logic wired
into the sync loop itself.

A condition dict looks like:
    {
        "compare_column": "eventTime",   # source column whose value is tested
        "value_type": "time",            # time | number | text | date | datetime
        "operator": "<",                 # < <= > >= == !=
        "threshold": "13:30:00",         # user-entered, parsed per value_type
        "then": {"kind": "literal", "value": "1"},
        "else": {"kind": "literal", "value": "0"},
    }
"then"/"else" branches:
    {"kind": "literal", "value": "..."}        - a fixed value (auto-typed:
                                                  int/float if it looks
                                                  numeric, else left as text)
    {"kind": "source_column", "value": "col"}  - copies another source
                                                  column's value from the
                                                  same row
"""
import datetime
import operator as _operator

VALUE_TYPES = ["time", "number", "text", "date", "datetime"]
OPERATORS = ["<", "<=", ">", ">=", "==", "!="]

_OPS = {
    "<": _operator.lt,
    "<=": _operator.le,
    ">": _operator.gt,
    ">=": _operator.ge,
    "==": _operator.eq,
    "!=": _operator.ne,
}


class ConditionError(Exception):
    pass


def _as_time(value):
    if isinstance(value, datetime.datetime):
        return value.time()
    if isinstance(value, datetime.time):
        return value
    if isinstance(value, str):
        for fmt in ("%H:%M:%S", "%H:%M"):
            try:
                return datetime.datetime.strptime(value.strip(), fmt).time()
            except ValueError:
                continue
    raise ConditionError("Cannot interpret '%s' as a time (expected HH:MM or HH:MM:SS)" % value)


def _as_date(value):
    if isinstance(value, datetime.datetime):
        return value.date()
    if isinstance(value, datetime.date):
        return value
    if isinstance(value, str):
        try:
            return datetime.datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError:
            pass
    raise ConditionError("Cannot interpret '%s' as a date (expected YYYY-MM-DD)" % value)


def _as_datetime(value):
    if isinstance(value, datetime.datetime):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                return datetime.datetime.strptime(value.strip(), fmt)
            except ValueError:
                continue
    raise ConditionError("Cannot interpret '%s' as a datetime (expected YYYY-MM-DD HH:MM:SS)" % value)


def _as_number(value):
    try:
        return float(value)
    except (TypeError, ValueError):
        raise ConditionError("Cannot interpret '%s' as a number" % value)


def _coerce(value, value_type):
    if value is None:
        raise ConditionError("Compare column value is missing (NULL)")
    if value_type == "time":
        return _as_time(value)
    if value_type == "date":
        return _as_date(value)
    if value_type == "datetime":
        return _as_datetime(value)
    if value_type == "number":
        return _as_number(value)
    return str(value)


def _literal_typed(text):
    """Best-effort auto-typing for a user-entered literal: int, then float,
    else left as the original string."""
    try:
        return int(text)
    except (TypeError, ValueError):
        pass
    try:
        return float(text)
    except (TypeError, ValueError):
        pass
    return text


def _resolve_branch(branch, row):
    kind = branch.get("kind", "literal")
    if kind == "source_column":
        return row.get(branch.get("value"))
    return _literal_typed(branch.get("value"))


def evaluate(condition, row):
    """Evaluates a condition dict against a fetched source row (dict of
    column -> value) and returns the resolved then/else value."""
    value_type = condition.get("value_type", "text")
    compare_col = condition["compare_column"]
    op = condition["operator"]
    if op not in _OPS:
        raise ConditionError("Unknown operator '%s'" % op)

    lhs = _coerce(row.get(compare_col), value_type)
    rhs = _coerce(condition["threshold"], value_type)
    result = _OPS[op](lhs, rhs)

    branch = condition["then"] if result else condition["else"]
    return _resolve_branch(branch, row)
