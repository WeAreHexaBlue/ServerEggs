import discord
from discord.ext import commands

from schema import EmbedPreview, Rating

from . import attach, misc
from .i18n import BRAND, brand_values, icon_url

HEADER_EMOJI = BRAND["emojis"]["header"]
FOOTER_EMOJI = BRAND["emojis"]["footer"]

CV2_TEXT_LIMIT = 4000


def egg_title(egg, base: str) -> str:
    if egg.rating == Rating.EXPLICIT:
        marker = "🌶️"
    elif egg.rating == Rating.QUESTIONABLE:
        marker = "⚠️"
    else:
        marker = ""

    return base + (" ⭐" if egg.secret else " ") + marker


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
    color = discord.Color.blurple()

    if egg.secret and egg.rating == Rating.EXPLICIT:
        color = discord.Color.fuchsia()
    elif egg.secret:
        color = discord.Color.gold()
    elif egg.rating == Rating.EXPLICIT:
        color = discord.Color.red()
    elif egg.rating == Rating.QUESTIONABLE:
        color = discord.Color.orange()

    return color


def brand_header(lines: dict | None = None, title: str = "") -> str:
    author = lines["embed"]["author"] if lines else BRAND["name"]

    prefix = f"{HEADER_EMOJI} " if HEADER_EMOJI else ""
    header = f"{prefix}**{author}**"
    return f"{header}\n# {title}" if title else header


def brand_footer(lines: dict | None = None) -> str:
    footer = lines["embed"]["footer"] if lines else brand_values()["footer"]

    prefix = f"{FOOTER_EMOJI}  " if FOOTER_EMOJI else ""
    return f"-# {prefix}{footer}"


def fit_text(description: str | None, *fixed: str) -> str | None:
    if not description:
        return None

    budget = max(CV2_TEXT_LIMIT - sum(len(text) for text in fixed) - len(fixed), 0)

    if len(description) <= budget:
        return description

    return description[:budget] + "…"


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
    author = " ".join(preview.author_name.split()).strip() if preview and preview.author_name else None
    if author == "@":
        author = None
    author_needle = author.lstrip("@").lower() if author else ""
    include_author = bool(author and author_needle and author_needle not in raw_title.lower())

    meta_parts: list[str] = []
    if preview and preview.site_name:
        meta_parts.append(f"**{discord.utils.escape_markdown(preview.site_name)}**")
    if include_author and author:
        meta_parts.append(discord.utils.escape_markdown(author))
    if meta_parts:
        preview_lines.append(f"-# {' · '.join(meta_parts)}")

    title_link = f"**[{escape_markdown_link_label(raw_title)}]({escape_markdown_link_url(url)})**"
    preview_lines.append(title_link)

    if preview and preview.description:
        desc = " ".join(preview.description.split())
        if len(desc) > 160:
            desc = f"{desc[:159]}…"
        if desc and desc != preview.title:
            preview_lines.append(f"-# {discord.utils.escape_markdown(desc)}")

    text = "\n".join(preview_lines)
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
    body: list[str],
    media=None,
    *,
    preview_items: list[discord.ui.Item] | None = None,
    lines: dict | None = None,
) -> discord.ui.Container:
    container = discord.ui.Container(accent_color=color)

    for text in body:
        container.add_item(discord.ui.TextDisplay(text))

    if preview_items:
        for item in preview_items:
            container.add_item(item)

    if media is not None:
        container.add_item(discord.ui.MediaGallery(media))

    container.add_item(discord.ui.TextDisplay(brand_footer(lines)))

    return container


def egg_creator_value(myloc: dict, egg, creator, *, public=False, include_id=False) -> str:
    if creator is not None:
        return misc.format_user_display(
            creator,
            username=creator.name if public or include_id else None,
            user_id=creator.id if include_id else None,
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
) -> str:
    creator_value = egg_creator_value(myloc, egg, creator, public=public, include_id=include_id)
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
        if include_origin:
            lines.append("")
        lines.append(f"**{myloc['media_credit']}**: {egg.media_credit}")

    return "\n".join(lines)


def egg_stats_block(myloc: dict, egg, *, collected: bool = False) -> str:
    collections_line = f"* **{myloc['collections_label']}**: {egg.collections_count}"
    if collected:
        collections_line += f" {myloc['new_to_you']}"

    battles_record = myloc["battles_record"].format(
        wins=egg.battle_wins_count,
        losses=egg.battle_losses_count,
        ties=egg.battle_ties_count,
    )
    battles_line = f"* **{myloc['battles_label']}**: {battles_record}"

    return "\n".join([f"### {myloc['stats_heading']}", collections_line, battles_line])


async def get_egg_layout(
    bot: commands.Bot,
    lines: dict,
    egg,
    creator: discord.User | None = None,
    collected=False,
    include_id=False,
    *,
    title: str | None = None,
    created: bool = False,
    intro: str | None = None
) -> tuple[discord.ui.Container, discord.File | None]:
    myloc = bot.get_lines("eggs/send", lines)

    if creator is None:
        creator = await misc.get_or_fetch_user(bot, egg.creator_id)

    origin = bot.get_guild(egg.origin_id) if egg.origin_id else None

    media, sfile, link_preview = await attach.get_media(egg, bot)

    fields = [
        egg_data_block(
            myloc,
            egg,
            creator,
            origin,
            public=egg.creator_public,
            include_id=include_id,
            include_origin=not created,
        )
    ]

    if not created:
        fields.append(egg_stats_block(myloc, egg, collected=collected))

    preview_items = None
    fixed_texts = [*([intro] if intro else []), *fields]
    if link_preview is not None:
        preview_items, preview_text = build_link_preview_items(myloc, *link_preview)
        fixed_texts.append(preview_text)

    if title is None:
        title = egg_title(egg, myloc["eggn"].format(egg_id=egg.id))

    header = brand_header(lines, title)
    footer = brand_footer(lines)

    description = fit_text(egg.text, header, footer, *fixed_texts)

    body = [intro] if intro else []
    body += [f"{header}\n\n{description}" if description else header, *fields]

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
