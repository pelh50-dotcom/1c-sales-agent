import asyncio
import base64
import binascii
import email
import imaplib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.header import decode_header
from email.message import EmailMessage as MimeEmailMessage
from email.utils import parsedate_to_datetime
from typing import Any

import httpx

from app.models import MailProvider


class MailProviderError(RuntimeError):
    pass


@dataclass
class RemoteMailboxProfile:
    provider: MailProvider
    email: str
    display_name: str | None
    remote_account_id: str | None
    profile_data: dict[str, Any]


@dataclass
class RemoteMailMessage:
    external_id: str
    thread_id: str | None
    subject: str | None
    sender_name: str | None
    sender_email: str | None
    to_recipients: list[str]
    cc_recipients: list[str]
    preview: str | None
    body_text: str | None
    is_read: bool
    received_at: datetime | None
    web_link: str | None
    raw_payload: dict[str, Any]


class BaseMailProvider:
    provider: MailProvider

    async def fetch_profile(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> RemoteMailboxProfile:
        raise NotImplementedError

    async def list_messages(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
        limit: int = 20,
        query: str | None = None,
        unread_only: bool = False,
    ) -> tuple[RemoteMailboxProfile, list[RemoteMailMessage]]:
        raise NotImplementedError

    async def mark_read(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        raise NotImplementedError

    async def archive(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        raise NotImplementedError

    async def create_draft_reply(
        self,
        access_token: str,
        remote_message: RemoteMailMessage,
        reply_body: str,
    ) -> None:
        raise NotImplementedError

    async def _request(
        self,
        method: str,
        url: str,
        access_token: str,
        **kwargs: Any,
    ) -> httpx.Response:
        headers = kwargs.pop("headers", {})
        headers["Authorization"] = f"Bearer {access_token}"
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.request(method, url, headers=headers, **kwargs)
        if response.status_code >= 400:
            raise MailProviderError(self._extract_error_text(response))
        return response

    @staticmethod
    def _extract_error_text(response: httpx.Response) -> str:
        try:
            payload = response.json()
        except ValueError:
            return response.text or f"HTTP {response.status_code}"
        if isinstance(payload, dict):
            if "error" in payload and isinstance(payload["error"], dict):
                error = payload["error"]
                return str(error.get("message") or error.get("code") or payload)
            return str(payload.get("error_description") or payload.get("message") or payload)
        return str(payload)


class GmailMailProvider(BaseMailProvider):
    provider = MailProvider.gmail
    base_url = "https://gmail.googleapis.com/gmail/v1/users/me"

    async def fetch_profile(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> RemoteMailboxProfile:
        if not access_token:
            raise MailProviderError("Для Gmail нужен access token.")
        profile_response = await self._request("GET", f"{self.base_url}/profile", access_token)
        profile_payload = profile_response.json()

        settings_response = await self._request("GET", f"{self.base_url}/settings/sendAs", access_token)
        settings_payload = settings_response.json()
        send_as_list = settings_payload.get("sendAs", [])
        primary = next((item for item in send_as_list if item.get("isPrimary")), send_as_list[0] if send_as_list else {})

        email = profile_payload.get("emailAddress", "")
        return RemoteMailboxProfile(
            provider=self.provider,
            email=email,
            display_name=primary.get("displayName") or email,
            remote_account_id=profile_payload.get("historyId"),
            profile_data=profile_payload,
        )

    async def list_messages(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
        limit: int = 20,
        query: str | None = None,
        unread_only: bool = False,
    ) -> tuple[RemoteMailboxProfile, list[RemoteMailMessage]]:
        if not access_token:
            raise MailProviderError("Для Gmail нужен access token.")
        profile = await self.fetch_profile(access_token)
        query_parts = [part for part in [query, "is:unread" if unread_only else None] if part]
        response = await self._request(
            "GET",
            f"{self.base_url}/messages",
            access_token,
            params={"maxResults": limit, "q": " ".join(query_parts)},
        )
        payload = response.json()
        message_refs = payload.get("messages", [])
        if not message_refs:
            return profile, []

        details = await asyncio.gather(
            *[
                self._request(
                    "GET",
                    f"{self.base_url}/messages/{message['id']}",
                    access_token,
                    params={"format": "full"},
                )
                for message in message_refs
            ]
        )
        messages = [self._parse_message(detail.json()) for detail in details]
        return profile, messages

    async def mark_read(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if not access_token:
            raise MailProviderError("Для Gmail нужен access token.")
        await self._request(
            "POST",
            f"{self.base_url}/messages/{external_id}/modify",
            access_token,
            json={"removeLabelIds": ["UNREAD"]},
        )

    async def archive(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if not access_token:
            raise MailProviderError("Для Gmail нужен access token.")
        await self._request(
            "POST",
            f"{self.base_url}/messages/{external_id}/modify",
            access_token,
            json={"removeLabelIds": ["INBOX"]},
        )

    async def create_draft_reply(
        self,
        access_token: str,
        remote_message: RemoteMailMessage,
        reply_body: str,
    ) -> None:
        mime_message = MimeEmailMessage()
        mime_message["To"] = remote_message.sender_email or ""
        mime_message["Subject"] = self._reply_subject(remote_message.subject)
        mime_message.set_content(reply_body)
        raw = base64.urlsafe_b64encode(mime_message.as_bytes()).decode("utf-8")
        await self._request(
            "POST",
            f"{self.base_url}/drafts",
            access_token,
            json={"message": {"raw": raw}},
        )

    def _parse_message(self, payload: dict[str, Any]) -> RemoteMailMessage:
        headers = {item.get("name", "").lower(): item.get("value", "") for item in payload.get("payload", {}).get("headers", [])}
        sender_name, sender_email = self._parse_address(headers.get("from"))
        received_at = None
        if payload.get("internalDate"):
            received_at = datetime.fromtimestamp(int(payload["internalDate"]) / 1000, tz=UTC)

        body_text = self._extract_gmail_body(payload.get("payload", {}))
        labels = payload.get("labelIds", [])

        return RemoteMailMessage(
            external_id=payload.get("id", ""),
            thread_id=payload.get("threadId"),
            subject=headers.get("subject"),
            sender_name=sender_name,
            sender_email=sender_email,
            to_recipients=self._split_addresses(headers.get("to")),
            cc_recipients=self._split_addresses(headers.get("cc")),
            preview=payload.get("snippet"),
            body_text=body_text,
            is_read="UNREAD" not in labels,
            received_at=received_at,
            web_link=None,
            raw_payload=payload,
        )

    def _extract_gmail_body(self, payload: dict[str, Any]) -> str | None:
        mime_type = payload.get("mimeType")
        body_data = payload.get("body", {}).get("data")
        if mime_type == "text/plain" and body_data:
            return self._decode_gmail_body(body_data)
        if mime_type == "text/html" and body_data:
            return self._strip_html(self._decode_gmail_body(body_data))

        plain_parts: list[str] = []
        html_parts: list[str] = []
        for part in payload.get("parts", []) or []:
            nested_text = self._extract_gmail_body(part)
            if not nested_text:
                continue
            if part.get("mimeType") == "text/plain":
                plain_parts.append(nested_text)
            else:
                html_parts.append(nested_text)
        if plain_parts:
            return "\n\n".join(plain_parts).strip()
        if html_parts:
            return "\n\n".join(html_parts).strip()
        return None

    @staticmethod
    def _decode_gmail_body(data: str) -> str:
        padded = data + "=" * (-len(data) % 4)
        try:
            return base64.urlsafe_b64decode(padded.encode("utf-8")).decode("utf-8", errors="ignore")
        except (binascii.Error, ValueError):
            return ""

    @staticmethod
    def _reply_subject(subject: str | None) -> str:
        if not subject:
            return "Re:"
        return subject if subject.lower().startswith("re:") else f"Re: {subject}"

    @staticmethod
    def _split_addresses(value: str | None) -> list[str]:
        if not value:
            return []
        return [item.strip() for item in value.split(",") if item.strip()]

    @staticmethod
    def _parse_address(value: str | None) -> tuple[str | None, str | None]:
        if not value:
            return None, None
        match = re.match(r"(?P<name>.*?)(?:<(?P<email>[^>]+)>)?$", value.strip())
        if not match:
            return None, value.strip()
        name = (match.group("name") or "").strip().strip('"') or None
        email = (match.group("email") or "").strip() or (value.strip() if "@" in value else None)
        return name, email

    @staticmethod
    def _strip_html(value: str) -> str:
        text = re.sub(r"(?is)<(script|style).*?>.*?</\1>", " ", value)
        text = re.sub(r"(?is)<br\s*/?>", "\n", text)
        text = re.sub(r"(?is)</p>", "\n", text)
        text = re.sub(r"(?is)<[^>]+>", " ", text)
        text = re.sub(r"\n{3,}", "\n\n", text)
        return re.sub(r"[ \t]{2,}", " ", text).strip()


class MicrosoftGraphMailProvider(BaseMailProvider):
    provider = MailProvider.microsoft
    base_url = "https://graph.microsoft.com/v1.0"

    async def fetch_profile(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> RemoteMailboxProfile:
        if not access_token:
            raise MailProviderError("Для Microsoft 365 нужен access token.")
        response = await self._request(
            "GET",
            f"{self.base_url}/me",
            access_token,
            params={"$select": "id,displayName,mail,userPrincipalName"},
        )
        payload = response.json()
        email = payload.get("mail") or payload.get("userPrincipalName") or ""
        return RemoteMailboxProfile(
            provider=self.provider,
            email=email,
            display_name=payload.get("displayName") or email,
            remote_account_id=payload.get("id"),
            profile_data=payload,
        )

    async def list_messages(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
        limit: int = 20,
        query: str | None = None,
        unread_only: bool = False,
    ) -> tuple[RemoteMailboxProfile, list[RemoteMailMessage]]:
        if not access_token:
            raise MailProviderError("Для Microsoft 365 нужен access token.")
        profile = await self.fetch_profile(access_token)
        response = await self._request(
            "GET",
            f"{self.base_url}/me/messages",
            access_token,
            params={
                "$top": min(max(limit * 3, limit), 100),
                "$orderby": "receivedDateTime desc",
                "$select": ",".join(
                    [
                        "id",
                        "conversationId",
                        "subject",
                        "from",
                        "toRecipients",
                        "ccRecipients",
                        "receivedDateTime",
                        "bodyPreview",
                        "body",
                        "isRead",
                        "webLink",
                    ]
                ),
            },
        )
        payload = response.json()
        messages = [self._parse_message(item) for item in payload.get("value", [])]
        messages = self._filter_messages(messages, query=query, unread_only=unread_only)[:limit]
        return profile, messages

    async def mark_read(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if not access_token:
            raise MailProviderError("Для Microsoft 365 нужен access token.")
        await self._request(
            "PATCH",
            f"{self.base_url}/me/messages/{external_id}",
            access_token,
            json={"isRead": True},
        )

    async def archive(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if not access_token:
            raise MailProviderError("Для Microsoft 365 нужен access token.")
        folder_response = await self._request("GET", f"{self.base_url}/me/mailFolders/Archive", access_token)
        folder_payload = folder_response.json()
        await self._request(
            "POST",
            f"{self.base_url}/me/messages/{external_id}/move",
            access_token,
            json={"destinationId": folder_payload["id"]},
        )

    async def create_draft_reply(
        self,
        access_token: str,
        remote_message: RemoteMailMessage,
        reply_body: str,
    ) -> None:
        await self._request(
            "POST",
            f"{self.base_url}/me/messages/{remote_message.external_id}/reply",
            access_token,
            json={"comment": reply_body},
        )

    def _parse_message(self, payload: dict[str, Any]) -> RemoteMailMessage:
        sender = payload.get("from", {}).get("emailAddress", {})
        received_raw = payload.get("receivedDateTime")
        received_at = None
        if received_raw:
            received_at = datetime.fromisoformat(received_raw.replace("Z", "+00:00"))

        body = payload.get("body", {})
        body_text = body.get("content")
        if body.get("contentType") == "html":
            body_text = GmailMailProvider._strip_html(body_text or "")

        return RemoteMailMessage(
            external_id=payload.get("id", ""),
            thread_id=payload.get("conversationId"),
            subject=payload.get("subject"),
            sender_name=sender.get("name"),
            sender_email=sender.get("address"),
            to_recipients=self._graph_recipients(payload.get("toRecipients", [])),
            cc_recipients=self._graph_recipients(payload.get("ccRecipients", [])),
            preview=payload.get("bodyPreview"),
            body_text=body_text,
            is_read=bool(payload.get("isRead")),
            received_at=received_at,
            web_link=payload.get("webLink"),
            raw_payload=payload,
        )

    @staticmethod
    def _graph_recipients(items: list[dict[str, Any]]) -> list[str]:
        recipients: list[str] = []
        for item in items:
            email_address = item.get("emailAddress", {})
            address = email_address.get("address")
            if address:
                recipients.append(address)
        return recipients

    @staticmethod
    def _filter_messages(
        messages: list[RemoteMailMessage],
        query: str | None,
        unread_only: bool,
    ) -> list[RemoteMailMessage]:
        filtered = messages
        if unread_only:
            filtered = [message for message in filtered if not message.is_read]
        if query:
            normalized = query.casefold()
            filtered = [
                message
                for message in filtered
                if normalized in ((message.subject or "").casefold())
                or normalized in ((message.preview or "").casefold())
                or normalized in ((message.body_text or "").casefold())
                or normalized in ((message.sender_email or "").casefold())
            ]
        return filtered


class YandexImapMailProvider(BaseMailProvider):
    provider = MailProvider.yandex
    host = "imap.yandex.ru"
    port = 993
    archive_candidates = ("Archive", "Архив")

    async def fetch_profile(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> RemoteMailboxProfile:
        if access_token:
            profile = await self._fetch_oauth_profile(access_token)
            mailbox = await asyncio.to_thread(self._open_mailbox, profile.email, None, access_token)
            await asyncio.to_thread(self._close_mailbox, mailbox)
            return profile

        if not login or not password:
            raise MailProviderError("Для Яндекс.Почты нужны OAuth-токен или email ящика с паролем приложения.")
        mailbox = await asyncio.to_thread(self._open_mailbox, login, password, None)
        await asyncio.to_thread(self._close_mailbox, mailbox)
        return RemoteMailboxProfile(
            provider=self.provider,
            email=login,
            display_name=login,
            remote_account_id=login,
            profile_data={"host": self.host, "auth_type": "app_password"},
        )

    async def list_messages(
        self,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
        limit: int = 20,
        query: str | None = None,
        unread_only: bool = False,
    ) -> tuple[RemoteMailboxProfile, list[RemoteMailMessage]]:
        profile = await self.fetch_profile(access_token=access_token, login=login, password=password)
        messages = await asyncio.to_thread(
            self._list_messages_sync,
            profile.email,
            password,
            limit,
            query,
            unread_only,
            access_token,
        )
        return profile, messages

    async def mark_read(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if access_token:
            profile = await self.fetch_profile(access_token=access_token)
            await asyncio.to_thread(self._mark_read_sync, profile.email, None, external_id, access_token)
            return
        if not login or not password:
            raise MailProviderError("Для Яндекс.Почты нужны OAuth-токен или email ящика с паролем приложения.")
        await asyncio.to_thread(self._mark_read_sync, login, password, external_id, None)

    async def archive(
        self,
        external_id: str,
        access_token: str | None = None,
        login: str | None = None,
        password: str | None = None,
    ) -> None:
        if access_token:
            profile = await self.fetch_profile(access_token=access_token)
            await asyncio.to_thread(self._archive_sync, profile.email, None, external_id, access_token)
            return
        if not login or not password:
            raise MailProviderError("Для Яндекс.Почты нужны OAuth-токен или email ящика с паролем приложения.")
        await asyncio.to_thread(self._archive_sync, login, password, external_id, None)

    def _list_messages_sync(
        self,
        login: str,
        password: str | None,
        limit: int,
        query: str | None,
        unread_only: bool,
        access_token: str | None = None,
    ) -> list[RemoteMailMessage]:
        mailbox = self._open_mailbox(login, password, access_token)
        try:
            criteria = ["ALL"]
            if unread_only:
                criteria.append("UNSEEN")
            status, data = mailbox.search(None, *criteria)
            self._ensure_ok(status, "Не удалось получить список писем Яндекс.Почты.")
            uids = data[0].split()
            if not uids:
                return []

            selected_uids = list(reversed(uids))[: max(limit * 3, limit)]
            messages: list[RemoteMailMessage] = []
            for uid in selected_uids:
                status, msg_data = mailbox.fetch(uid, "(RFC822 FLAGS)")
                self._ensure_ok(status, "Не удалось получить письмо из Яндекс.Почты.")
                message = self._parse_imap_message(uid.decode("utf-8"), msg_data)
                if not message:
                    continue
                if query and not self._matches_query(message, query):
                    continue
                messages.append(message)
                if len(messages) >= limit:
                    break
            return messages
        finally:
            self._close_mailbox(mailbox)

    def _mark_read_sync(
        self,
        login: str,
        password: str | None,
        external_id: str,
        access_token: str | None = None,
    ) -> None:
        mailbox = self._open_mailbox(login, password, access_token)
        try:
            status, _ = mailbox.uid("STORE", external_id, "+FLAGS", "(\\Seen)")
            self._ensure_ok(status, "Не удалось отметить письмо как прочитанное.")
        finally:
            self._close_mailbox(mailbox)

    def _archive_sync(
        self,
        login: str,
        password: str | None,
        external_id: str,
        access_token: str | None = None,
    ) -> None:
        mailbox = self._open_mailbox(login, password, access_token)
        try:
            archive_folder = self._resolve_archive_folder(mailbox)
            copied, _ = mailbox.uid("COPY", external_id, archive_folder)
            self._ensure_ok(copied, "Не удалось скопировать письмо в архив.")
            stored, _ = mailbox.uid("STORE", external_id, "+FLAGS", "(\\Deleted)")
            self._ensure_ok(stored, "Не удалось отметить письмо для удаления из Входящих.")
            expunged, _ = mailbox.expunge()
            self._ensure_ok(expunged, "Не удалось завершить перенос письма в архив.")
        finally:
            self._close_mailbox(mailbox)

    def _open_mailbox(
        self,
        login: str,
        password: str | None = None,
        access_token: str | None = None,
    ) -> imaplib.IMAP4_SSL:
        try:
            mailbox = imaplib.IMAP4_SSL(self.host, self.port)
            if access_token:
                mailbox.authenticate("XOAUTH2", lambda _: self._build_xoauth2_payload(login, access_token))
            elif password:
                mailbox.login(login, password)
            else:
                raise MailProviderError("Для Яндекс.Почты нужны OAuth-токен или пароль приложения.")
            status, _ = mailbox.select("INBOX")
            self._ensure_ok(status, "Не удалось открыть INBOX Яндекс.Почты.")
            return mailbox
        except imaplib.IMAP4.error as exc:
            auth_type = "OAuth" if access_token else "пароль приложения"
            raise MailProviderError(f"Ошибка авторизации Яндекс.Почты через {auth_type}: {exc}") from exc

    async def _fetch_oauth_profile(self, access_token: str) -> RemoteMailboxProfile:
        async with httpx.AsyncClient(timeout=20.0) as client:
            response = await client.get(
                "https://login.yandex.ru/info",
                params={"format": "json"},
                headers={"Authorization": f"OAuth {access_token}"},
            )
        if response.status_code >= 400:
            raise MailProviderError(self._extract_error_text(response))

        payload = response.json()
        email = payload.get("default_email") or next(iter(payload.get("emails", []) or []), None)
        login = payload.get("login")
        mailbox_email = email or (f"{login}@yandex.ru" if login else None)
        if not mailbox_email:
            raise MailProviderError("Яндекс OAuth не вернул email ящика.")

        display_name = payload.get("real_name") or payload.get("display_name") or mailbox_email
        remote_id = str(payload.get("id") or login or mailbox_email)
        return RemoteMailboxProfile(
            provider=self.provider,
            email=mailbox_email,
            display_name=display_name,
            remote_account_id=remote_id,
            profile_data={"host": self.host, "auth_type": "oauth", "account": payload},
        )

    @staticmethod
    def _close_mailbox(mailbox: imaplib.IMAP4_SSL) -> None:
        try:
            mailbox.close()
        except imaplib.IMAP4.error:
            pass
        try:
            mailbox.logout()
        except imaplib.IMAP4.error:
            pass

    def _resolve_archive_folder(self, mailbox: imaplib.IMAP4_SSL) -> str:
        status, folders = mailbox.list()
        self._ensure_ok(status, "Не удалось получить список папок Яндекс.Почты.")
        folder_names = [self._extract_folder_name(item.decode("utf-8", errors="ignore")) for item in folders or []]
        for candidate in self.archive_candidates:
            if candidate in folder_names:
                return candidate
        return "Archive"

    def _parse_imap_message(self, uid: str, msg_data: list[tuple[bytes, bytes] | bytes]) -> RemoteMailMessage | None:
        raw_bytes: bytes | None = None
        flags_blob = ""
        for item in msg_data:
            if isinstance(item, tuple):
                if raw_bytes is None and isinstance(item[1], (bytes, bytearray)):
                    raw_bytes = bytes(item[1])
                flags_blob += item[0].decode("utf-8", errors="ignore")
            elif isinstance(item, bytes):
                flags_blob += item.decode("utf-8", errors="ignore")
        if raw_bytes is None:
            return None

        msg = email.message_from_bytes(raw_bytes)
        sender_name, sender_email = GmailMailProvider._parse_address(self._decode_mime_value(msg.get("From")))
        received_at = self._parse_date_header(msg.get("Date"))
        body_text = self._extract_message_body(msg)
        subject = self._decode_mime_value(msg.get("Subject"))
        preview_source = body_text or subject or ""
        preview = preview_source.strip().replace("\r", " ").replace("\n", " ")[:240] or None

        return RemoteMailMessage(
            external_id=uid,
            thread_id=msg.get("Message-ID"),
            subject=subject,
            sender_name=sender_name,
            sender_email=sender_email,
            to_recipients=GmailMailProvider._split_addresses(self._decode_mime_value(msg.get("To"))),
            cc_recipients=GmailMailProvider._split_addresses(self._decode_mime_value(msg.get("Cc"))),
            preview=preview,
            body_text=body_text,
            is_read="\\Seen" in flags_blob,
            received_at=received_at,
            web_link=None,
            raw_payload={"headers": dict(msg.items())},
        )

    @staticmethod
    def _extract_folder_name(raw_line: str) -> str:
        parts = raw_line.split(' "/" ')
        return parts[-1].strip('"') if parts else raw_line

    @staticmethod
    def _parse_date_header(value: str | None) -> datetime | None:
        if not value:
            return None
        try:
            parsed = parsedate_to_datetime(value)
            if parsed.tzinfo is None:
                return parsed.replace(tzinfo=UTC)
            return parsed.astimezone(UTC)
        except (TypeError, ValueError, IndexError):
            return None

    @staticmethod
    def _extract_message_body(message_obj) -> str | None:  # noqa: ANN001
        plain_parts: list[str] = []
        html_parts: list[str] = []
        if message_obj.is_multipart():
            for part in message_obj.walk():
                if part.get_content_maintype() == "multipart":
                    continue
                disposition = part.get("Content-Disposition", "")
                if "attachment" in disposition.casefold():
                    continue
                payload = part.get_payload(decode=True) or b""
                charset = part.get_content_charset() or "utf-8"
                try:
                    decoded = payload.decode(charset, errors="ignore")
                except LookupError:
                    decoded = payload.decode("utf-8", errors="ignore")
                if part.get_content_type() == "text/plain":
                    plain_parts.append(decoded.strip())
                elif part.get_content_type() == "text/html":
                    html_parts.append(GmailMailProvider._strip_html(decoded))
        else:
            payload = message_obj.get_payload(decode=True) or b""
            charset = message_obj.get_content_charset() or "utf-8"
            try:
                decoded = payload.decode(charset, errors="ignore")
            except LookupError:
                decoded = payload.decode("utf-8", errors="ignore")
            if message_obj.get_content_type() == "text/html":
                html_parts.append(GmailMailProvider._strip_html(decoded))
            else:
                plain_parts.append(decoded.strip())

        if plain_parts:
            return "\n\n".join(part for part in plain_parts if part).strip() or None
        if html_parts:
            return "\n\n".join(part for part in html_parts if part).strip() or None
        return None

    @staticmethod
    def _matches_query(message: RemoteMailMessage, query: str) -> bool:
        normalized = query.casefold()
        haystack = "\n".join(
            value for value in [message.subject or "", message.preview or "", message.body_text or "", message.sender_email or ""] if value
        ).casefold()
        return normalized in haystack

    @staticmethod
    def _ensure_ok(status: str, message: str) -> None:
        if status != "OK":
            raise MailProviderError(message)

    @staticmethod
    def _decode_mime_value(value: str | None) -> str | None:
        if not value:
            return value
        decoded_parts: list[str] = []
        for chunk, encoding in decode_header(value):
            if isinstance(chunk, bytes):
                try:
                    decoded_parts.append(chunk.decode(encoding or "utf-8", errors="ignore"))
                except LookupError:
                    decoded_parts.append(chunk.decode("utf-8", errors="ignore"))
            else:
                decoded_parts.append(chunk)
        return "".join(decoded_parts)

    @staticmethod
    def _build_xoauth2_payload(login: str, access_token: str) -> bytes:
        return f"user={login}\x01auth=Bearer {access_token}\x01\x01".encode("utf-8")


def get_mail_provider(provider: MailProvider) -> BaseMailProvider:
    providers: dict[MailProvider, BaseMailProvider] = {
        MailProvider.gmail: GmailMailProvider(),
        MailProvider.microsoft: MicrosoftGraphMailProvider(),
        MailProvider.yandex: YandexImapMailProvider(),
    }
    return providers[provider]
