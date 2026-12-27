import re

import discord
from discord.ext import commands

from schema import EmbedPreview, Rating

from . import attach, misc, sku
from .i18n import BRAND, LINKS, brand_values, icon_url

HEADER_EMOJI = BRAND["emojis"]["header"]
FOOTER_EMOJI = BRAND["emojis"]["footer"]

CV2_TEXT_LIMIT = 4000
EGG_STATS_COMPONENT_ID = 5000
EGGBOARD_HEADER_COMPONENT_ID = 5001
AUTO_DROP_HEADER_COMPONENT_ID = 5002
EGGBOARD_ACCENT_COLOR = 0x1ABC9C
EGGBOARD_SECRET_ACCENT_COLOR = 0x00E5FF
_VOTE_LINE_RE = re.compile(r"^(\*\s+\*\*.+?\*\*:\s*)-?\d+(\s*)$")
_EVENT_HEX_RE = re.compile(r"^#?([0-9a-fA-F]{6})$")


def _parse_hex_color(raw: str | None) -> discord.Color | None:
    if not raw:
        return None
    match = _EVENT_HEX_RE.match(raw.strip())
    if not match:
        return None
    return discord.Color(int(match.group(1), 16))


def egg_title(egg, base: str) -> str:
    badges: list[str] = []
    if getattr(egg, "eggboard", False):
        badges.append("🍳")
    if getattr(egg, "secret", False):
        badges.append("⭐")
    if egg.rating == Rating.EXPLICIT:
        badges.append("🌶️")
    elif egg.rating == Rating.QUESTIONABLE:
        badges.append("⚠️")
    event = getattr(egg, "event", None)
    event_emoji = (getattr(event, "emoji", None) or "").strip() if event is not None else ""
    if event_emoji:
        badges.append(event_emoji)

    return f"{base} {' '.join(badges)}" if badges else base


def brand_embed(e: discord.Embed, lines: dict | None = None):
    if lines is None:
        lines = {
            "embed": {
                "author": BRAND["name"],
                "footer": brand_values()["footer"]
            }
        }

    e.set_author(name=lines["embed"]["author"], icon_url=icon_url("author"))
    e.set_footer(text=lines["embed"]["footer"], icon_url=icon_url("footer"))


def get_egg_color(egg):
    if egg.secret and egg.rating == Rating.EXPLICIT:
        return discord.Color.fuchsia()
    if egg.secret and getattr(egg, "eggboard", False):
        return discord.Color(EGGBOARD_SECRET_ACCENT_COLOR)
    if egg.secret:
        return discord.Color.gold()
    if egg.rating == Rating.EXPLICIT:
        return discord.Color.red()
    event = getattr(egg, "event", None)
    event_color = _parse_hex_color(getattr(event, "accent_color", None)) if event is not None else None
    if event_color is not None:
        if getattr(egg, "eggboard", False):
            return discord.Color(EGGBOARD_ACCENT_COLOR)
        return event_color
    if egg.rating == Rating.QUESTIONABLE:
        return discord.Color.orange()
    if getattr(egg, "eggboard", False):
        return discord.Color(EGGBOARD_ACCENT_COLOR)

    return discord.Color.blurple()


def update_card_title_for_egg(content: str, egg, base_title: str) -> str | None:
    lines = content.splitlines()
    new_heading = f"# {egg_title(egg, base_title)}"
    for idx, line in enumerate(lines):
        if line.startswith("# "):
            if line == new_heading:
                return None
            lines[idx] = new_heading
            return "\n".join(lines)
    return None


def eggboard_header_text(reaction_count: int, source_channel_id: int, emoji: str = "🥚") -> str:
    return f"{emoji or '🥚'} **{reaction_count}** · <#{source_channel_id}>"


def egg_web_url(egg_id: int) -> str:
    return f"{LINKS['website']}/eggs/{egg_id}"


def battle_web_url(battle_id: int) -> str:
    return f"{LINKS['website']}/battles/{battle_id}"


def title_section(header: str, web_url: str | None) -> str | discord.ui.Section:
    if not web_url:
        return header
    return discord.ui.Section(
        discord.ui.TextDisplay(header),
        accessory=discord.ui.Button(emoji="🌐", url=web_url),
    )


def brand_header(lines: dict | None = None, title: str = "") -> str:
    author = lines["embed"]["author"] if lines else BRAND["name"]

    prefix = f"{HEADER_EMOJI} " if HEADER_EMOJI else ""
    header = f"{prefix}**{author}**"
    return f"{header}\n# {title}" if title else header


def brand_footer(lines: dict | None = None) -> str:
    footer = lines["embed"]["footer"] if lines else brand_values()["footer"]

    prefix = f"{FOOTER_EMOJI}  " if FOOTER_EMOJI else ""
    return f"-# {prefix}{footer}"


