"""Explicit competition runtime profile selection."""

from urllib.parse import urlsplit

LOCAL_PROFILE = "full-local-v1"
OPERATIONAL_PROFILE = "full-operational-v1"


def configured_profile(settings):
    if settings.competition_workspace_enabled is not True:
        return None

    try:
        url = urlsplit(settings.public_base_url)
        host = url.hostname
        port = url.port
    except (TypeError, ValueError, AttributeError):
        return None

    operational = getattr(
        settings,
        "competition_workspace_operational_enabled",
        False,
    )

    if operational is True:
        if (
            settings.environment == "production"
            and url.scheme == "https"
            and host == "portal.rcdo02.ru"
            and port in (None, 443)
            and url.username is None
            and url.password is None
            and url.path in ("", "/")
            and not url.query
            and not url.fragment
        ):
            return OPERATIONAL_PROFILE

        return None

    if operational is not False:
        return None

    if (
        settings.environment in ("local", "development", "test")
        and host in ("127.0.0.1", "localhost")
    ):
        return LOCAL_PROFILE

    return None


def workspace_matches_profile(profile, synthetic):
    return (
        profile == LOCAL_PROFILE and synthetic is True
    ) or (
        profile == OPERATIONAL_PROFILE and synthetic is False
    )
