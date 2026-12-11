from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
import smtplib
import base64
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import time

from app.core.config import Settings, settings
from app.services import smtp_transport
from urllib.parse import urlsplit
from app.services.competition_email_templates import build_competition_email
from app.services.email_bridge_transport import permitted_external_message, queue_external_message


EMAIL_DELIVERY_STATUS_SKIPPED = "skipped"
EMAIL_DELIVERY_STATUS_SENT = "sent"
EMAIL_DELIVERY_STATUS_FAILED = "failed"


@dataclass(frozen=True)
class EmailDeliveryResult:
    status: str
    recipient: str
    subject: str
    detail: str = ""
    error: str | None = None

    @property
    def sent(self) -> bool:
        return self.status == EMAIL_DELIVERY_STATUS_SENT


def normalize_email_header_value(value: str | None) -> str:
    return (value or "").strip()


def is_email_delivery_configured(email_settings: Settings = settings) -> bool:
    if not email_settings.email_delivery_enabled or not normalize_email_header_value(email_settings.email_from_address):
        return False
    mode = email_settings.email_delivery_transport
    if mode == "windows_bridge":
        return bool(
            email_settings.email_external_delivery_enabled
            and email_settings.email_bridge_queue_dir
            and len(email_settings.email_bridge_generation) == 32
            and len({x.strip().lower() for x in email_settings.email_external_recipient_allowlist.split(",") if x.strip()}) == 1
        )
    return bool(
        mode == "smtp"
        and normalize_email_header_value(email_settings.smtp_host)
        and (not email_settings.smtp_auth_username or email_settings.smtp_auth_value.get_secret_value())
    )


def build_email_from_header(email_settings: Settings = settings) -> str:
    from_address = normalize_email_header_value(email_settings.email_from_address)
    from_name = normalize_email_header_value(email_settings.email_from_name)

    if from_name:
        return formataddr((from_name, from_address))

    return from_address




def build_password_setup_email_subject(
    *,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )

    return (
        f"{safe_app_name}: "
        "\u043f\u0440\u0438\u0433\u043b\u0430"
        "\u0448\u0435\u043d\u0438\u0435 "
        "\u0432 \u043e\u0431\u0440\u0430\u0437"
        "\u043e\u0432\u0430\u0442\u0435\u043b"
        "\u044c\u043d\u044b\u0439 "
        "\u043f\u043e\u0440\u0442\u0430\u043b"
    )




