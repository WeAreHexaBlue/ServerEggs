import discord
from discord.ext import commands

from schema import Battle

from . import attach, embed, i18n, log, misc, sku


async def battle_side(
    bot: commands.Bot,
    lines: dict,
    myloc: dict,
    egg,
    side: str,
    *,
    reveal_private: bool = False,
    max_total: int = embed.CV2_TEXT_LIMIT,
) -> dict:
    creator = await misc.get_or_fetch_user(bot, egg.creator_id)

    media, sfile, link_preview = await attach.get_media(egg, bot)

    header = embed.brand_header(lines, embed.egg_title(egg, myloc["eggn"].format(egg_id=egg.id, side=side)))
    footer = embed.brand_footer(lines)

    creator_supporter = bool(
        egg.creator_id
        and (egg.creator_public or reveal_private)
        and await sku.is_user_supporter(bot, egg.creator_id)
    )
    fields = [
        embed.egg_data_block(
            myloc,
            egg,
            creator,
            public=egg.creator_public or reveal_private,
            include_origin=False,
            supporter=creator_supporter,
        )
    ]

    preview_items = None
    fixed_texts = list(fields)
    if link_preview is not None:
        preview_items, preview_text = embed.build_link_preview_items(myloc, *link_preview)
        fixed_texts.append(preview_text)

    description = embed.fit_text(egg.text, header, footer, *fixed_texts, max_total=max_total)

    body = [f"{header}\n\n{description}" if description else header, *fields]

    container = embed.egg_container(
        embed.get_egg_color(egg),
        body,
        media,
        preview_items=preview_items,
        lines=lines,
    )

    return {
        "container": container,
        "sfile": sfile,
    }


async def build_battle_message(
    bot: commands.Bot,
    lines: dict,
    myloc: dict,
    egg_a,
    egg_b,
    *,
    intro_len: int = 0,
    reveal_private: bool = False,
) -> list[dict]:
    side_budget = max((embed.CV2_TEXT_LIMIT - intro_len - 40) // 2, 400)
    return [
        await battle_side(bot, lines, myloc, egg_a, "A", reveal_private=reveal_private, max_total=side_budget),
        await battle_side(bot, lines, myloc, egg_b, "B", reveal_private=reveal_private, max_total=side_budget),
    ]


def result_layout(
    lines: dict,
    myloc: dict,
    battle: Battle,
    *,
    steal_note: str | None = None,
) -> discord.ui.LayoutView:
    winner_id = battle.winner_id
    count_a = battle.votes_a
    count_b = battle.votes_b

    if winner_id is not None:
        color = discord.Color.gold()
        title = myloc["result_win_title"].format(egg_id=winner_id)
        description = myloc["result_win"].format(
            egg_id=winner_id,
            votes=max(count_a, count_b),
            opponent_votes=min(count_a, count_b),
        )
        if steal_note:
            description = f"{description}\n\n{steal_note}"
        elif battle.stealable_egg_id is not None:
            description = f"{description}\n\n{myloc['steal_available'].format(egg_id=battle.stealable_egg_id)}"
        elif battle.winner_already_collected:
            description = f"{description}\n\n{myloc['steal_already_owned_note']}"
    else:
        color = discord.Color.blurple()
        title = myloc["result_tie_title"]
        description = myloc["result_tie"].format(votes_a=count_a, votes_b=count_b)

    body = [f"{embed.brand_header(lines, title)}\n\n{description}"]

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(embed.egg_container(color, body, lines=lines))

    if steal_note is None and battle.stealable_egg_id is not None:
        from views.battles import BattleStealButton

        view.add_item(
            discord.ui.ActionRow(
                BattleStealButton(
                    battle.id,
                    myloc["steal_button"].format(egg_id=battle.stealable_egg_id),
                )
            )
        )

    return view


async def finalize_battle_message(bot: commands.Bot, battle: Battle):
    if battle.channel_id is None or battle.message_id is None:
        return

    locale = i18n.pick_locale(bot.locales, battle.guild_lang)
    lines = i18n.resolve_tokens(locale["lines"], i18n.token_resolvers(bot.locales, battle.guild_lang))
    myloc = bot.get_lines("battles/battle", lines)

    channel = bot.get_channel(battle.channel_id)
    if channel is None:
        try:
            channel = await bot.fetch_channel(battle.channel_id)
        except (discord.NotFound, discord.Forbidden, discord.HTTPException):
            return

    try:
        message = await channel.fetch_message(battle.message_id)
    except discord.HTTPException:
        return

    try:
        await message.edit(attachments=[], view=result_layout(lines, myloc, battle))
    except discord.HTTPException:
        pass

    try:
        await message.reply(content=myloc["finished"])
    except discord.HTTPException:
        pass


FINALIZE_BATCH_LIMIT = 10


async def finalize_due_battles(bot: commands.Bot):
    finalized, overflow = await bot.api.finalize_due_battles(FINALIZE_BATCH_LIMIT)

    if overflow:
        await log.log_error(bot, f"More than {FINALIZE_BATCH_LIMIT} battles due; finalized first {FINALIZE_BATCH_LIMIT}, remainder next tick.")

    for battle in finalized:
        await finalize_battle_message(bot, battle)
