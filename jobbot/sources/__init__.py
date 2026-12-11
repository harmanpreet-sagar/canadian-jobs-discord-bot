"""Job sources. Each module exposes NAME and `async fetch(session, entry) -> list[Job]`.

Optional:
  `async enrich(session, entry, job) -> None`  fills job.locations / job.description in place
  `async fetch_description(session, entry, job) -> str`
  `rate_group(entry) -> str`  sources returning the same group share one concurrency limit
"""

import importlib
import pkgutil

REGISTRY = {}


def load_sources():
    if REGISTRY:
        return REGISTRY
    for mod in pkgutil.iter_modules(__path__):
        if mod.name.startswith("test"):
            continue
        m = importlib.import_module(f"{__name__}.{mod.name}")
        if hasattr(m, "NAME") and hasattr(m, "fetch"):
            REGISTRY[m.NAME] = m
    return REGISTRY
