import asyncio

from discord.ext import commands

from . import misc

CREDITS = {
    "programming": [450678229192278036],
    "localization": {
        "de": [512242962407882752],
        "en": [450678229192278036],
        "es": [643458237991092226, 966753405219504159],
        "it": [450678229192278036],
        "nl": [391262221457424405],
    },
}

async def credit_name(bot: commands.Bot, uid: int) -> str | None:
    user = await misc.get_or_fetch_user(bot, uid)

    if user is None:
        return None

    return misc.format_user_display(user, username=user.name)

async def render_credits(bot: commands.Bot, roles: dict, locales: dict) -> str:
    unique_uids: list[int] = []
    seen: set[int] = set()
    for entries in CREDITS.values():
        groups = entries.values() if isinstance(entries, dict) else (entries,)
        for group in groups:
            for uid in group:
                if uid not in seen:
                    seen.add(uid)
                    unique_uids.append(uid)

    resolved = await asyncio.gather(*(credit_name(bot, uid) for uid in unique_uids))
    name_map = dict(zip(unique_uids, resolved))

    sections = []

    for role, entries in CREDITS.items():
        lines = [f"**__{roles.get(role) or role.capitalize()}__**:"]

        if isinstance(entries, dict):
            for code, uids in entries.items():
                users = [name for uid in uids if (name := name_map.get(uid))]

                if not users:
                    continue

                lang = locales.get(code, {}).get("language_name", code)
                lines.append(f"- ***{lang}***: {', '.join(users)}")
        else:
            for uid in entries:
                if name := name_map.get(uid):
                    lines.append(f"- {name}")

        sections.append("\n".join(lines))

    return "\n".join(sections)