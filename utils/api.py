import json as jsonlib
import os
from urllib.parse import quote, urlparse

import aiohttp
import discord

from schema import Achievement, Battle, Egg, EggboardEntry, EmbedHost, Guild, Presence, Rating, Report, SeasonalEvent, UploadedFile, User

from . import misc


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, data: dict | None = None):
        self.status = status
        self.code = code
        self.message = message
        self.data = data or {}
        super().__init__(message)


def _str_id(value: int | str | None) -> str | None:
    return str(value) if value is not None else None


class ApiClient:
    def __init__(self, bot, base_url: str | None = None, secret: str | None = None):
        self.bot = bot
        self.base_url = (base_url or os.getenv("API_URL") or "http://127.0.0.1:5173").rstrip("/")
        self.secret = secret if secret is not None else (os.getenv("BOT_API_SECRET") or "")

        if not self.secret.strip():
            raise RuntimeError("BOT_API_SECRET must be set.")

        parsed = urlparse(self.base_url)
        if parsed.scheme not in ("http", "https") or not parsed.hostname:
            raise RuntimeError(f"Invalid API_URL: {self.base_url!r}")

        if (
            parsed.scheme == "http"
            and parsed.hostname.lower() not in {"127.0.0.1", "localhost", "::1"}
            and os.getenv("ALLOW_INSECURE_API_URL") != "1"
        ):
            raise RuntimeError(
                "Non-loopback API_URL must use https:// (set ALLOW_INSECURE_API_URL=1 to override)."
            )

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.secret}"}

    async def _request(
        self,
        method: str,
        path: str,
        *,
        json: dict | None = None,
        data: aiohttp.FormData | None = None,
        params: dict[str, str] | None = None,
    ) -> dict:
        session = misc.http_session(self.bot)
        url = f"{self.base_url}{path}"

        async with session.request(
            method,
            url,
            headers=self._headers(),
            json=json,
            data=data,
            params=params,
            timeout=aiohttp.ClientTimeout(total=60),
        ) as res:
            raw = await res.text()
            try:
                payload = jsonlib.loads(raw) if raw else {}
            except ValueError:
                payload = {}

            if res.status >= 400:
                err = payload.get("error") if isinstance(payload, dict) else None
                if isinstance(err, dict):
                    code = str(err.get("code") or "api_error")
                    msg = str(err.get("message") or f"HTTP {res.status}")
                    extra = {k: v for k, v in err.items() if k not in {"code", "message"}}
                else:
                    code = "api_error"
                    msg = f"HTTP {res.status}"
                    extra = {}
                raise ApiError(res.status, code, msg, extra)

            return payload

    async def download_media(self, filename: str) -> bytes:
        session = misc.http_session(self.bot)
        url = f"{self.base_url}/api/v1/media/{quote(filename, safe='')}"

        async with session.get(url, headers=self._headers(), timeout=aiohttp.ClientTimeout(total=60)) as res:
            if res.status >= 400:
                raise ApiError(res.status, "media_fetch_failed", f"Failed to fetch media {filename}")
            return await res.read()

    # Scans
    async def resume_scans(self, wait: bool = False) -> dict:
        params = {"wait": "true"} if wait else None
        return await self._request("POST", "/api/v1/scans/resume", params=params)

    # Guilds
    async def get_guild(
        self,
        guild_id: int,
        *,
        ensure: bool = False,
        with_counts: bool = False,
    ) -> Guild | None:
        params: dict[str, str] = {}
        if ensure:
            params["ensure"] = "true"
        if with_counts:
            params["with_counts"] = "true"
        try:
            payload = await self._request("GET", f"/api/v1/guilds/{guild_id}", params=params or None)
        except ApiError as err:
            if err.status == 404:
                return None
            raise
        return Guild.from_api(payload["guild"])

    async def search_guilds(self, query: str | None = None) -> list[Guild]:
        params = {"q": query} if query else None
        payload = await self._request("GET", "/api/v1/guilds", params=params)
        return [Guild.from_api(row) for row in payload.get("guilds", [])]

    async def update_guild(self, guild_id: int, **fields) -> Guild:
        body = {}
        for key, value in fields.items():
            if key in ("logch", "eggboard_channel_id", "auto_drop_channel_id"):
                body[key] = _str_id(value)
            elif key in ("battle_time_minutes", "eggboard_threshold"):
                body[key] = int(value)
            elif key == "auto_drop_interval_hours":
                body[key] = int(value) if value is not None else None
            elif key == "ratings" and isinstance(value, dict):
                body["ratings"] = {
                    k: [r.value if isinstance(r, Rating) else str(r) for r in vals]
                    for k, vals in value.items()
                }
            elif key == "channel_ratings" and isinstance(value, dict):
                body["channel_ratings"] = {
                    k: [str(cid) for cid in vals]
                    for k, vals in value.items()
                }
            else:
                body[key] = value

        payload = await self._request("PATCH", f"/api/v1/guilds/{guild_id}", json=body)
        return Guild.from_api(payload["guild"])

    async def delete_guild(self, guild_id: int) -> bool:
        payload = await self._request("DELETE", f"/api/v1/guilds/{guild_id}")
        return bool(payload.get("deleted", False))

    async def toggle_guild_filter(self, guild_id: int, egg_id: int) -> bool:
        payload = await self._request("POST", f"/api/v1/guilds/{guild_id}/filter/{egg_id}")
        return bool(payload.get("filtered", False))

    async def get_filtered_egg_ids(self, guild_id: int) -> set[int]:
        payload = await self._request("GET", f"/api/v1/guilds/{guild_id}/filtered")
        return {int(eid) for eid in payload.get("egg_ids", [])}

    async def is_egg_filtered(self, guild_id: int, egg_id: int) -> bool:
        payload = await self._request(
            "GET",
            f"/api/v1/guilds/{guild_id}/filtered",
            params={"egg_id": str(egg_id)},
        )
        return bool(payload.get("filtered", False))

    # Eggboard
    async def get_eggboard_entry(
        self,
        guild_id: int,
        source_message_id: int,
    ) -> tuple[EggboardEntry, Egg | None] | None:
        try:
            payload = await self._request(
                "GET", f"/api/v1/guilds/{guild_id}/eggboard/{source_message_id}"
            )
        except ApiError as err:
            if err.status == 404:
                return None
            raise

        egg_data = payload.get("egg")
        return EggboardEntry.from_api(payload["entry"]), (Egg.from_api(egg_data) if egg_data else None)

    async def record_eggboard_message(
        self,
        guild_id: int,
        *,
        source_channel_id: int,
        source_message_id: int,
        board_channel_id: int,
        source_is_nsfw: bool,
        board_is_nsfw: bool,
        creator_id: int,
        reaction_count: int,
        parent_channel_id: int | None = None,
        raw_text: str | None = None,
        stripped_text: str | None = None,
        file: discord.Attachment | UploadedFile | None = None,
        link: str | None = None,
    ) -> tuple[bool, EggboardEntry, Egg | None]:
        fields = {
            "source_channel_id": str(source_channel_id),
            "parent_channel_id": _str_id(parent_channel_id),
            "source_message_id": str(source_message_id),
            "board_channel_id": str(board_channel_id),
            "source_is_nsfw": source_is_nsfw,
            "board_is_nsfw": board_is_nsfw,
            "creator_id": str(creator_id),
            "reaction_count": int(reaction_count),
            "raw_text": raw_text,
            "stripped_text": stripped_text,
            "link": link,
        }
        payload = await self._send_egg_form("POST", f"/api/v1/guilds/{guild_id}/eggboard", fields, file)
        egg_data = payload.get("egg")
        return (
            bool(payload.get("created", False)),
            EggboardEntry.from_api(payload["entry"]),
            Egg.from_api(egg_data) if egg_data else None,
        )

    async def update_eggboard_entry(
        self,
        guild_id: int,
        source_message_id: int,
        *,
        board_message_id: int | None = None,
        reaction_count: int | None = None,
    ) -> tuple[EggboardEntry, Egg | None, bool]:
        body: dict = {}
        if board_message_id is not None:
            body["board_message_id"] = str(board_message_id)
        if reaction_count is not None:
            body["reaction_count"] = int(reaction_count)

        payload = await self._request(
            "PATCH",
            f"/api/v1/guilds/{guild_id}/eggboard/{source_message_id}",
            json=body,
        )
        egg_data = payload.get("egg")
        return (
            EggboardEntry.from_api(payload["entry"]),
            Egg.from_api(egg_data) if egg_data else None,
            bool(payload.get("promoted_secret", False)),
        )

    # Users
    async def get_user(self, user_id: int, *, ensure: bool = False) -> User | None:
        params = {"ensure": "true"} if ensure else None
        try:
            payload = await self._request("GET", f"/api/v1/users/{user_id}", params=params)
        except ApiError as err:
            if err.status == 404:
                return None
            raise
        return User.from_api(payload["user"])

    async def get_user_ids(self) -> list[int]:
        payload = await self._request("GET", "/api/v1/users/ids")
        return [int(uid) for uid in payload.get("ids", [])]

    async def update_user(self, user_id: int, **fields) -> User:
        body = {}
        for key, value in fields.items():
            if key == "last_daily_at" and value is not None and not isinstance(value, str):
                body[key] = value.isoformat()
            else:
                body[key] = value
        payload = await self._request("PATCH", f"/api/v1/users/{user_id}", json=body)
        return User.from_api(payload["user"])

    async def toggle_user_ban(self, user_id: int) -> User | None:
        try:
            payload = await self._request("POST", f"/api/v1/users/{user_id}/ban")
        except ApiError as err:
            if err.status == 404:
                return None
            raise
        return User.from_api(payload["user"])

    async def get_user_stats(
        self,
        user_id: int,
        *,
        viewer_id: int | None = None,
        can_override_privacy: bool = False,
    ) -> dict:
        params: dict[str, str] = {}
        if viewer_id is not None:
            params["viewer_id"] = str(viewer_id)
        if can_override_privacy:
            params["can_override_privacy"] = "true"
        return await self._request("GET", f"/api/v1/users/{user_id}/stats", params=params or None)

    async def get_due_daily_users(self, supporter_ids: list[int], limit: int = 20) -> list[User]:
        payload = await self._request(
            "POST",
            "/api/v1/users/daily/due",
            json={"supporter_ids": [str(uid) for uid in supporter_ids], "limit": limit},
        )
        return [User.from_api(row) for row in payload.get("users", [])]

    async def claim_daily_egg(
        self,
        user_id: int,
        *,
        is_supporter: bool,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        source: str = "command",
    ) -> dict:
        body: dict = {
            "user_id": str(user_id),
            "is_supporter": bool(is_supporter),
            "is_nsfw": bool(is_nsfw),
            "source": source,
        }
        if guild_id is not None:
            body["guild_id"] = str(guild_id)
        return await self._request("POST", "/api/v1/daily/claim", json=body)

    async def reroll_daily_egg(
        self,
        user_id: int,
        *,
        is_supporter: bool,
        expected_date: str | None = None,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        source: str = "command",
    ) -> dict:
        body: dict = {
            "user_id": str(user_id),
            "is_supporter": bool(is_supporter),
            "is_nsfw": bool(is_nsfw),
            "source": source,
        }
        if expected_date is not None:
            body["expected_date"] = expected_date
        if guild_id is not None:
            body["guild_id"] = str(guild_id)
        return await self._request("POST", "/api/v1/daily/reroll", json=body)

    async def revert_daily_dm(
        self,
        user_id: int,
        *,
        egg_id: int,
        mark_dm_attempted: bool,
        previous: dict,
        claim_date: str | None = None,
    ) -> bool:
        body: dict = {
            "egg_id": int(egg_id),
            "mark_dm_attempted": bool(mark_dm_attempted),
            "previous": previous,
        }
        if claim_date:
            body["claim_date"] = claim_date
        payload = await self._request(
            "POST",
            f"/api/v1/users/{user_id}/daily/dm-revert",
            json=body,
        )
        return bool(payload.get("reverted", False))

    async def pick_fighter_egg(
        self,
        user_id: int,
        egg_id: int | None = None,
        *,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        exclude_ids: list[int] | None = None,
        target_vote_score: int | None = None,
    ) -> Egg:
        body: dict = {
            "egg_id": egg_id,
            "guild_id": _str_id(guild_id),
            "is_nsfw": is_nsfw,
            "exclude_ids": exclude_ids,
        }
        if target_vote_score is not None:
            body["target_vote_score"] = int(target_vote_score)
        payload = await self._request("POST", f"/api/v1/users/{user_id}/fight-pool", json=body)
        return Egg.from_api(payload["egg"])

    async def favorite_egg(self, user_id: int, egg_id: int) -> dict:
        return await self._request(
            "POST",
            f"/api/v1/eggs/{egg_id}/favorite",
            json={"user_id": str(user_id)},
        )

    async def unfavorite_egg(self, user_id: int, egg_id: int) -> dict:
        return await self._request(
            "DELETE",
            f"/api/v1/eggs/{egg_id}/favorite",
            params={"user_id": str(user_id)},
        )

    async def pin_showcase_egg(self, user_id: int, egg_id: int, *, is_supporter: bool) -> dict:
        return await self._request(
            "POST",
            f"/api/v1/eggs/{egg_id}/showcase",
            json={"user_id": str(user_id), "is_supporter": bool(is_supporter)},
        )

    async def unpin_showcase_egg(self, user_id: int, egg_id: int, *, is_supporter: bool) -> dict:
        return await self._request(
            "DELETE",
            f"/api/v1/eggs/{egg_id}/showcase",
            json={"user_id": str(user_id), "is_supporter": bool(is_supporter)},
        )

    async def get_user_showcase(
        self,
        user_id: int,
        *,
        viewer_id: int | None = None,
        can_override_privacy: bool = False,
        owner_is_supporter: bool | None = None,
        is_nsfw: bool = False,
        guild_id: int | None = None,
    ) -> dict:
        params: dict[str, str] = {}
        if viewer_id is not None:
            params["viewer_id"] = str(viewer_id)
        if can_override_privacy:
            params["can_override_privacy"] = "true"
        if owner_is_supporter is not None:
            params["owner_is_supporter"] = "true" if owner_is_supporter else "false"
        if is_nsfw:
            params["is_nsfw"] = "true"
        if guild_id is not None:
            params["guild_id"] = str(guild_id)
        return await self._request("GET", f"/api/v1/users/{user_id}/showcase", params=params or None)

    async def get_pending_dm_notifications(self, limit: int = 20) -> list[dict]:
        payload = await self._request(
            "GET",
            "/api/v1/notifications/dm-pending",
            params={"limit": str(limit)},
        )
        return list(payload.get("notifications") or [])

    async def mark_notification_dm_result(
        self,
        notification_id: int | str,
        *,
        sent: bool,
        failed: bool = False,
    ) -> bool:
        payload = await self._request(
            "POST",
            f"/api/v1/notifications/{notification_id}/dm-result",
            json={"sent": bool(sent), "failed": bool(failed)},
        )
        return bool(payload.get("updated", False))

    # Eggs
    async def count_eggs(self, *, include_pending: bool = False) -> int:
        params = {"include_pending": "true"} if include_pending else None
        payload = await self._request("GET", "/api/v1/eggs/count", params=params)
        return int(payload.get("count", 0))

    async def _send_egg_form(
        self,
        method: str,
        path: str,
        fields: dict,
        file: discord.Attachment | UploadedFile | None,
    ) -> dict:
        if file is not None:
            if isinstance(file, UploadedFile):
                file_bytes = file.data
            else:
                try:
                    file_bytes = await file.read()
                except discord.HTTPException as err:
                    raise ApiError(400, "could_not_scan", "Failed to read attachment.") from err
            form = aiohttp.FormData()
            form.add_field("payload", jsonlib.dumps(fields), content_type="application/json")
            form.add_field(
                "file",
                file_bytes,
                filename=file.filename or "upload.bin",
                content_type=file.content_type or "application/octet-stream",
            )
            return await self._request(method, path, data=form)

        return await self._request(method, path, json=fields)

    async def create_egg(
        self,
        *,
        creator_id: int,
        origin_id: int,
        channel_id: int | None = None,
        is_nsfw: bool = False,
        text: str | None = None,
        file: discord.Attachment | UploadedFile | None = None,
        link: str | None = None,
        media_credit: str | None = None,
        rating: Rating | None = None,
        secret: bool | None = None,
        lang: str | None = None,
        tags: list[str] | str | None = None,
    ) -> tuple[Egg, int]:
        fields = {
            "creator_id": str(creator_id),
            "origin_id": str(origin_id),
            "channel_id": _str_id(channel_id),
            "is_nsfw": is_nsfw,
            "text": text,
            "link": link,
            "media_credit": media_credit,
            "rating": rating.value if isinstance(rating, Rating) else rating,
            "secret": secret,
            "lang": lang,
        }
        if tags is not None:
            fields["tags"] = tags
        payload = await self._send_egg_form("POST", "/api/v1/eggs", fields, file)
        return Egg.from_api(payload["egg"]), int(payload.get("creator_egg_count", 0))

    async def edit_egg(
        self,
        egg_id: int,
        *,
        actor_id: int,
        can_manage: bool = False,
        bypass_channel_rating: bool = False,
        notify_log: bool = True,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        text: str | None = None,
        has_text: bool = False,
        file: discord.Attachment | UploadedFile | None = None,
        link: str | None = None,
        clear_attachment: bool = False,
        media_credit: str | None = None,
        has_media_credit: bool = False,
        rating: Rating | None = None,
        secret: bool | None = None,
        lang: str | None = None,
        tags: list[str] | str | None = None,
        has_tags: bool = False,
    ) -> Egg:
        fields: dict = {
            "actor_id": str(actor_id),
            "can_manage": can_manage,
            "bypass_channel_rating": bypass_channel_rating,
            "notify_log": notify_log,
            "guild_id": _str_id(guild_id),
            "is_nsfw": is_nsfw,
        }
        if has_text or text is not None:
            fields["text"] = text
        if link is not None:
            fields["link"] = link
        if clear_attachment:
            fields["clear_attachment"] = True
        if has_media_credit or media_credit is not None:
            fields["media_credit"] = media_credit
        if rating is not None:
            fields["rating"] = rating.value if isinstance(rating, Rating) else rating
        if secret is not None:
            fields["secret"] = secret
        if lang is not None:
            fields["lang"] = lang
        if has_tags or tags is not None:
            fields["tags"] = tags
        payload = await self._send_egg_form("PATCH", f"/api/v1/eggs/{egg_id}", fields, file)
        return Egg.from_api(payload["egg"])

    async def get_egg(
        self,
        egg_id: int,
        *,
        context: str = "default",
        guild_id: int | None = None,
        is_nsfw: bool = False,
        allow_secret: bool = False,
        skip_preview: bool = False,
    ) -> Egg:
        params: dict[str, str] = {"context": context}
        if guild_id is not None:
            params["guild_id"] = str(guild_id)
        if is_nsfw:
            params["is_nsfw"] = "true"
        if allow_secret:
            params["allow_secret"] = "true"
        if skip_preview:
            params["skip_preview"] = "true"

        payload = await self._request("GET", f"/api/v1/eggs/{egg_id}", params=params)
        return Egg.from_api(payload["egg"])

    async def fetch_egg_preview(self, egg_id: int) -> Egg:
        payload = await self._request("POST", f"/api/v1/eggs/{egg_id}/preview")
        return Egg.from_api(payload["egg"])

    async def random_egg(
        self,
        *,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        rating: Rating | None = None,
        exclude_ids: list[int] | None = None,
        secret_chance: float = 0.0,
        allowed_ratings: list[Rating] | None = None,
        collect_for_user_id: int | None = None,
    ) -> tuple[Egg | None, bool]:
        body: dict = {
            "is_nsfw": is_nsfw,
            "secret_chance": secret_chance,
        }
        if guild_id is not None:
            body["guild_id"] = str(guild_id)
        if rating is not None:
            body["rating"] = rating.value if isinstance(rating, Rating) else rating
        if exclude_ids is not None:
            body["exclude_ids"] = exclude_ids
        if allowed_ratings is not None:
            body["allowed_ratings"] = [
                r.value if isinstance(r, Rating) else str(r) for r in allowed_ratings
            ]
        if collect_for_user_id is not None:
            body["collect_for_user_id"] = str(collect_for_user_id)
        try:
            payload = await self._request("POST", "/api/v1/eggs/random", json=body)
        except ApiError as err:
            if err.code == "no_egg":
                return None, False
            raise
        egg_data = payload.get("egg")
        return (Egg.from_api(egg_data) if egg_data else None), bool(payload.get("collected", False))

    async def latest_egg(self, *, guild_id: int | None = None, is_nsfw: bool = False) -> Egg | None:
        params: dict[str, str] = {}
        if guild_id is not None:
            params["guild_id"] = str(guild_id)
        if is_nsfw:
            params["is_nsfw"] = "true"
        try:
            payload = await self._request("GET", "/api/v1/eggs/latest", params=params or None)
        except ApiError as err:
            if err.code == "no_egg":
                return None
            raise
        return Egg.from_api(payload["egg"])

    async def list_eggs(
        self,
        *,
        mode: str = "all",
        user_id: int | None = None,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        check_id: int | None = None,
        rating: Rating | None = None,
        secret: bool = False,
        tag: str | None = None,
        limit: int = 500,
        offset: int = 0,
    ) -> list[Egg]:
        params: dict[str, str] = {"mode": mode, "limit": str(limit), "offset": str(offset)}
        if user_id is not None:
            params["user_id"] = str(user_id)
        if guild_id is not None:
            params["guild_id"] = str(guild_id)
        if is_nsfw:
            params["is_nsfw"] = "true"
        if check_id is not None:
            params["check_id"] = str(check_id)
        if rating is not None:
            params["rating"] = rating.value if isinstance(rating, Rating) else str(rating)
        if secret:
            params["secret"] = "true"
        if tag and tag.strip():
            params["tag"] = tag.strip()

        payload = await self._request("GET", "/api/v1/eggs", params=params)
        return [Egg.from_api(row) for row in payload.get("eggs", [])]

    async def search_eggs(
        self,
        query: str = "",
        *,
        tag: str | None = None,
        guild_id: int | None = None,
        is_nsfw: bool = False,
        limit: int = 200,
    ) -> list[Egg]:
        params: dict[str, str] = {"limit": str(limit)}
        if query:
            params["q"] = query
        if tag and tag.strip():
            params["tag"] = tag.strip()
        if guild_id is not None:
            params["guild_id"] = str(guild_id)
        if is_nsfw:
            params["is_nsfw"] = "true"

        payload = await self._request("GET", "/api/v1/eggs/search", params=params)
        return [Egg.from_api(row) for row in payload.get("eggs", [])]

    async def vote_egg(self, egg_id: int, *, voter_id: int, value: int) -> tuple[Egg, int, int, str]:
        payload = await self._request(
            "POST",
            f"/api/v1/eggs/{egg_id}/vote",
            json={"voter_id": str(voter_id), "value": int(value)},
        )
        return (
            Egg.from_api(payload["egg"]),
            int(payload["vote_score"]),
            int(payload["my_vote"]),
            str(payload["action"]),
        )

    async def delete_egg(self, egg_id: int, *, actor_id: int, can_manage: bool = False) -> bool:
        try:
            payload = await self._request(
                "DELETE",
                f"/api/v1/eggs/{egg_id}",
                json={"actor_id": str(actor_id), "can_manage": can_manage},
            )
            return bool(payload.get("deleted", False))
        except ApiError as err:
            if err.status == 404:
                return False
            raise

    # Battles
    async def create_battle(
        self,
        *,
        guild_id: int | None,
        is_nsfw: bool = False,
        egg_a_id: int | None = None,
        egg_b_id: int | None = None,
        user_a_id: int | None = None,
        user_b_id: int | None = None,
        is_challenge: bool = False,
        allow_secret: bool = False,
        tag: str | None = None,
    ) -> Battle:
        body = {
            "guild_id": _str_id(guild_id),
            "is_nsfw": is_nsfw,
            "egg_a_id": egg_a_id,
            "egg_b_id": egg_b_id,
            "user_a_id": _str_id(user_a_id),
            "user_b_id": _str_id(user_b_id),
            "is_challenge": is_challenge,
        }
        if allow_secret:
            body["allow_secret"] = True
        if tag and tag.strip():
            body["tag"] = tag.strip()
        payload = await self._request("POST", "/api/v1/battles", json=body)
        return Battle.from_api(payload["battle"])

    async def get_battle(self, battle_id: int) -> Battle | None:
        try:
            payload = await self._request("GET", f"/api/v1/battles/{battle_id}")
        except ApiError as err:
            if err.status == 404:
                return None
            raise
        return Battle.from_api(payload["battle"])

    async def get_daily_showdown(self) -> Battle | None:
        try:
            payload = await self._request("GET", "/api/v1/battles/showdown")
        except ApiError as err:
            if err.status == 404 or err.code == "no_egg":
                return None
            raise
        return Battle.from_api(payload["battle"])

    async def update_battle_message(
        self,
        battle_id: int,
        *,
        channel_id: int,
        message_id: int,
    ) -> Battle:
        payload = await self._request(
            "PATCH",
            f"/api/v1/battles/{battle_id}",
            json={"channel_id": str(channel_id), "message_id": str(message_id)},
        )
        return Battle.from_api(payload["battle"])

    async def vote_battle(self, battle_id: int, *, voter_id: int, choice: int) -> Battle:
        payload = await self._request(
            "POST",
            f"/api/v1/battles/{battle_id}/vote",
            json={"voter_id": str(voter_id), "choice": choice},
        )
        return Battle.from_api(payload["battle"])

    async def steal_battle_egg(self, battle_id: int, *, actor_id: int) -> tuple[Battle, int, bool]:
        payload = await self._request(
            "POST",
            f"/api/v1/battles/{battle_id}/steal",
            json={"actor_id": str(actor_id)},
        )
        return (
            Battle.from_api(payload["battle"]),
            int(payload["stolen_egg_id"]),
            bool(payload.get("removed_from_loser", True)),
        )

    async def finalize_due_battles(self, limit: int = 10) -> tuple[list[Battle], bool]:
        payload = await self._request("POST", "/api/v1/battles/finalize-due", json={"limit": limit})
        battles = [Battle.from_api(row) for row in payload.get("finalized", [])]
        return battles, bool(payload.get("overflow", False))

    async def delete_battle(self, battle_id: int) -> bool:
        try:
            payload = await self._request("DELETE", f"/api/v1/battles/{battle_id}")
            return bool(payload.get("deleted", False))
        except ApiError as err:
            if err.status == 404:
                return False
            raise

    # Reports
    async def create_report(self, *, egg_id: int, reporter_id: int, reason: str | None) -> Report:
        payload = await self._request(
            "POST",
            "/api/v1/reports",
            json={"egg_id": egg_id, "reporter_id": str(reporter_id), "reason": reason},
        )
        return Report.from_api(payload["report"])

    async def get_report(self, report_id: int) -> tuple[Report, Egg] | None:
        try:
            payload = await self._request("GET", f"/api/v1/reports/{report_id}")
        except ApiError as err:
            if err.status == 404:
                return None
            raise
        return Report.from_api(payload["report"]), Egg.from_api(payload["egg"])

    async def get_oldest_report(self) -> Report | None:
        payload = await self._request("GET", "/api/v1/reports/oldest")
        data = payload.get("report")
        return Report.from_api(data) if data else None

    async def resolve_reports(
        self,
        *,
        actor_id: int,
        action: str,
        report_id: int | None = None,
        egg_id: int | None = None,
        rating: Rating | None = None,
        lang: str | None = None,
    ) -> dict:
        body: dict = {
            "actor_id": str(actor_id),
            "action": action,
            "report_id": _str_id(report_id),
            "egg_id": egg_id,
            "rating": rating.value if isinstance(rating, Rating) else rating,
            "lang": lang,
        }
        return await self._request("POST", "/api/v1/reports/resolve", json=body)

    # Leaderboards
    async def get_leaderboard(
        self,
        category: str,
        *,
        limit: int = 15,
        self_id: int | None = None,
    ) -> dict:
        params: dict[str, str] = {"limit": str(limit)}
        if self_id is not None:
            params["self_id"] = str(self_id)
        return await self._request("GET", f"/api/v1/leaderboards/{category}", params=params)

    # Presences
    async def list_presences(self) -> list[Presence]:
        payload = await self._request("GET", "/api/v1/presences")
        return [Presence.from_api(row) for row in payload.get("presences", [])]

    async def create_presence(
        self,
        *,
        text: str,
        code: str | None = None,
        info: str | None = None,
    ) -> Presence:
        payload = await self._request(
            "POST",
            "/api/v1/presences",
            json={"text": text, "code": code, "info": info},
        )
        return Presence.from_api(payload["presence"])

    async def delete_presence(self, presence_id: int) -> bool:
        try:
            payload = await self._request("DELETE", f"/api/v1/presences/{presence_id}")
            return bool(payload.get("deleted", False))
        except ApiError as err:
            if err.status == 404:
                return False
            raise

    # Embed hosts
    async def list_embed_hosts(self) -> list[EmbedHost]:
        payload = await self._request("GET", "/api/v1/embed-hosts")
        return [EmbedHost.from_api(row) for row in payload.get("embed_hosts", [])]

    async def add_embed_host(self, host: str) -> EmbedHost:
        payload = await self._request("POST", "/api/v1/embed-hosts", json={"host": host})
        return EmbedHost.from_api(payload["embed_host"])

    async def remove_embed_host(self, host: str) -> str:
        payload = await self._request("DELETE", f"/api/v1/embed-hosts/{quote(host, safe='')}")
        return str(payload["host"])

    # Server Boosts & Auto-Drop
    async def get_guild_boost(self, guild_id: int) -> dict:
        payload = await self._request("GET", f"/api/v1/guilds/{guild_id}/boosts")
        return payload.get("boost") or {}

    async def get_active_guild_boost_tiers(self) -> dict[int, int]:
        payload = await self._request("GET", "/api/v1/guilds/boosts/active")
        tiers = payload.get("tiers") or {}
        return {int(gid): int(tier) for gid, tier in tiers.items()}

    async def get_user_boost(self, user_id: int, *, is_supporter: bool | None = None) -> dict | None:
        params = {}
        if is_supporter is not None:
            params["is_supporter"] = "true" if is_supporter else "false"
        payload = await self._request("GET", f"/api/v1/users/{user_id}/boost", params=params or None)
        return payload.get("boost")

    async def set_user_boost(
        self,
        user_id: int,
        guild_id: int,
        *,
        is_supporter: bool,
        bot_in_old_guild: bool,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/v1/users/{user_id}/boost",
            json={
                "guild_id": str(guild_id),
                "is_supporter": bool(is_supporter),
                "bot_in_old_guild": bool(bot_in_old_guild),
            },
        )

    async def remove_user_boost(self, user_id: int) -> dict:
        return await self._request("DELETE", f"/api/v1/users/{user_id}/boost")

    async def get_due_auto_drops(self, limit: int = 20) -> list[dict]:
        payload = await self._request(
            "POST",
            "/api/v1/guilds/auto-drops/due",
            json={"limit": int(limit)},
        )
        return list(payload.get("due") or [])

    async def mark_auto_drop_sent(self, guild_id: int) -> None:
        await self._request("POST", f"/api/v1/guilds/{guild_id}/auto-drop/mark")

    async def claim_auto_drop_egg(
        self,
        egg_id: int,
        *,
        user_id: int,
        message_id: int,
        guild_id: int,
    ) -> dict:
        return await self._request(
            "POST",
            f"/api/v1/eggs/{egg_id}/collect",
            json={
                "user_id": str(user_id),
                "message_id": str(message_id),
                "guild_id": str(guild_id),
            },
        )

    # Achievements
    async def list_achievements(self) -> list[Achievement]:
        payload = await self._request("GET", "/api/v1/achievements")
        return [Achievement.from_api(row) for row in payload.get("achievements", [])]

    async def create_achievement(
        self,
        *,
        name: str,
        emoji: str,
        metric: str,
        threshold: int,
        description: str | None = None,
        key: str | None = None,
        sort_order: int | None = None,
    ) -> Achievement:
        body: dict = {
            "name": name,
            "emoji": emoji,
            "metric": metric,
            "threshold": int(threshold),
            "description": description,
        }
        if key is not None:
            body["key"] = key
        if sort_order is not None:
            body["sort_order"] = int(sort_order)
        payload = await self._request("POST", "/api/v1/achievements", json=body)
        return Achievement.from_api(payload["achievement"])

    async def update_achievement(self, achievement_id: int, **fields) -> Achievement:
        payload = await self._request(
            "PATCH", f"/api/v1/achievements/{achievement_id}", json=fields
        )
        return Achievement.from_api(payload["achievement"])

    async def delete_achievement(self, achievement_id: int) -> bool:
        try:
            payload = await self._request("DELETE", f"/api/v1/achievements/{achievement_id}")
            return bool(payload.get("deleted", False))
        except ApiError as err:
            if err.status == 404:
                return False
            raise

    # Seasonal Events
    async def list_events(self, *, active_only: bool = False) -> list[SeasonalEvent]:
        params = {"active": "true"} if active_only else None
        payload = await self._request("GET", "/api/v1/events", params=params)
        return [SeasonalEvent.from_api(row) for row in payload.get("events", [])]

    async def create_event(
        self,
        *,
        name: str,
        emoji: str,
        tag: str,
        window: str,
        accent_color: str | None = None,
        description: str | None = None,
        key: str | None = None,
    ) -> SeasonalEvent:
        body: dict = {
            "name": name,
            "emoji": emoji,
            "tag": tag,
            "window": window,
            "description": description,
        }
        if accent_color:
            body["accent_color"] = accent_color
        if key:
            body["key"] = key
        payload = await self._request("POST", "/api/v1/events", json=body)
        return SeasonalEvent.from_api(payload["event"])

    async def update_event(self, event_id: int, **fields) -> SeasonalEvent:
        payload = await self._request("PATCH", f"/api/v1/events/{event_id}", json=fields)
        return SeasonalEvent.from_api(payload["event"])

    async def delete_event(self, event_id: int) -> bool:
        try:
            payload = await self._request("DELETE", f"/api/v1/events/{event_id}")
            return bool(payload.get("deleted", False))
        except ApiError as err:
            if err.status == 404:
                return False
            raise

    async def get_event_leaderboard(self, event_id: int, *, limit: int = 10) -> dict | None:
        try:
            return await self._request(
                "GET",
                f"/api/v1/events/{event_id}/leaderboard",
                params={"limit": str(limit)},
            )
        except ApiError as err:
            if err.status == 404:
                return None
            raise
