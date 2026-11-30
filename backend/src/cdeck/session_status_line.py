"""Forwards to the status line program, now `cdeck.agents.claude_code.session_status_line`, for
Sessions launched by an earlier version of cdeck, which run this file by its path. It is to be
removed in a later release.
"""

if __name__ == "__main__":
    import os
    import sys

    # Run by path, as such a Session does, with nothing of cdeck's to be found.
    sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    from cdeck.agents.claude_code import session_status_line

    session_status_line.main(*sys.argv[1:])
