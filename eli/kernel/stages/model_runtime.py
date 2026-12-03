"""Model-runtime access seam shared by the engine and the generation stage.

Soft-imports eli.cognition.gguf_inference and the inference-broker factory (either may be missing),
so callers gate on `gguf_inference is not None` / `_get_inference_broker is not None`. Bound once at
import, so the engine and the generation mixin share one module object. A failed import keeps its
root cause in `gguf_import_error`, logged with a traceback.
"""
from eli.utils.log import get_logger

log = get_logger(__name__)

gguf_import_error = None
try:
    from eli.cognition import gguf_inference
except Exception as _e:  # pragma: no cover - inference stack optional
    gguf_inference = None
    gguf_import_error = f"{type(_e).__name__}: {_e}"
    log.debug("gguf_inference unavailable — inference stack not loadable "
              "(missing llama-cpp, or a GPU backend .so that won't load)", exc_info=True)

try:
    from eli.cognition.inference_broker import get_broker as _get_inference_broker
except ImportError:  # pragma: no cover - broker optional
    _get_inference_broker = None

__all__ = ["gguf_inference", "gguf_import_error", "_get_inference_broker"]
