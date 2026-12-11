"""Explicit operational mode inside the existing localhost-only synthetic boundary."""
from urllib.parse import urlsplit
from app.core.config import settings
from app.services.learner_profile_fields import is_valid_learner_email

def local_operational_mode():
    return bool(settings.competition_registration_local_operational_enabled
        and settings.competition_workspace_enabled
        and settings.environment in ("local", "development", "test")
        and urlsplit(settings.public_base_url).hostname in ("127.0.0.1", "localhost"))

def registration_email_allowed(email):
    if not isinstance(email, str) or not is_valid_learner_email(email):
        return False
    if email.rsplit("@", 1)[-1].lower() in {"example.com", "example.org", "example.net"}:
        return True
    # Direct SMTP supports real registration addresses when explicitly enabled.
    if (
        settings.email_delivery_transport == "smtp"
        and settings.email_external_delivery_enabled
    ):
        return True
    # Explicitly authorized for every valid email on this local stand only.
    return local_operational_mode() and settings.competition_registration_local_email_policy == "any_valid"

def registration_revision_allowed(revision, *, synthetic):
    """Separate synthetic and operational document policies."""

    if synthetic is not True and synthetic is not False:
        return False

    if revision is None:
        return False

    mode = revision.get("publication_mode")

    marker = (
        "\u0420\u0410\u0411\u041e\u0427\u0410\u042f "
        "\u0422\u0415\u0421\u0422\u041e\u0412\u0410\u042f "
        "\u0420\u0415\u0414\u0410\u041a\u0426\u0418\u042f"
    )

    if synthetic is True:
        if mode == "approved":
            return bool(revision.get("approval_document_id"))

        if (
            mode != "local_test"
            or not local_operational_mode()
            or revision.get("approval_document_id") is not None
        ):
            return False

        try:
            content = bytes(revision["content"]).decode("utf-8")
        except (UnicodeError, TypeError, ValueError, KeyError):
            return False

        return content.startswith(marker)

    if mode != "approved":
        return False

    approval = str(
        revision.get("approval_document_id") or ""
    ).strip()

    details = str(
        revision.get("approval_details") or ""
    ).strip()

    document_id = str(
        revision.get("document_id") or ""
    ).strip()

    if not approval or not details or not document_id:
        return False

    if approval.casefold() == "local-demo-not-legal":
        return False

    if document_id.casefold() == "local-demo-only":
        return False

    if details.casefold().startswith("local test only:"):
        return False

    if details.casefold() == "synthetic local demonstration only":
        return False

    try:
        content = bytes(revision["content"]).decode("utf-8-sig")
    except (UnicodeError, TypeError, ValueError, KeyError):
        return False

    if not content.strip() or "\x00" in content:
        return False

    if content.lstrip().casefold().startswith(marker.casefold()):
        return False

    return True
