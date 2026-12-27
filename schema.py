from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum


class Rating(StrEnum):
    SAFE = "SAFE"
    QUESTIONABLE = "QUESTIONABLE"
    EXPLICIT = "EXPLICIT"


class BattleStatus(StrEnum):
    OPEN = "OPEN"
    FINISHED = "FINISHED"


def default_ratings() -> dict:
    return {
        "normal": [Rating.SAFE, Rating.QUESTIONABLE],
        "nsfw": [Rating.SAFE, Rating.QUESTIONABLE, Rating.EXPLICIT],
    }


def default_rated_channels() -> dict:
    return {
        "safe": [],
        "questionable": [],
        "explicit": [],
    }


def _opt_int(value) -> int | None:
    if value is None or value == "":
        return None
    return int(value)


def _parse_dt(value: str | datetime | None) -> datetime | None:
    if value is None or isinstance(value, datetime):
        return value
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


@dataclass
class UploadedFile:
    filename: str
    content_type: str | None
    data: bytes


@dataclass
class EmbedPreview:
    url: str
    title: str | None = None
    description: str | None = None
    site_name: str | None = None
    author_name: str | None = None
    thumbnail_url: str | None = None
    direct_media_url: str | None = None
    fetched_at: str | None = None
    failed: bool = False

    @classmethod
    def from_api(cls, data: dict) -> "EmbedPreview":
        return cls(
            url=str(data.get("url") or ""),
            title=data.get("title"),
            description=data.get("description"),
            site_name=data.get("site_name"),
            author_name=data.get("author_name"),
            thumbnail_url=data.get("thumbnail_url"),
            direct_media_url=data.get("direct_media_url"),
            fetched_at=data.get("fetched_at"),
            failed=bool(data.get("failed", False)),
        )


@dataclass
class EggEvent:
    id: int
    name: str
    emoji: str
    accent_color: str
    tag: str
    localizations: dict[str, dict[str, str]] = field(default_factory=dict)

    @classmethod
    def from_api(cls, data: dict) -> "EggEvent":
        return cls(
            id=int(data["id"]),
            name=str(data["name"]),
            emoji=str(data["emoji"]),
            accent_color=str(data.get("accent_color") or "#f59e0b"),
            tag=str(data["tag"]),
            localizations=dict(data.get("localizations") or {}),
        )


@dataclass
class Egg:
    id: int
    text: str | None = None
    attach_path: str | None = None
    media_filename: str | None = None
    media_url: str | None = None
    attach_hash: str | None = None
    attach_link: str | None = None
    media_credit: str | None = None
    embed_preview: EmbedPreview | None = None
    lang: str = "en"
    rating: Rating = Rating.SAFE
    secret: bool = False
    eggboard: bool = False
    pending_scan: bool = False
    tags: list[str] = field(default_factory=list)
    event: EggEvent | None = None
    creator_id: int | None = None
    creator_public: bool = False
    origin_id: int | None = None
    origin_description: str | None = None
    origin_invite: str | None = None
    collections_count: int = 0
    vote_score: int = 0
    battle_wins_count: int = 0
    battle_losses_count: int = 0
    battle_ties_count: int = 0
    created_at: datetime | None = None
    edited_at: datetime | None = None

    @classmethod
    def from_api(cls, data: dict) -> "Egg":
        return cls(
            id=int(data["id"]),
            text=data.get("text"),
            attach_path=data.get("attach_path"),
            media_filename=data.get("media_filename"),
            media_url=data.get("media_url"),
            attach_hash=data.get("attach_hash"),
            attach_link=data.get("attach_link"),
            media_credit=data.get("media_credit"),
            embed_preview=EmbedPreview.from_api(data["embed_preview"]) if data.get("embed_preview") else None,
            lang=data.get("lang") or "en",
            rating=Rating(data.get("rating", Rating.SAFE)),
            secret=bool(data.get("secret", False)),
            eggboard=bool(data.get("eggboard", False)),
            pending_scan=bool(data.get("pending_scan", False)),
            tags=[str(t) for t in (data.get("tags") or [])],
            event=EggEvent.from_api(data["event"]) if data.get("event") else None,
            creator_id=_opt_int(data.get("creator_id")),
            creator_public=bool(data.get("creator_public", False)),
            origin_id=_opt_int(data.get("origin_id")),
            origin_description=data.get("origin_description"),
            origin_invite=data.get("origin_invite"),
            collections_count=int(data.get("collections_count", 0)),
            vote_score=int(data.get("vote_score", 0)),
            battle_wins_count=int(data.get("battle_wins_count", 0)),
            battle_losses_count=int(data.get("battle_losses_count", 0)),
            battle_ties_count=int(data.get("battle_ties_count", 0)),
            created_at=_parse_dt(data.get("created_at")),
            edited_at=_parse_dt(data.get("edited_at")),
        )


