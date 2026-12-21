"""One contest intake policy. All facts originate from the server."""
from datetime import datetime, timezone

ACTIVE_INTAKE_STAGES = frozenset({"registration", "review"})


def aware(value):
    return isinstance(value, datetime) and value.tzinfo is not None and value.utcoffset() is not None


def intake_open(enabled, stage, start, end, now):
    if enabled is not True or stage not in ACTIVE_INTAKE_STAGES:
        return False
    if not all(aware(x) for x in (start, end, now)):
        return False
    return start.astimezone(timezone.utc) <= now.astimezone(timezone.utc) < end.astimezone(timezone.utc)


async def load_intake_enabled(session, competition_id):
    # Writers already lock Competition before reading its settings.
    from sqlalchemy import text
    result = await session.execute(text(
        "SELECT applications_enabled FROM public.competition_workspace_settings WHERE competition_id=:cid"
    ), {"cid": competition_id})
    return result.scalar_one_or_none() is True
