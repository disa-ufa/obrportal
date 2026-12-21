"""Contest mail templates; token validity is owned by the existing token service."""
from datetime import datetime
from email.message import EmailMessage
from email.utils import formataddr
from html import escape
from urllib.parse import urlsplit, parse_qs
from zoneinfo import ZoneInfo

CONTEST = "Учитель дистанционного образования"

def build_competition_email(*, recipient, user_email, url, expires_at, recovery, email_settings):
    parts = urlsplit(url)
    values = parse_qs(parts.query, keep_blank_values=True)
    path = "/distant-teacher/reset-password" if recovery else "/distant-teacher/set-password"
    configured = urlsplit(email_settings.public_base_url)
    # Bind links to the configured local origin; isolated stands use their own port.
    # This remains a localhost-only template, never an arbitrary redirect target.
    if (configured.scheme != "http" or configured.hostname not in ("127.0.0.1", "localhost")
            or configured.username is not None or configured.password is not None
            or configured.path not in ("", "/") or configured.query or configured.fragment
            or parts.scheme != configured.scheme or parts.hostname != configured.hostname
            or configured.port == 0
            or (parts.port if parts.port is not None else 80) != (configured.port if configured.port is not None else 80)
            or parts.username is not None or parts.password is not None
            or parts.path != path or parts.fragment
            or set(values) != {"token"} or len(values["token"]) != 1
            or not 16 <= len(values["token"][0]) <= 512):
        raise ValueError("Invalid local competition link")
    if not isinstance(expires_at, datetime) or expires_at.tzinfo is None:
        raise ValueError("Timezone-aware token expiry required")
    expiry = expires_at.astimezone(ZoneInfo("Asia/Yekaterinburg")).strftime("%d.%m.%Y %H:%M") + " (Уфа, UTC+05:00)"
    action = "Восстановление пароля" if recovery else "Подтверждение регистрации"
    instruction = ("Для вашей учётной записи ОбрПортала запрошено восстановление пароля."
        if recovery else "Для завершения регистрации подтвердите электронную почту и установите пароль.")
    button = "Установить новый пароль" if recovery else "Подтвердить почту и установить пароль"
    unsolicited = ("Если вы не запрашивали восстановление пароля, проигнорируйте это письмо."
        if recovery else "Если вы не отправляли регистрационную анкету, проигнорируйте это письмо.")
    local_notice = "Откройте ссылку на том же компьютере, где работает локальный ОбрПортал."
    plain = "\n".join(["Здравствуйте!", "", "Конкурс «" + CONTEST + "»", instruction,
        "Учётная запись: " + user_email, "", button + ":", url, "", "Ссылка действительна до: " + expiry,
        "Ссылка одноразовая. Не передавайте её другим лицам.", local_notice, "", unsolicited,
        "", "С уважением, команда ОбрПортала"])
    message = EmailMessage()
    message["From"] = formataddr((email_settings.email_from_name, email_settings.email_from_address))
    message["To"] = recipient
    message["Subject"] = "ОбрПортал: " + CONTEST + " — " + action.lower()
    message.set_content(plain, charset="utf-8")
    body = f'''<!doctype html><html lang="ru"><head><meta charset="utf-8"></head>
<body style="margin:0;background:#f1f5f9;font-family:Arial,sans-serif;color:#0f172a">
<table role="presentation" width="100%"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="600" style="width:100%;max-width:600px;background:white;border-radius:16px">
<tr><td style="padding:24px;background:#1d4ed8;color:white;border-radius:16px 16px 0 0"><b>ОбрПортал</b><br>Конкурс «{escape(CONTEST)}»</td></tr>
<tr><td style="padding:28px;line-height:1.6"><h1 style="font-size:23px;margin-top:0">{escape(action)}</h1>
<p>Здравствуйте!</p><p>{escape(instruction)}</p><p>Учётная запись: {escape(user_email)}</p>
<p style="margin:26px 0"><a href="{escape(url,quote=True)}" style="display:inline-block;background:#1d4ed8;color:white;text-decoration:none;padding:13px 20px;border-radius:9px">{escape(button)}</a></p>
<p><b>Ссылка действительна до: {escape(expiry)}</b><br>Ссылка одноразовая. Не передавайте её другим лицам.</p>
<p>{escape(local_notice)}</p><p>Если кнопка не открывается, скопируйте адрес в браузер:</p>
<p style="word-break:break-all">{escape(url)}</p><p>{escape(unsolicited)}</p>
<p>С уважением,<br>команда ОбрПортала</p></td></tr></table></td></tr></table></body></html>'''
    message.add_alternative(body, subtype="html", charset="utf-8")
    return message