@dataclass
class Guild:
    id: int
    description: str | None = None
    invite: str | None = None
    lang: str = "en"
    allow_ext_lang: bool = True
    view_join_button: bool = True
    ratings: dict = field(default_factory=default_ratings)
    channel_ratings: dict = field(default_factory=default_rated_channels)
    logch: int | None = None
    battle_time: timedelta = field(default_factory=lambda: timedelta(minutes=10))
    eggboard_channel_id: int | None = None
    eggboard_threshold: int = 5
    eggboard_secret_enabled: bool = True
    eggboard_emoji: str | None = None
    effective_eggboard_emoji: str = "🥚"
    auto_drop_channel_id: int | None = None
    auto_drop_interval_hours: int | None = None
    effective_auto_drop_interval_hours: int | None = None
    boost_count: int = 0
    boost_tier: int = 0
    egg_count: int | None = None
    filtered_count: int | None = None

    @classmethod
    def from_api(cls, data: dict) -> "Guild":
        raw_ratings = data.get("ratings") or default_ratings()
        ratings = {
            "normal": [Rating(r) for r in raw_ratings.get("normal", [Rating.SAFE, Rating.QUESTIONABLE])],
            "nsfw": [Rating(r) for r in raw_ratings.get("nsfw", [Rating.SAFE, Rating.QUESTIONABLE, Rating.EXPLICIT])],
        }
        raw_ch = data.get("channel_ratings") or default_rated_channels()
        channel_ratings = {
            key: [int(cid) for cid in raw_ch.get(key, [])]
            for key in ("safe", "questionable", "explicit")
        }
        battle_us = int(data.get("battle_time_us", 600_000_000))

        return cls(
            id=int(data["id"]),
            description=data.get("description"),
            invite=data.get("invite"),
            lang=data.get("lang") or "en",
            allow_ext_lang=bool(data.get("allow_ext_lang", True)),
            view_join_button=bool(data.get("view_join_button", True)),
            ratings=ratings,
            channel_ratings=channel_ratings,
            logch=_opt_int(data.get("logch")),
            battle_time=timedelta(microseconds=battle_us),
            eggboard_channel_id=_opt_int(data.get("eggboard_channel_id")),
            eggboard_threshold=int(data.get("eggboard_threshold", 5)),
            eggboard_secret_enabled=bool(data.get("eggboard_secret_enabled", True)),
            eggboard_emoji=data.get("eggboard_emoji"),
            effective_eggboard_emoji=str(data.get("effective_eggboard_emoji") or data.get("eggboard_emoji") or "🥚"),
            auto_drop_channel_id=_opt_int(data.get("auto_drop_channel_id")),
            auto_drop_interval_hours=_opt_int(data.get("auto_drop_interval_hours")),
            effective_auto_drop_interval_hours=_opt_int(data.get("effective_auto_drop_interval_hours")),
            boost_count=int(data.get("boost_count") or 0),
            boost_tier=int(data.get("boost_tier") or 0),
            egg_count=_opt_int(data.get("egg_count")),
            filtered_count=_opt_int(data.get("filtered_count")),
        )


