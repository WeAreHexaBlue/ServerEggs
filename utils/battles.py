import discord
from discord.ext import commands

from schema import Battle

from . import attach, embed, i18n, log, misc


async def battle_side(bot: commands.Bot, lines: dict, myloc: dict, egg, side: str) -> dict:
    creator = await misc.get_or_fetch_user(bot, egg.creator_id)

    media, sfile, extrafile, extralink = await attach.get_media(egg, bot)

    header = embed.brand_header(lines, embed.egg_title(egg, myloc["eggn"].format(egg_id=egg.id, side=side)))
    footer = embed.brand_footer(lines)

    if creator is not None:
        value = misc.format_user_display(creator, username=creator.name)
    else:
        value = myloc["unknown_creator"].format(user_id=egg.creator_id)

    fields = [f"### {myloc['creator']}\n{value}"]
    credit_block = embed.egg_credit_block(myloc, egg)
    if credit_block is not None:
        fields.append(credit_block)

    description = embed.fit_text(egg.text, header, footer, *fields)

    body = [f"{header}\n\n{description}" if description else header, *fields]

    container = embed.egg_container(embed.get_egg_color(egg), body, media, lines=lines)

    return {
        "container": container,
        "sfile": sfile,
        "vfile": extrafile,
        "vlink": extralink,
    }


async def build_battle_message(bot: commands.Bot, lines: dict, myloc: dict, egg_a, egg_b) -> list[dict]:
    return [await battle_side(bot, lines, myloc, egg_a, "A"), await battle_side(bot, lines, myloc, egg_b, "B")]


def result_layout(lines: dict, myloc: dict, winner_id: int | None, count_a: int, count_b: int) -> discord.ui.LayoutView:
    if winner_id is not None:
        color = discord.Color.gold()
        title = myloc["result_win_title"].format(egg_id=winner_id)
        description = myloc["result_win"].format(
            egg_id=winner_id,
            votes=max(count_a, count_b),
            opponent_votes=min(count_a, count_b),
        )
    else:
        color = discord.Color.blurple()
        title = myloc["result_tie_title"]
        description = myloc["result_tie"].format(votes_a=count_a, votes_b=count_b)

    body = [f"{embed.brand_header(lines, title)}\n\n{description}"]

    view = discord.ui.LayoutView(timeout=None)
    view.add_item(embed.egg_container(color, body, lines=lines))

    return view


async def finalize_battle_message(bot: commands.Bot, battle: Battle):
    if battle.channel_id is None or battle.message_id is None:
        return

    locale = i18n.pick_locale(bot.locales, battle.guild_lang)
    lines = i18n.resolve_tokens(locale["lines"], i18n.token_resolvers(bot.locales, battle.guild_lang))
    myloc = bot.get_lines("battles/battle", lines)

    channel = bot.get_channel(battle.channel_id)
    if channel is None:
        return

    try:
        message = await channel.fetch_message(battle.message_id)
    except discord.HTTPException:
        return

    try:
        await message.edit(view=result_layout(lines, myloc, battle.winner_id, battle.votes_a, battle.votes_b))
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
