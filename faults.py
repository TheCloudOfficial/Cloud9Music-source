"""What a failure looks like: the whole story in app.log, one plain sentence in the window."""
import sys
import traceback

SORRY = ("Something went wrong inside Cloud9Music. Try again; if it keeps happening, "
         "send it with Help › Report a bug.")
# Raised by a mistake in the code, never written for people to read (RuntimeError and ValueError messages are).
BUGS = (LookupError, TypeError, AttributeError, NameError, ArithmeticError, AssertionError)


def report(e: Exception) -> str:
    """Logs `e` and returns what to show. One write, so entries from parallel jobs can't mix in app.log."""
    if type(e).__module__.startswith("yt_dlp"):          # private video, no connection…: the message says it all
        sys.stderr.write(f"Site error: {str(e)[:500]}\n")
    else:
        sys.stderr.write("".join(traceback.format_exception(e)))
    return SORRY if isinstance(e, BUGS) else str(e)[:300] or SORRY
