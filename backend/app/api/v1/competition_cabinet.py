"""Prepared minimal participant router; NOT included in the application.

Only draft GET/PUT reuse the existing handlers. Do not enable the broad
competition router to launch drafts: it also contains consent/submit actions.
"""
from fastapi import APIRouter
from app.api.v1.competition import router as source_router

router = APIRouter()
_ALLOWED = {
    ('/competitions/distant-teacher/my-application', frozenset({'GET'})),
    ('/competitions/distant-teacher/my-application/draft', frozenset({'PUT'})),
}
for route in source_router.routes:
    if (route.path, frozenset(route.methods)) in _ALLOWED:
        router.routes.append(route)
if len(router.routes) != 2:
    raise RuntimeError('Competition draft route contract changed; keep cabinet closed')
