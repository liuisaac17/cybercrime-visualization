"""Shared types for what a request may send, so that no value reaches the code that can only end in a 500.

A date must be a real day written with ASCII digits (\\d in a pattern also matches other scripts' digits) in the years
MIN_YEAR..MAX_YEAR: the data lies well inside them, and code that steps a few months back or forward from a window can
never leave what `date` can hold. Integers and strings get bounds that no real use comes near."""
from __future__ import annotations

import re
from datetime import date
from typing import Annotated

from pydantic import AfterValidator, Field, StringConstraints

MIN_YEAR, MAX_YEAR = 1970, 2100
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

MAX_ID = 2**63 - 1                   # SQLite's largest integer: a larger one raises OverflowError in the driver
MAX_OFFSET = 10_000_000
MAX_NAME = 240                       # one actor, node or object id
MAX_LIST = 8000                      # a comma-separated filter: 60 values of 120 characters and their commas


def real_date(v: str) -> str:
    """`v` unchanged when it is YYYY-MM-DD, a day that exists, in range; ValueError otherwise."""
    if not _DAY.fullmatch(v) or not MIN_YEAR <= date.fromisoformat(v).year <= MAX_YEAR:
        raise ValueError(f"not a date from {MIN_YEAR} to {MAX_YEAR} (YYYY-MM-DD)")
    return v


Day = Annotated[str, AfterValidator(real_date), Field(json_schema_extra={"format": "date"})]
Name = Annotated[str, StringConstraints(max_length=MAX_NAME)]        # an item of a repeated query parameter