def fit_text(description: str | None, *fixed: str, max_total: int = CV2_TEXT_LIMIT) -> str | None:
    if not description:
        return None

    budget = max_total - sum(len(text) for text in fixed) - (len(fixed) * 2) - 4
    if budget <= 0:
        return None

    if len(description) <= budget:
        return description

    if budget == 1:
        return "…"

    return description[: budget - 1] + "…"


def escape_markdown_link_label(text: str) -> str:
    return discord.utils.escape_markdown(text).replace("[", "\\[").replace("]", "\\]")


def escape_markdown_link_url(url: str) -> str:
    return url.replace(" ", "%20").replace("(", "%28").replace(")", "%29")


def build_link_preview_items(
    myloc: dict,
    url: str,
    preview: EmbedPreview | None,
) -> tuple[list[discord.ui.Item], str]:
    preview_lines: list[str] = []

    raw_title = (preview.title if preview and preview.title else None) or attach.normalize_host(url) or url
    if len(raw_title) > 200:
        raw_title = f"{raw_title[:199]}…"
    author = " ".join(preview.author_name.split()).strip() if preview and preview.author_name else None
    if author == "@":
        author = None
    if author and len(author) > 80:
        author = f"{author[:79]}…"
    author_needle = author.lstrip("@").lower() if author else ""
    include_author = bool(author and author_needle and author_needle not in raw_title.lower())

    meta_parts: list[str] = []
    if preview and preview.site_name:
        site_name = " ".join(preview.site_name.split()).strip()
        if len(site_name) > 80:
            site_name = f"{site_name[:79]}…"
        if site_name:
            meta_parts.append(f"**{discord.utils.escape_markdown(site_name)}**")
    if include_author and author:
        meta_parts.append(discord.utils.escape_markdown(author))
    if meta_parts:
        preview_lines.append(f"-# {' · '.join(meta_parts)}")

    safe_url = escape_markdown_link_url(url)
    if len(safe_url) <= 300:
        title_link = f"**[{escape_markdown_link_label(raw_title)}]({safe_url})**"
    else:
        title_link = f"**{escape_markdown_link_label(raw_title)}**"
    preview_lines.append(title_link)

    if preview and preview.description:
        desc = " ".join(preview.description.split())
        if len(desc) > 160:
            desc = f"{desc[:159]}…"
        if desc and desc != preview.title:
            preview_lines.append(f"-# {discord.utils.escape_markdown(desc)}")

    text = "\n".join(preview_lines)
    if len(text) > 600:
        text = f"{text[:599]}…"
    items: list[discord.ui.Item] = [
        discord.ui.Separator(visible=True, spacing=discord.SeparatorSpacing.small)
    ]

    if len(url) <= 512:
        items.append(
            discord.ui.Section(
                discord.ui.TextDisplay(text),
                accessory=discord.ui.Button(label=myloc["open_link"], url=url),
            )
        )
    else:
        items.append(discord.ui.TextDisplay(text))

    return items, text


def egg_container(
    color: discord.Color,
    body: list[str | discord.ui.Item],
    media=None,
    *,
    preview_items: list[discord.ui.Item] | None = None,
    lines: dict | None = None,
) -> discord.ui.Container:
    container = discord.ui.Container(accent_color=color)

    for entry in body:
        container.add_item(entry if isinstance(entry, discord.ui.Item) else discord.ui.TextDisplay(entry))

    if preview_items:
        for item in preview_items:
            container.add_item(item)

    if media is not None:
        container.add_item(discord.ui.MediaGallery(media))

    container.add_item(discord.ui.TextDisplay(brand_footer(lines)))

    return container


def egg_creator_value(
    myloc: dict,
    egg,
    creator,
    *,
    public=False,
    include_id=False,
    supporter=False,
) -> str:
    if creator is not None:
        return misc.format_user_display(
            creator,
            username=creator.name if public or include_id else None,
            user_id=creator.id if include_id else None,
            supporter=bool(supporter and (public or include_id)),
        )

    return myloc["unknown_creator"].format(user_id=egg.creator_id or "")


def egg_data_block(
    myloc: dict,
    egg,
    creator,
    origin=None,
    *,
    public: bool = False,
    include_id: bool = False,
    include_origin: bool = True,
    supporter: bool = False,
) -> str:
    creator_value = egg_creator_value(
        myloc,
        egg,
        creator,
        public=public,
        include_id=include_id,
        supporter=supporter,
    )
    lines = [
        f"### {myloc['data_heading']}",
        f"**{myloc['creator_label']}**: {creator_value}",
    ]

    if include_origin:
        if origin is None:
            lines.append(f"**{myloc['server_label']}**: {myloc['unknown_origin'].format(guild_id=egg.origin_id or '')}")
        else:
            lines.append(f"**{myloc['server_label']}**:")
            lines.append(f"- **{myloc['origin_name']}**: {discord.utils.escape_markdown(origin.name)}")
            if egg.origin_description:
                lines.append(f"- **{myloc['origin_desc']}**: {egg.origin_description}")

    if getattr(egg, "media_credit", None):
        lines.append(f"**{myloc['media_credit']}**: {egg.media_credit}")

    tags = getattr(egg, "tags", None) or []
    if tags:
        lines.append(f"**{myloc.get('tags_label', 'Tags')}**: " + " ".join(f"`#{t}`" for t in tags))

    return "\n".join(lines)


