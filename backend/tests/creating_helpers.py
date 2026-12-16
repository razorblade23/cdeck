"""The list a creating Task step is planned with, for the tests of Delegate, Join and Combine."""

ITEMS = [
    {"title": "First piece", "body": "Do the first piece.\n\n- [ ] it works"},
    {"title": "Second piece", "body": "Do the second piece."},
    {"title": "Third piece", "body": "Do the third piece."},
]


def blocked_flow_items(*blockers: object) -> list[dict]:
    """ITEMS, each with the given `blocked_by` unless it is None."""
    return [
        {**item, **({} if b is None else {"blocked_by": b})}
        for item, b in zip(ITEMS, blockers, strict=True)
    ]