def build_password_setup_email_body(
    *,
    user_email: str,
    setup_url: str,
    expires_at: datetime | None = None,
    course_title: str | None = None,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )
    safe_course_title = (
        normalize_email_header_value(
            course_title
        )
        if course_title
        else ""
    )

    lines = [
        (
            "\u0417\u0434\u0440\u0430\u0432"
            "\u0441\u0442\u0432\u0443\u0439"
            "\u0442\u0435!"
        ),
        "",
        (
            "\u0414\u043b\u044f \u0432\u0430\u0441 "
            "\u0441\u043e\u0437\u0434\u0430\u043d\u0430 "
            "\u0443\u0447\u0451\u0442\u043d\u0430\u044f "
            "\u0437\u0430\u043f\u0438\u0441\u044c "
            "\u0432 \u043e\u0431\u0440\u0430\u0437"
            "\u043e\u0432\u0430\u0442\u0435\u043b"
            "\u044c\u043d\u043e\u043c "
            f"\u043f\u043e\u0440\u0442\u0430\u043b\u0435 "
            f"{safe_app_name}."
        ),
        (
            "\u041b\u043e\u0433\u0438\u043d: "
            f"{user_email}"
        ),
    ]

    if safe_course_title:
        lines.extend(
            [
                "",
                (
                    "\u0412\u0430\u043c "
                    "\u043d\u0430\u0437\u043d\u0430"
                    "\u0447\u0435\u043d "
                    "\u043a\u0443\u0440\u0441:"
                ),
                safe_course_title,
            ]
        )

    lines.extend(
        [
            "",
            (
                "\u0427\u0442\u043e\u0431\u044b "
                "\u0437\u0430\u0432\u0435\u0440\u0448"
                "\u0438\u0442\u044c "
                "\u0440\u0435\u0433\u0438\u0441\u0442"
                "\u0440\u0430\u0446\u0438\u044e "
                "\u0438 \u043d\u0430\u0447\u0430\u0442\u044c "
                "\u043e\u0431\u0443\u0447\u0435\u043d\u0438\u0435, "
                "\u0443\u0441\u0442\u0430\u043d\u043e\u0432"
                "\u0438\u0442\u0435 \u043f\u0430\u0440\u043e\u043b\u044c."
            ),
            (
                "\u041f\u0435\u0440\u0435\u0439\u0434\u0438\u0442\u0435 "
                "\u043f\u043e \u0441\u0441\u044b\u043b\u043a\u0435:"
            ),
            setup_url,
            "",
        ]
    )

    if expires_at is not None:
        formatted_expires_at = (
            expires_at.strftime(
                "%d.%m.%Y %H:%M"
            )
        )
        timezone_name = expires_at.tzname()

        if timezone_name:
            formatted_expires_at += (
                f" ({timezone_name})"
            )

        lines.extend(
            [
                (
                    "\u0421\u0441\u044b\u043b\u043a\u0430 "
                    "\u0434\u0435\u0439\u0441\u0442\u0432"
                    "\u0438\u0442\u0435\u043b\u044c\u043d\u0430 "
                    "\u0434\u043e:"
                ),
                formatted_expires_at,
                "",
            ]
        )

    lines.extend(
        [
            (
                "\u0415\u0441\u043b\u0438 \u0432\u044b "
                "\u043d\u0435 \u043e\u0436\u0438\u0434\u0430\u043b\u0438 "
                "\u044d\u0442\u043e \u043f\u0438\u0441\u044c\u043c\u043e, "
                "\u043f\u0440\u043e\u0441\u0442\u043e "
                "\u043f\u0440\u043e\u0438\u0433\u043d\u043e\u0440"
                "\u0438\u0440\u0443\u0439\u0442\u0435 \u0435\u0433\u043e."
            ),
            "",
            (
                "\u0421 \u0443\u0432\u0430\u0436\u0435\u043d\u0438\u0435\u043c, "
                f"\u043a\u043e\u043c\u0430\u043d\u0434\u0430 {safe_app_name}"
            ),
        ]
    )

    return "\n".join(lines)



