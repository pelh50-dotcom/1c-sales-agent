import asyncio
import smtplib
import ssl
from email.message import EmailMessage as MimeEmailMessage
from email.utils import formataddr

from app.models import OutboundMailbox, OutboundMessage, OutboundMessageStatus


class OutboundMailError(RuntimeError):
    pass


class OutboundMailService:
    async def send_message(
        self,
        mailbox: OutboundMailbox,
        outbound_message: OutboundMessage,
    ) -> None:
        await asyncio.to_thread(self._send_sync, mailbox, outbound_message)

    def _send_sync(
        self,
        mailbox: OutboundMailbox,
        outbound_message: OutboundMessage,
    ) -> None:
        message = MimeEmailMessage()
        message["From"] = formataddr((mailbox.sender_name or mailbox.mailbox_name, mailbox.sender_email))
        message["To"] = outbound_message.to_email
        if outbound_message.subject:
            message["Subject"] = outbound_message.subject
        message.set_content(outbound_message.body)

        ssl_context = ssl.create_default_context()
        try:
            if mailbox.use_ssl:
                with smtplib.SMTP_SSL(mailbox.smtp_host, mailbox.smtp_port, timeout=20, context=ssl_context) as client:
                    client.login(mailbox.smtp_username, mailbox.smtp_password)
                    client.send_message(message)
            else:
                with smtplib.SMTP(mailbox.smtp_host, mailbox.smtp_port, timeout=20) as client:
                    client.ehlo()
                    if mailbox.use_starttls:
                        client.starttls(context=ssl_context)
                        client.ehlo()
                    client.login(mailbox.smtp_username, mailbox.smtp_password)
                    client.send_message(message)
        except smtplib.SMTPException as exc:
            outbound_message.status = OutboundMessageStatus.failed
            raise OutboundMailError(f"SMTP-отправка не удалась: {exc}") from exc
