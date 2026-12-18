from cdeck.board import notification_text as words


def test_title_is_the_id_and_the_title_cut_to_eighty_characters() -> None:
    assert words.title(42, "Fix login redirect") == "T-42 · Fix login redirect"
    cut = words.title(7, "x" * 200)
    assert cut == "T-7 · " + "x" * 79 + "…"


def test_body_is_one_line_and_the_project_name() -> None:
    assert words.body("Needs your input.", "cdeck") == "Needs your input.\ncdeck"
    assert words.body("a\n\n  b\t\nc", "cdeck") == "a b c\ncdeck"


def test_a_long_line_is_cut_at_a_word_and_ends_in_an_ellipsis() -> None:
    line = " ".join(["word"] * 100)
    first = words.body(line, "p").split("\n")[0]
    assert len(first) <= 200
    assert first.endswith("word…")
    assert words.body("y" * 300, "p").split("\n")[0] == "y" * 199 + "…"


def test_each_session_state_says_whether_you_are_needed() -> None:
    assert words.session_line("needs_input") == "Needs your input."
    assert words.session_line("ready") == "Finished its turn and waits for your next prompt."


def test_run_lines() -> None:
    assert words.run_line("failed", "") == "The Run failed."
    assert words.run_line("failed", "No space left.") == "The Run failed: No space left."
    assert (
        words.run_line("time_limit", "8 min of 60 min left on implement")
        == "8 min of 60 min left on implement. Add time to keep it running."
    )
    assert words.run_line("notify", "Done.") == "Done."