@dataclass
class EggboardEntry:
    id: int
    guild_id: int
    source_channel_id: int
    source_message_id: int
    board_channel_id: int
    board_message_id: int | None = None
    egg_id: int | None = None
    reaction_count: int = 0
    created_at: datetime | None = None

    @classmethod
    def from_api(cls, data: dict) -> "EggboardEntry":
        return cls(
            id=int(data["id"]),
            guild_id=int(data["guild_id"]),
            source_channel_id=int(data["source_channel_id"]),
            source_message_id=int(data["source_message_id"]),
            board_channel_id=int(data["board_channel_id"]),
            board_message_id=_opt_int(data.get("board_message_id")),
            egg_id=_opt_int(data.get("egg_id")),
            reaction_count=int(data.get("reaction_count", 0)),
            created_at=_parse_dt(data.get("created_at")),
        )


@dataclass
class User:
    id: int
    lang: str = ""
    banned: bool = False
    public: bool = True
    allow_explicit_dms: bool = False
    last_daily_at: datetime | None = None
    daily_last_claim_date: str | None = None
    daily_streak: int = 0
    daily_best_streak: int = 0
    daily_egg_id: int | None = None
    daily_egg_was_new: bool = False
    daily_reroll_date: str | None = None
    daily_freeze_week: str | None = None
    daily_freezes_used: int = 0
    daily_last_dm_date: str | None = None
    notify_web: bool = True
    notify_dm: bool = False
    notify_collections: bool = True
    notify_votes: bool = True
    notify_eggboard_secret: bool = True
    notify_battle_wins: bool = True

    @classmethod
    def from_api(cls, data: dict) -> "User":
        return cls(
            id=int(data["id"]),
            lang=data.get("lang") or "",
            banned=bool(data.get("banned", False)),
            public=bool(data.get("public", True)),
            allow_explicit_dms=bool(data.get("allow_explicit_dms", False)),
            last_daily_at=_parse_dt(data.get("last_daily_at")),
            daily_last_claim_date=data.get("daily_last_claim_date"),
            daily_streak=int(data.get("daily_streak") or 0),
            daily_best_streak=int(data.get("daily_best_streak") or 0),
            daily_egg_id=_opt_int(data.get("daily_egg_id")),
            daily_egg_was_new=bool(data.get("daily_egg_was_new", False)),
            daily_reroll_date=data.get("daily_reroll_date"),
            daily_freeze_week=data.get("daily_freeze_week"),
            daily_freezes_used=int(data.get("daily_freezes_used") or 0),
            daily_last_dm_date=data.get("daily_last_dm_date"),
            notify_web=bool(data.get("notify_web", True)),
            notify_dm=bool(data.get("notify_dm", False)),
            notify_collections=bool(data.get("notify_collections", True)),
            notify_votes=bool(data.get("notify_votes", True)),
            notify_eggboard_secret=bool(data.get("notify_eggboard_secret", True)),
            notify_battle_wins=bool(data.get("notify_battle_wins", True)),
        )


@dataclass
class Battle:
    id: int
    guild_id: int | None = None
    channel_id: int | None = None
    message_id: int | None = None
    ends_at: datetime | None = None
    status: BattleStatus = BattleStatus.OPEN
    egg_a_id: int | None = None
    egg_b_id: int | None = None
    user_a_id: int | None = None
    user_b_id: int | None = None
    user_a_public: bool = True
    user_b_public: bool = True
    winner_id: int | None = None
    winner_user_id: int | None = None
    loser_user_id: int | None = None
    stolen_egg_id: int | None = None
    stolen_at: datetime | None = None
    stealable_egg_id: int | None = None
    winner_already_collected: bool = False
    votes_a: int = 0
    votes_b: int = 0
    egg_a: Egg | None = None
    egg_b: Egg | None = None
    guild_lang: str = "en"
    showdown_date: str | None = None

    @classmethod
    def from_api(cls, data: dict) -> "Battle":
        return cls(
            id=int(data["id"]),
            guild_id=_opt_int(data.get("guild_id")),
            channel_id=_opt_int(data.get("channel_id")),
            message_id=_opt_int(data.get("message_id")),
            ends_at=_parse_dt(data.get("ends_at")),
            status=BattleStatus(data.get("status", BattleStatus.OPEN)),
            egg_a_id=_opt_int(data.get("egg_a_id")),
            egg_b_id=_opt_int(data.get("egg_b_id")),
            user_a_id=_opt_int(data.get("user_a_id")),
            user_b_id=_opt_int(data.get("user_b_id")),
            user_a_public=bool(data.get("user_a_public", True)),
            user_b_public=bool(data.get("user_b_public", True)),
            winner_id=_opt_int(data.get("winner_id")),
            winner_user_id=_opt_int(data.get("winner_user_id")),
            loser_user_id=_opt_int(data.get("loser_user_id")),
            stolen_egg_id=_opt_int(data.get("stolen_egg_id")),
            stolen_at=_parse_dt(data.get("stolen_at")),
            stealable_egg_id=_opt_int(data.get("stealable_egg_id")),
            winner_already_collected=bool(data.get("winner_already_collected", False)),
            votes_a=int(data.get("votes_a", 0)),
            votes_b=int(data.get("votes_b", 0)),
            egg_a=Egg.from_api(data["egg_a"]) if data.get("egg_a") else None,
            egg_b=Egg.from_api(data["egg_b"]) if data.get("egg_b") else None,
            guild_lang=data.get("guild_lang") or "en",
            showdown_date=data.get("showdown_date"),
        )


