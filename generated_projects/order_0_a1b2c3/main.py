import asyncio
import sys

import discord
from discord.ext import commands

bot = commands.Bot(
    command_prefix="!",
    intents=discord.Intents.default(),
)


def normalize_count(value):
    return max(0, min(int(value), 100))


def test_normalize_count():
    assert normalize_count("5") == 5
    assert normalize_count("-2") == 0
    assert normalize_count("150") == 100


def run_self_tests():
    test_normalize_count()


async def main():
    raise RuntimeError("Synthetic sandbox fixture must not start a Discord Gateway.")


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        run_self_tests()
    else:
        asyncio.run(main())
