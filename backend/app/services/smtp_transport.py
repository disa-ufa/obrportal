
"""Single-attempt SMTP worker.

No application settings, ORM, Redis, durable files or retry loop.
Request data is received through stdin; output is an allowlisted
result only. SMTP acceptance does not prove mailbox delivery.
"""
from __future__ import annotations

import base64
import json
import math
import smtplib
import ssl
import sys

from email import policy
from email.parser import BytesParser


MAX_WIRE_BYTES = 2 * 1024 * 1024

SENT = ("sent", None)
NOT_ACCEPTED = ("failed", "smtp_not_accepted")
UNKNOWN = ("unknown", "smtp_outcome_uncertain")


def attempt(payload):
    smtp = None

    try:
        timeout = float(payload["timeout"])

        if not math.isfinite(timeout) or timeout <= 0:
            return ("failed", "smtp_invalid_timeout")

        message = BytesParser(
            policy=policy.default
        ).parsebytes(
            base64.b64decode(
                payload["message"],
                validate=True,
            )
        )

        host = payload["host"]
        port = int(payload["port"])
        sender = payload["sender"]
        recipient = payload["recipient"]

        if not host or not sender or not recipient:
            return ("failed", "smtp_invalid_message")

        if payload["use_ssl"]:
            smtp = smtplib.SMTP_SSL(
                host,
                port,
                timeout=timeout,
                context=ssl.create_default_context(),
            )
        else:
            smtp = smtplib.SMTP(
                host,
                port,
                timeout=timeout,
            )

        smtp.ehlo()

        if payload["use_tls"] and not payload["use_ssl"]:
            smtp.starttls(
                context=ssl.create_default_context()
            )
            smtp.ehlo()

        if payload["username"]:
            smtp.login(
                payload["username"],
                payload["password"],
            )

        # Only one envelope recipient is supported.
        # Nothing before this point has submitted message DATA.
        try:
            refused = smtp.send_message(
                message,
                from_addr=sender,
                to_addrs=[recipient],
            )

        except (
            smtplib.SMTPSenderRefused,
            smtplib.SMTPRecipientsRefused,
        ):
            return NOT_ACCEPTED

        except smtplib.SMTPDataError as exc:
            if (
                isinstance(exc.smtp_code, int)
                and 400 <= exc.smtp_code <= 599
            ):
                return NOT_ACCEPTED

            return UNKNOWN

        except Exception:
            # Lost final DATA response, timeout, malformed
            # protocol, or another unproven outcome.
            return UNKNOWN

        if refused != {}:
            # An unexpected result must not claim acceptance.
            return UNKNOWN

        # smtplib.send_message returned successfully after
        # SMTP DATA acceptance.
        return SENT

    except Exception:
        # Failure before invoking send_message: no DATA sent.
        return NOT_ACCEPTED

    finally:
        if smtp is not None:
            try:
                # Do not let QUIT network I/O revise a known
                # DATA outcome or extend the SMTP operation.
                smtp.close()
            except Exception:
                pass


def main():
    result = UNKNOWN

    try:
        raw = sys.stdin.buffer.read(MAX_WIRE_BYTES + 1)

        if len(raw) > MAX_WIRE_BYTES:
            result = ("failed", "smtp_payload_too_large")
        else:
            payload = json.loads(raw.decode("utf-8"))
            result = attempt(payload)

    except Exception:
        result = UNKNOWN

    # Never echo the request, message, credentials or server text.
    sys.stdout.write(
        json.dumps(
            result,
            ensure_ascii=True,
            separators=(",", ":"),
        )
    )
    sys.stdout.flush()


if __name__ == "__main__":
    main()
