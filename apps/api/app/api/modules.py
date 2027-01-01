"""What `/platform` means by "enabled modules", read off the API rather than listed beside it.

The list used to be a literal in the platform route. It was written in Phase 1 and never touched
again, so by Phase 5 it advertised six modules and omitted the clinical record, prescribing, the
laboratory, the AI assistant, the surveillance pillar and emergency access — a screen whose one job
is to say what is loaded, quietly under-reporting most of what had been built.

So it is derived. Every router tag the application carries must appear in `MODULE_BY_TAG`, and a
test fails if one does not, which is the only arrangement that survives somebody adding a router
and not reading this file.
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.routing import APIRoute, APIWebSocketRoute

#: Router tag → the module name reported by `/platform`. Several tags may name one module: a caller
#: wants to know whether prescribing is available, not how the routers happen to be split up.
MODULE_BY_TAG: dict[str, str] = {
    "service": "foundation",
    "health": "foundation",
    "identity": "foundation",
    "platform": "foundation",
    "governance": "audit_trail",
    "clinical knowledge": "clinical_knowledge",
    "assessments": "symptom_assessment",
    "patients": "patients",
    # Prescribing and the note, the diagnosis and the scribe all hang off the visit, so they are
    # one module to a caller asking what this installation can do.
    "clinical record": "clinical_record",
    "terminology": "clinical_record",
    "laboratory": "laboratory",
    "clinic directory": "scheduling",
    "appointments": "scheduling",
    "queue": "queue",
    "assistant": "ai_assistant",
    "population health": "population_health",
}


def tags(app: FastAPI) -> set[str]:
    """Every tag on every route the application serves, including the nested routers."""
    found: set[str] = set()
    for route in _routes(app.router):
        found.update(getattr(route, "tags", ()) or ())
    return found


def _routes(router: object) -> list[APIRoute | APIWebSocketRoute]:
    collected: list[APIRoute | APIWebSocketRoute] = []
    for route in getattr(router, "routes", []):
        context = getattr(route, "include_context", None)
        if context is not None:
            collected.extend(_routes(context.included_router))
        elif isinstance(route, APIRoute | APIWebSocketRoute):
            collected.append(route)
    return collected


def unmapped_tags(app: FastAPI) -> set[str]:
    """Tags with no module. Non-empty means a router was added without saying what it is."""
    return tags(app) - set(MODULE_BY_TAG)


def enabled_modules(app: FastAPI) -> list[str]:
    """The modules this application actually serves, in a stable order."""
    return sorted({MODULE_BY_TAG[tag] for tag in tags(app) if tag in MODULE_BY_TAG})
