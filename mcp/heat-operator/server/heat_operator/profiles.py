import sys

GRID_SIZE = 17


def finite_number(value):
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def valid_profile(values):
    return (
        isinstance(values, list)
        and len(values) == GRID_SIZE
        and all(finite_number(value) for value in values)
    )
