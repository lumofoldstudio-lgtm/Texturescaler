"""Reine Pipeline-Algorithmen (Quilting, Upscaling, …) ohne Server- oder File-IO-Abhängigkeiten."""


class OperationCancelledError(Exception):
    """Cooperative-Cancel-Signal aus dem Core.

    Wird von Pipeline-Funktionen (``quilt``, ``build_or_update_index``, ``batch.run``) geworfen,
    wenn das übergebene ``cancel_token`` gesetzt ist. **Reine Stdlib-Exception** — kein FastAPI-,
    HTTP- oder Logger-Bezug; Schichtregeln-Schicht-Contract bleibt eingehalten. Die API-Schicht
    (``backend/api/``) fängt sie und mappt sie auf das WebSocket-``cancelled``-Event bzw. den
    ``ProblemDetail``-Response.
    """