@dataclass
class Report:
    id: int
    egg_id: int
    reporter_id: int
    reason: str | None = None
    log_message_id: int | None = None
    created_at: datetime | None = None
    report_channel_id: int | None = None
    jump_url: str | None = None

    @classmethod
    def from_api(cls, data: dict) -> "Report":
        return cls(
            id=int(data["id"]),
            egg_id=int(data["egg_id"]),
            reporter_id=int(data["reporter_id"]),
            reason=data.get("reason"),
            log_message_id=_opt_int(data.get("log_message_id")),
            created_at=_parse_dt(data.get("created_at")),
            report_channel_id=_opt_int(data.get("report_channel_id")),
            jump_url=data.get("jump_url"),
        )


@dataclass
class Presence:
    id: int
    text: str
    code: str | None = None
    info: str | None = None
    created_at: datetime | None = None
    current: bool = False

    @classmethod
    def from_api(cls, data: dict) -> "Presence":
        return cls(
            id=int(data["id"]),
            text=data["text"],
            code=data.get("code"),
            info=data.get("info"),
            created_at=_parse_dt(data.get("created_at")),
        )


@dataclass
class EmbedHost:
    id: int
    host: str
    created_at: datetime | None = None

    @classmethod
    def from_api(cls, data: dict) -> "EmbedHost":
        return cls(
            id=int(data["id"]),
            host=data["host"],
            created_at=_parse_dt(data.get("created_at")),
        )


@dataclass
class Achievement:
    id: int
    key: str
    name: str
    emoji: str
    metric: str
    threshold: int
    description: str | None = None
    localizations: dict[str, dict[str, str]] = field(default_factory=dict)
    sort_order: int = 0
    created_at: datetime | None = None

    @classmethod
    def from_api(cls, data: dict) -> "Achievement":
        return cls(
            id=int(data["id"]),
            key=str(data["key"]),
            name=str(data["name"]),
            emoji=str(data["emoji"]),
            metric=str(data["metric"]),
            threshold=int(data["threshold"]),
            description=data.get("description"),
            localizations=dict(data.get("localizations") or {}),
            sort_order=int(data.get("sort_order", 0)),
            created_at=_parse_dt(data.get("created_at")),
        )


@dataclass
class SeasonalEvent:
    id: int
    key: str
    name: str
    emoji: str
    accent_color: str
    tag: str
    description: str | None = None
    localizations: dict[str, dict[str, str]] = field(default_factory=dict)
    starts_at: datetime | None = None
    ends_at: datetime | None = None
    status: str = "ended"
    created_at: datetime | None = None

    @classmethod
    def from_api(cls, data: dict) -> "SeasonalEvent":
        return cls(
            id=int(data["id"]),
            key=str(data["key"]),
            name=str(data["name"]),
            emoji=str(data["emoji"]),
            accent_color=str(data.get("accent_color") or "#f59e0b"),
            tag=str(data["tag"]),
            description=data.get("description"),
            localizations=dict(data.get("localizations") or {}),
            starts_at=_parse_dt(data.get("starts_at")),
            ends_at=_parse_dt(data.get("ends_at")),
            status=str(data.get("status") or "ended"),
            created_at=_parse_dt(data.get("created_at")),
        )
