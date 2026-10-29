"""Conservative positive floating-point operations for analytical templates.

Every intermediate quantity must remain a finite normal positive float.
Extreme inputs are rejected rather than letting infinity in a denominator
silently turn a physically nonzero response into a zero-valued pass.
"""
from math import isfinite
from sys import float_info


def checked(value):
    if not isfinite(value) or value < float_info.min:
        raise ArithmeticError("nonpositive, subnormal or overflowing intermediate quantity")
    return value


def product(*values):
    result = 1.0
    for value in values:
        result = checked(result * checked(value))
    return result


def divide(numerator, denominator):
    return checked(checked(numerator) / checked(denominator))