def egg_link_buttons(
    myloc: dict,
    egg,
    guild,
    creator: discord.User | None,
    *,
    reveal_private: bool = False,
) -> list[discord.ui.Button]:
    buttons: list[discord.ui.Button] = []

    origin_invite = egg.origin_invite if egg.origin_id else None
    if (
        origin_invite is not None
        and len(origin_invite) <= 512
        and origin_invite.startswith(
            ("https://discord.gg/", "https://discord.com/invite/", "https://discordapp.com/invite/")
        )
        and (guild.view_join_button if guild else True)
    ):
        buttons.append(
            discord.ui.Button(
                label=myloc["button"]["origin"],
                url=origin_invite,
            )
        )

    if creator is not None and egg.creator_id is not None and (egg.creator_public or reveal_private):
        buttons.append(
            discord.ui.Button(
                label=myloc["button"]["creator"],
                url=f"https://discord.com/users/{creator.id}",
            )
        )

    return buttons


def egg_stats_block(myloc: dict, egg, *, collected: bool = False) -> str:
    votes_line = f"* **{myloc['votes_label']}**: {egg.vote_score}"
    collections_line = f"* **{myloc['collections_label']}**: {egg.collections_count}"
    if collected:
        collections_line += f" {myloc['new_to_you']}"

    battles_record = myloc["battles_record"].format(
        wins=egg.battle_wins_count,
        losses=egg.battle_losses_count,
        ties=egg.battle_ties_count,
    )
    battles_line = f"* **{myloc['battles_label']}**: {battles_record}"

    return "\n".join([f"### {myloc['stats_heading']}", votes_line, collections_line, battles_line])


def update_stats_vote_score(content: str, vote_score: int) -> str | None:
    lines = content.splitlines()
    if len(lines) < 2:
        return None

    match = _VOTE_LINE_RE.match(lines[1])
    if match is None:
        return None

    lines[1] = f"{match.group(1)}{vote_score}{match.group(2)}"
    return "\n".join(lines)


async def get_egg_layout(
    bot: commands.Bot,
    lines: dict,
    egg,
    creator: discord.User | None = None,
    collected=False,
    include_id=False,
    *,
    guild=None,
    include_links: bool = False,
    title: str | None = None,
    created: bool = False,
    intro: str | None = None,
    reveal_private: bool = False,
    max_total: int = CV2_TEXT_LIMIT,
) -> tuple[discord.ui.Container, discord.File | None]:
    myloc = bot.get_lines("eggs/send", lines)

    if creator is None:
        creator = await misc.get_or_fetch_user(bot, egg.creator_id)

    origin = bot.get_guild(egg.origin_id) if egg.origin_id else None

    media, sfile, link_preview = await attach.get_media(egg, bot)

    creator_supporter = bool(
        egg.creator_id
        and (egg.creator_public or reveal_private or include_id)
        and await sku.is_user_supporter(bot, egg.creator_id)
    )
    data_text = egg_data_block(
        myloc,
        egg,
        creator,
        origin,
        public=egg.creator_public or reveal_private,
        include_id=include_id,
        include_origin=not created,
        supporter=creator_supporter,
    )
    link_buttons = (
        egg_link_buttons(myloc, egg, guild, creator, reveal_private=reveal_private)
        if (include_links and not created)
        else []
    )
    stats_text = egg_stats_block(myloc, egg, collected=collected) if not created else None

    preview_items = None
    fixed_texts = [*([intro] if intro else []), data_text, *([stats_text] if stats_text else [])]
    if link_preview is not None:
        preview_items, preview_text = build_link_preview_items(myloc, *link_preview)
        fixed_texts.append(preview_text)

    if title is None:
        title = egg_title(egg, myloc["eggn"].format(egg_id=egg.id))

    header = brand_header(lines, title)
    footer = brand_footer(lines)

    description = fit_text(egg.text, header, footer, *fixed_texts, max_total=max_total)

    body: list[str | discord.ui.Item] = [intro] if intro else []
    if include_links and not created:
        body.append(title_section(header, egg_web_url(egg.id)))
        if description:
            body.append(description)
    else:
        body.append(f"{header}\n\n{description}" if description else header)
    body.append(data_text)
    if link_buttons:
        body.append(discord.ui.ActionRow(*link_buttons))
    if stats_text is not None:
        body.append(discord.ui.TextDisplay(stats_text, id=EGG_STATS_COMPONENT_ID))

    return (
        egg_container(
            get_egg_color(egg),
            body,
            media,
            preview_items=preview_items,
            lines=lines,
        ),
        sfile,
    )
