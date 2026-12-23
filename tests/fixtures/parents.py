"""Inspect ordered parent records without drawing from the search RNG."""

import json


def parent_choices(pool):
    return [json.loads(record) for record in pool.choice_records()]


def position_parents(pool):
    _, values, positions, _ = json.loads(pool.row(""))
    return {pos: values[ref] for pos, ref in positions}
