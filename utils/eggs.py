def truncate(text: str | None, limit: int) -> str | None:
    if text is None:
        return None

    return text[:limit] + ("…" if len(text) > limit else "")


async def egg_delete(bot, egg_id: int, *, actor_id: int, can_manage: bool = False) -> bool:
    return await bot.api.delete_egg(egg_id, actor_id=actor_id, can_manage=can_manage)
