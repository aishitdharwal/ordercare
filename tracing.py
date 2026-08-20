"""
Tracing wrapper around LangFuse (Session 3). Every retrieval, tool call,
and model response gets logged to a Langfuse trace, one per ticket — this
is what makes a "confident wrong path" visible: the trace shows which
step actually ran (or didn't), not just what the final reply said.

If LANGFUSE_PUBLIC_KEY / LANGFUSE_SECRET_KEY aren't set (e.g. no Langfuse
account yet), tracing degrades to a no-op with a single warning printed
once. Nothing else in the agent depends on tracing being live — this is
observability bolted on, not a load-bearing part of the harness.
"""

import os
import sys

_warned = False


def _tracing_enabled() -> bool:
    global _warned
    if os.environ.get("LANGFUSE_PUBLIC_KEY") and os.environ.get("LANGFUSE_SECRET_KEY"):
        return True
    if not _warned:
        print(
            "  [tracing] LANGFUSE_PUBLIC_KEY/LANGFUSE_SECRET_KEY not set — "
            "tracing disabled for this run.",
            file=sys.stderr,
        )
        _warned = True
    return False


class Tracer:
    """One Tracer per ticket. No-ops cleanly if Langfuse isn't configured."""

    def __init__(self, customer_id: str):
        self.enabled = _tracing_enabled()
        self._client = None
        self._trace = None
        if self.enabled:
            from langfuse import Langfuse

            self._client = Langfuse()
            self._trace = self._client.trace(name="support-ticket", user_id=customer_id)

    def span(self, name: str, input=None, output=None, metadata=None) -> None:
        if not self.enabled:
            return
        self._trace.span(name=name, input=input, output=output, metadata=metadata)

    def generation(self, name: str, input=None, output=None, model: str | None = None) -> None:
        if not self.enabled:
            return
        self._trace.generation(name=name, input=input, output=output, model=model)

    def flush(self) -> None:
        if self.enabled:
            self._client.flush()
