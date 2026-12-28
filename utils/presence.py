import asyncio
from typing import Any

from jishaku.repl import AsyncCodeExecutor, Scope, wrap_code


def validate_presence(code: str) -> None:
    wrap_code(code)


def executor(bot, code: str) -> AsyncCodeExecutor:
    return AsyncCodeExecutor(
        code,
        scope=Scope(),
        arg_dict={"_bot": bot, "_api": bot.api},
        loop=asyncio.get_running_loop(),
    )


async def run_code(bot, code: str) -> str | None:
    async def execute() -> str | None:
        result: Any = None
        async for result in executor(bot, code):
            pass

        return None if result is None else str(result)

    return await asyncio.wait_for(execute(), 10)


async def run_presence(bot, presence) -> str:
    if not presence.code:
        return presence.text

    rendered = await run_code(bot, presence.code)
    return presence.text if rendered is None else rendered
