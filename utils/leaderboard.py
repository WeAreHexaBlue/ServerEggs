import asyncio

MEDALS = {1: "🥇", 2: "🥈", 3: "🥉"}


def format_count(count: int) -> str:
    return f"{count:_}".replace("_", " ")


def format_leaderboard_row(
    rank: int,
    name: str,
    value: str,
    *,
    self_row: bool = False,
    self_suffix: str = "",
) -> str:
    prefix = MEDALS.get(rank, f"`{rank}`")
    marker = "*" if self_row else ""
    suffix = self_suffix if self_row else ""
    return f"{marker}{prefix} — {name}{suffix} — {value}{marker}"


async def render_entries(bot, data: dict, name_resolver, self_id: int | None = None, self_suffix: str = "") -> list[str]:
    top = data.get("entries", [])
    self_entry = data.get("self")

    async def row(index: int, entry: dict, *, self_row: bool) -> str:
        name = await name_resolver(bot, entry)
        return format_leaderboard_row(
            index,
            name,
            format_count(int(entry["count"])),
            self_row=self_row,
            self_suffix=self_suffix,
        )

    tasks = [
        row(
            int(entry.get("rank") or index),
            entry,
            self_row=self_id is not None and int(entry["id"]) == self_id,
        )
        for index, entry in enumerate(top, start=1)
    ]

    if self_id is not None and self_entry is not None and not any(int(entry["id"]) == self_id for entry in top):
        tasks.append(row(int(self_entry["rank"]), self_entry, self_row=True))

    return list(await asyncio.gather(*tasks))