def build_password_setup_email_message(
    *,
    recipient: str,
    setup_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    course_title: str | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailMessage:
    normalized_recipient = (
        normalize_email_header_value(recipient)
    )

    if not normalized_recipient:
        raise ValueError(
            "Recipient email is required."
        )

    subject = build_password_setup_email_subject(
        app_name=app_name
    )
    body = build_password_setup_email_body(
        user_email=(
            user_email
            or normalized_recipient
        ),
        setup_url=setup_url,
        expires_at=expires_at,
        course_title=course_title,
        app_name=app_name,
    )

    message = EmailMessage()
    message["From"] = build_email_from_header(
        email_settings
    )
    message["To"] = normalized_recipient
    message["Subject"] = subject
    message.set_content(body)

    return message



_SMTP_WORKER_PATH = Path(
    smtp_transport.__file__
).resolve()

_SMTP_WORKER_RESULTS = {
    ("sent", None),
    ("failed", "smtp_not_accepted"),
    ("failed", "smtp_invalid_timeout"),
    ("failed", "smtp_invalid_message"),
    ("failed", "smtp_payload_too_large"),
    ("unknown", "smtp_outcome_uncertain"),
}

_SMTP_UNKNOWN = (
    "unknown", "smtp_outcome_uncertain"
)

_SMTP_CLEANUP_UNKNOWN = (
    "unknown", "smtp_worker_cleanup_uncertain"
)


def _run_smtp_worker(payload, deadline):
    process = None
    outcome = _SMTP_UNKNOWN

    try:
        wire = json.dumps(
            payload,
            ensure_ascii=True,
            separators=(",", ":"),
        ).encode("utf-8")

        if len(wire) > smtp_transport.MAX_WIRE_BYTES:
            return ("failed", "smtp_payload_too_large")

        if time.monotonic() >= deadline:
            return ("failed", "smtp_deadline_before_start")

        # Do not copy application environment, JWT keys,
        # database URLs or SMTP credentials into the child.
        child_env = {"PATH": os.defpath}

        if os.name == "nt":
            for key in ("SystemRoot", "WINDIR"):
                if key in os.environ:
                    child_env[key] = os.environ[key]

        process = subprocess.Popen(
            [
                sys.executable,
                "-I", "-S", "-B",
                str(_SMTP_WORKER_PATH),
            ],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            env=child_env,
            close_fds=True,
            bufsize=0,
        )

        remaining = deadline - time.monotonic()

        if remaining <= 0:
            raise TimeoutError("smtp_deadline_elapsed")

        output, _ = process.communicate(
            input=wire,
            timeout=remaining,
        )

        if process.returncode == 0 and len(output) <= 256:
            value = json.loads(output.decode("ascii"))

            if (
                isinstance(value, list)
                and len(value) == 2
                and isinstance(value[0], str)
                and (
                    value[1] is None
                    or isinstance(value[1], str)
                )
                and tuple(value) in _SMTP_WORKER_RESULTS
            ):
                outcome = tuple(value)

    except Exception:
        # No retry and no exception text in returned evidence.
        outcome = _SMTP_UNKNOWN

    finally:
        if process is not None:
            try:
                if process.poll() is None:
                    process.kill()

                    # Separate bounded OS cleanup allowance.
                    process.wait(timeout=1.0)

                if process.poll() is None:
                    outcome = _SMTP_CLEANUP_UNKNOWN

            except Exception:
                outcome = _SMTP_CLEANUP_UNKNOWN

            finally:
                for pipe in (process.stdin, process.stdout):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except Exception:
                            pass

    return outcome


def _single_envelope_address(message, header_name):
    values = message.get_all(header_name, [])

    if len(values) != 1:
        raise ValueError("smtp_invalid_envelope")

    header = values[0]

    if getattr(header, "defects", ()):
        raise ValueError("smtp_invalid_envelope")

    addresses = getattr(header, "addresses", ())

    if len(addresses) != 1:
        raise ValueError("smtp_invalid_envelope")

    address = addresses[0]

    if not address.username or not address.domain:
        raise ValueError("smtp_invalid_envelope")

    return address.addr_spec


def _prepare_smtp_payload(message, email_settings, timeout):
    forbidden = {"cc", "bcc", "sender"}

    if any(
        name.casefold() in forbidden
        or name.casefold().startswith("resent-")
        for name in message.keys()
    ):
        raise ValueError("smtp_multiple_envelopes_refused")

    sender = _single_envelope_address(
        message, "From"
    )

    recipient = _single_envelope_address(
        message, "To"
    )

    username = email_settings.smtp_auth_username

    return {
        "host": email_settings.smtp_host,
        "port": email_settings.smtp_port,
        "timeout": timeout,
        "use_ssl": email_settings.smtp_use_ssl,
        "use_tls": email_settings.smtp_use_tls,
        "username": username,
        "password": (
            email_settings.smtp_auth_value.get_secret_value()
            if username else ""
        ),
        "sender": sender,
        "recipient": recipient,
        "message": base64.b64encode(
            message.as_bytes()
        ).decode("ascii"),
    }


def send_email_message(
    message: EmailMessage,
    *,
    email_settings: Settings = settings,
) -> EmailDeliveryResult:
    started = time.monotonic()

    recipient = normalize_email_header_value(
        message.get("To")
    )

    subject = normalize_email_header_value(
        message.get("Subject")
    )

    if not recipient:
        return EmailDeliveryResult(
            status="failed",
            recipient=recipient,
            subject=subject,
            detail="Recipient email is missing.",
            error="missing_recipient",
        )

    if not is_email_delivery_configured(email_settings):
        return EmailDeliveryResult(
            status="skipped",
            recipient=recipient,
            subject=subject,
            detail="Email delivery is disabled or SMTP settings are incomplete.",
        )

    try:
        timeout = float(
            email_settings.smtp_timeout_seconds
        )

        if not math.isfinite(timeout) or timeout <= 0:
            raise ValueError("smtp_invalid_timeout")

    except (TypeError, ValueError, OverflowError):
        return EmailDeliveryResult(
            status="failed",
            recipient=recipient,
            subject=subject,
            detail="SMTP deadline configuration is invalid.",
            error="smtp_invalid_timeout",
        )

    try:
        payload = _prepare_smtp_payload(
            message,
            email_settings,
            timeout,
        )
    except Exception:
        return EmailDeliveryResult(
            status="failed",
            recipient=recipient,
            subject=subject,
            detail="SMTP message preparation failed.",
            error="smtp_invalid_message",
        )

    mode = email_settings.email_delivery_transport
    internal = email_settings.smtp_host in {"obr-reg3c-mail", "obr-m4p9-20261111-mail"}
    if mode == "smtp" and not internal and not email_settings.email_external_delivery_enabled:
        return EmailDeliveryResult("failed", recipient, subject,
                                   "External SMTP delivery is disabled.",
                                   "external_delivery_disabled")
    if mode == "windows_bridge" and not permitted_external_message(message, email_settings):
        return EmailDeliveryResult("failed", recipient, subject,
                                   "External recipient not authorized.",
                                   "external_recipient_not_authorized")
    if mode == "windows_bridge":
        try:
            sent, bridge_error = queue_external_message(message, email_settings)
        except Exception:
            sent, bridge_error = False, "bridge_transport_failed"
        if sent and bridge_error is None:
            return EmailDeliveryResult("sent", recipient, subject, "External SMTP accepted.")
        if not sent and bridge_error in {
            "external_recipient_not_authorized", "bridge_generation_not_ready",
            "bridge_worker_unavailable",
        }:
            return EmailDeliveryResult("failed", recipient, subject,
                                       "Bridge did not accept the request.", bridge_error)
        return EmailDeliveryResult("unknown", recipient, subject,
                                   "Bridge outcome uncertain; do not retry automatically.",
                                   "bridge_outcome_uncertain")
    if mode != "smtp" or email_settings.smtp_use_tls == email_settings.smtp_use_ssl:
        return EmailDeliveryResult("failed", recipient, subject,
                                   "Invalid SMTP transport or TLS configuration.",
                                   "invalid_smtp_tls_configuration")

    status, error = _run_smtp_worker(
        payload,
        started + timeout,
    )

    details = {
        "sent": "SMTP acceptance confirmed.",
        "failed": "SMTP message was not accepted.",
        "unknown": "SMTP outcome uncertain; do not retry automatically.",
    }

    return EmailDeliveryResult(
        status=status,
        recipient=recipient,
        subject=subject,
        detail=details[status],
        error=error,
    )


def send_password_setup_email(
    *,
    recipient: str,
    setup_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    course_title: str | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailDeliveryResult:
    message = build_password_setup_email_message(
        recipient=recipient,
        setup_url=setup_url,
        user_email=user_email,
        expires_at=expires_at,
        course_title=course_title,
        app_name=app_name,
        email_settings=email_settings,
    )

    return send_email_message(
        message,
        email_settings=email_settings,
    )






def build_public_registration_email_subject(
    *,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )

    return (
        f"{safe_app_name}: "
        "\u0437\u0430\u0432\u0435\u0440\u0448"
        "\u0435\u043d\u0438\u0435 "
        "\u0440\u0435\u0433\u0438\u0441\u0442"
        "\u0440\u0430\u0446\u0438\u0438"
    )


def build_public_registration_email_body(
    *,
    user_email: str,
    setup_url: str,
    expires_at: datetime | None = None,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )

    lines = [
        (
            "\u0417\u0434\u0440\u0430\u0432"
            "\u0441\u0442\u0432\u0443\u0439"
            "\u0442\u0435!"
        ),
        "",
        (
            "\u0412\u044b \u043d\u0430\u0447"
            "\u0430\u043b\u0438 "
            "\u0441\u0430\u043c\u043e\u0441"
            "\u0442\u043e\u044f\u0442\u0435"
            "\u043b\u044c\u043d\u0443\u044e "
            "\u0440\u0435\u0433\u0438\u0441"
            "\u0442\u0440\u0430\u0446\u0438"
            "\u044e \u043d\u0430 "
            f"\u043f\u043e\u0440\u0442\u0430"
            f"\u043b\u0435 {safe_app_name}."
        ),
        (
            "\u041b\u043e\u0433\u0438\u043d: "
            f"{user_email}"
        ),
        "",
        (
            "\u0427\u0442\u043e\u0431\u044b "
            "\u043f\u043e\u0434\u0442\u0432"
            "\u0435\u0440\u0434\u0438\u0442"
            "\u044c \u0430\u0434\u0440\u0435"
            "\u0441 \u044d\u043b\u0435\u043a"
            "\u0442\u0440\u043e\u043d\u043d"
            "\u043e\u0439 \u043f\u043e\u0447"
            "\u0442\u044b \u0438 "
            "\u0437\u0430\u0434\u0430\u0442"
            "\u044c \u043f\u0430\u0440\u043e"
            "\u043b\u044c, "
            "\u043f\u0435\u0440\u0435\u0439"
            "\u0434\u0438\u0442\u0435 "
            "\u043f\u043e \u0441\u0441\u044b"
            "\u043b\u043a\u0435:"
        ),
        setup_url,
        "",
    ]

    if expires_at is not None:
        formatted_expires_at = expires_at.strftime(
            "%d.%m.%Y %H:%M"
        )
        timezone_name = expires_at.tzname()

        if timezone_name:
            formatted_expires_at += (
                f" ({timezone_name})"
            )

        lines.extend(
            [
                (
                    "\u0421\u0441\u044b\u043b"
                    "\u043a\u0430 "
                    "\u0434\u0435\u0439\u0441"
                    "\u0442\u0432\u0438\u0442"
                    "\u0435\u043b\u044c\u043d"
                    "\u0430 \u0434\u043e:"
                ),
                formatted_expires_at,
                "",
            ]
        )

    lines.extend(
        [
            (
                "\u0415\u0441\u043b\u0438 "
                "\u0432\u044b \u043d\u0435 "
                "\u043e\u0442\u043f\u0440\u0430"
                "\u0432\u043b\u044f\u043b\u0438 "
                "\u0437\u0430\u044f\u0432\u043a"
                "\u0443, "
                "\u043f\u0440\u043e\u0441\u0442"
                "\u043e "
                "\u043f\u0440\u043e\u0438\u0433"
                "\u043d\u043e\u0440\u0438\u0440"
                "\u0443\u0439\u0442\u0435 "
                "\u044d\u0442\u043e "
                "\u043f\u0438\u0441\u044c\u043c"
                "\u043e."
            ),
            (
                "\u0415\u0441\u043b\u0438 "
                "\u043d\u0443\u0436\u043d\u0430 "
                "\u043f\u043e\u043c\u043e\u0449"
                "\u044c, "
                "\u043e\u0431\u0440\u0430\u0442"
                "\u0438\u0442\u0435\u0441\u044c "
                "\u0432 "
                "\u043f\u043e\u0434\u0434\u0435"
                "\u0440\u0436\u043a\u0443 "
                "\u043f\u043e\u0440\u0442\u0430"
                "\u043b\u0430."
            ),
            "",
            (
                "\u0421 \u0443\u0432\u0430\u0436"
                "\u0435\u043d\u0438\u0435\u043c, "
                f"\u043a\u043e\u043c\u0430\u043d"
                f"\u0434\u0430 {safe_app_name}"
            ),
        ]
    )

    return "\n".join(lines)


def build_public_registration_email_message(
    *,
    recipient: str,
    setup_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailMessage:
    if urlsplit(setup_url).path == "/distant-teacher/set-password":
        return build_competition_email(recipient=recipient, user_email=user_email or recipient, url=setup_url, expires_at=expires_at, recovery=False, email_settings=email_settings)
    normalized_recipient = normalize_email_header_value(
        recipient
    )

    if not normalized_recipient:
        raise ValueError(
            "Recipient email is required."
        )

    message = EmailMessage()
    message["From"] = build_email_from_header(
        email_settings
    )
    message["To"] = normalized_recipient
    message["Subject"] = (
        build_public_registration_email_subject(
            app_name=app_name
        )
    )
    message.set_content(
        build_public_registration_email_body(
            user_email=(
                user_email
                or normalized_recipient
            ),
            setup_url=setup_url,
            expires_at=expires_at,
            app_name=app_name,
        )
    )

    return message


def send_public_registration_email(
    *,
    recipient: str,
    setup_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailDeliveryResult:
    message = build_public_registration_email_message(
        recipient=recipient,
        setup_url=setup_url,
        user_email=user_email,
        expires_at=expires_at,
        app_name=app_name,
        email_settings=email_settings,
    )

    return send_email_message(
        message,
        email_settings=email_settings,
    )

def build_course_assignment_email_subject(
    *,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )

    return (
        f"{safe_app_name}: "
        "\u0432\u0430\u043c "
        "\u043d\u0430\u0437\u043d\u0430"
        "\u0447\u0435\u043d "
        "\u043d\u043e\u0432\u044b\u0439 "
        "\u043a\u0443\u0440\u0441"
    )




def build_course_assignment_email_body(
    *,
    user_email: str,
    course_title: str,
    portal_url: str,
    app_name: str | None = None,
) -> str:
    safe_app_name = (
        normalize_email_header_value(app_name)
        or settings.app_name
    )
    safe_course_title = (
        normalize_email_header_value(
            course_title
        )
        or (
            "\u041d\u0430\u0437\u043d\u0430"
            "\u0447\u0435\u043d\u043d\u044b\u0439 "
            "\u043a\u0443\u0440\u0441"
        )
    )

    return "\n".join(
        [
            (
                "\u0417\u0434\u0440\u0430\u0432"
                "\u0441\u0442\u0432\u0443\u0439"
                "\u0442\u0435!"
            ),
            "",
            (
                "\u0412 \u043e\u0431\u0440\u0430"
                "\u0437\u043e\u0432\u0430\u0442"
                "\u0435\u043b\u044c\u043d\u043e\u043c "
                f"\u043f\u043e\u0440\u0442\u0430\u043b\u0435 {safe_app_name} "
                "\u0432\u0430\u043c "
                "\u043d\u0430\u0437\u043d\u0430"
                "\u0447\u0435\u043d "
                "\u043d\u043e\u0432\u044b\u0439 "
                "\u043a\u0443\u0440\u0441."
            ),
            (
                "\u041b\u043e\u0433\u0438\u043d: "
                f"{user_email}"
            ),
            (
                "\u041a\u0443\u0440\u0441: "
                f"{safe_course_title}"
            ),
            "",
            (
                "\u041f\u0435\u0440\u0435\u0439\u0442\u0438 "
                "\u0432 \u043e\u0431\u0440\u0430"
                "\u0437\u043e\u0432\u0430\u0442"
                "\u0435\u043b\u044c\u043d\u044b\u0439 "
                "\u043f\u043e\u0440\u0442\u0430\u043b:"
            ),
            portal_url,
            "",
            (
                "\u0421 \u0443\u0432\u0430\u0436\u0435\u043d\u0438\u0435\u043c, "
                f"\u043a\u043e\u043c\u0430\u043d\u0434\u0430 {safe_app_name}"
            ),
        ]
    )


def build_course_assignment_email_message(
    *,
    recipient: str,
    course_title: str,
    portal_url: str,
    user_email: str | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailMessage:
    normalized_recipient = (
        normalize_email_header_value(recipient)
    )

    if not normalized_recipient:
        raise ValueError(
            "Recipient email is required."
        )

    message = EmailMessage()
    message["From"] = build_email_from_header(
        email_settings
    )
    message["To"] = normalized_recipient
    message["Subject"] = (
        build_course_assignment_email_subject(
            app_name=app_name
        )
    )
    message.set_content(
        build_course_assignment_email_body(
            user_email=(
                user_email
                or normalized_recipient
            ),
            course_title=course_title,
            portal_url=portal_url,
            app_name=app_name,
        )
    )

    return message


def send_course_assignment_email(
    *,
    recipient: str,
    course_title: str,
    portal_url: str,
    user_email: str | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailDeliveryResult:
    message = (
        build_course_assignment_email_message(
            recipient=recipient,
            user_email=user_email,
            course_title=course_title,
            portal_url=portal_url,
            app_name=app_name,
            email_settings=email_settings,
        )
    )

    return send_email_message(
        message,
        email_settings=email_settings,
    )


def build_password_reset_email_subject(
    *,
    app_name: str | None = None,
) -> str:
    safe_app_name = normalize_email_header_value(app_name) or settings.app_name
    return f"{safe_app_name}: восстановление пароля"


def build_password_reset_email_body(
    *,
    user_email: str,
    reset_url: str,
    expires_at: datetime | None = None,
    app_name: str | None = None,
) -> str:
    safe_app_name = normalize_email_header_value(app_name) or settings.app_name
    lines = [
        "Здравствуйте!",
        "",
        (
            "Для учётной записи "
            f"{user_email} запрошено восстановление пароля "
            f"в портале {safe_app_name}."
        ),
        "Чтобы установить новый пароль, перейдите по ссылке:",
        reset_url,
        "",
    ]

    if expires_at is not None:
        formatted_expires_at = expires_at.strftime("%d.%m.%Y %H:%M")
        timezone_name = expires_at.tzname()
        if timezone_name:
            formatted_expires_at += f" ({timezone_name})"
        lines.extend([f"Ссылка действительна до: {formatted_expires_at}", ""])

    lines.extend(
        [
            (
                "Если вы не запрашивали восстановление пароля, "
                "проигнорируйте это письмо."
            ),
            "",
            f"С уважением, команда {safe_app_name}",
        ]
    )
    return "\n".join(lines)


def build_password_reset_email_message(
    *,
    recipient: str,
    reset_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailMessage:
    if urlsplit(reset_url).path == "/distant-teacher/reset-password":
        return build_competition_email(recipient=recipient, user_email=user_email or recipient, url=reset_url, expires_at=expires_at, recovery=True, email_settings=email_settings)
    normalized_recipient = normalize_email_header_value(recipient)
    if not normalized_recipient:
        raise ValueError("Recipient email is required.")

    message = EmailMessage()
    message["From"] = build_email_from_header(email_settings)
    message["To"] = normalized_recipient
    message["Subject"] = build_password_reset_email_subject(app_name=app_name)
    message.set_content(
        build_password_reset_email_body(
            user_email=user_email or normalized_recipient,
            reset_url=reset_url,
            expires_at=expires_at,
            app_name=app_name,
        )
    )
    return message


def send_password_reset_email(
    *,
    recipient: str,
    reset_url: str,
    user_email: str | None = None,
    expires_at: datetime | None = None,
    app_name: str | None = None,
    email_settings: Settings = settings,
) -> EmailDeliveryResult:
    message = build_password_reset_email_message(
        recipient=recipient,
        reset_url=reset_url,
        user_email=user_email,
        expires_at=expires_at,
        app_name=app_name,
        email_settings=email_settings,
    )
    return send_email_message(message, email_settings=email_settings)
