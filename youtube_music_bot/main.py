import asyncio
import logging
import os
import threading

import discord
from discord.ext import commands
from waitress import serve

from bot_core.music import MusicManager
from web_app.app import create_app

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO"),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)
log = logging.getLogger("youtube_music_bot")



cookies = os.getenv("YOUTUBE_COOKIES", "").strip()
logging.basicConfig(level=logging.INFO)
logging.info("YouTube Cookie設定: %s","あり" if cookies else "なし")
logging.info("YouTube Cookie行数: %s",len([line for line in cookies.splitlines()if line.strip() and not line.startswith("#")]))

def env_required(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise RuntimeError(f"環境変数 {name} が設定されていません")
    return value


def start_web_server() -> None:
    app = create_app()
    port = int(os.getenv("PORT", "10000"))
    thread = threading.Thread(
        target=serve,
        args=(app,),
        kwargs={"host": "0.0.0.0", "port": port, "threads": 4},
        daemon=True,
    )
    thread.start()
    log.info("Flask/Waitress started on port %s", port)


async def run() -> None:
    control_token = env_required("CONTROL_BOT_TOKEN")
    player_tokens = [
        token.strip()
        for token in env_required("PLAYER_BOT_TOKENS").split(",")
        if token.strip()
    ]
    if not player_tokens:
        raise RuntimeError("PLAYER_BOT_TOKENS に再生用Bot Tokenを1つ以上設定してください")

    intents = discord.Intents.default()
    intents.guilds = True
    intents.voice_states = True

    control_bot = commands.Bot(command_prefix="!", intents=intents)
    player_bots = [
        commands.Bot(command_prefix="!", intents=intents)
        for _ in player_tokens
    ]

    manager = MusicManager(player_bots)
    from commands.music import register_commands
    register_commands(control_bot, manager)

    @control_bot.event
    async def on_ready():
        log.info("Control bot ready: %s (%s)", control_bot.user, control_bot.user.id)
        log.info("登録されているコマンド: %s",[command.name for command in control_bot.tree.get_commands()])
        # 試験用サーバーにコマンドを同期
        test_guild = discord.Object(id=1521047157115846746)
        control_bot.tree.copy_global_to(guild=test_guild)
        synced = await control_bot.tree.sync(guild=test_guild)
        log.info("Guild slash commands synced: %s",[command.name for command in synced])

    for index, player_bot in enumerate(player_bots, start=1):
        async def on_ready(bot=player_bot, number=index):
            log.info("Player bot %s ready: %s (%s)",number,bot.user,bot.user.id)
        player_bot.event(on_ready)

    start_web_server()
    tasks = [
        asyncio.create_task(control_bot.start(control_token), name="control-bot"),
    ]
    tasks.extend(
        asyncio.create_task(bot.start(token), name=f"player-bot-{i}")
        for i, (bot, token) in enumerate(zip(player_bots, player_tokens), start=1)
    )

    try:
        await asyncio.gather(*tasks)
    finally:
        await manager.close()
        for bot in [control_bot, *player_bots]:
            if not bot.is_closed():
                await bot.close()


if __name__ == "__main__":
    try:
        asyncio.run(run())
    except KeyboardInterrupt:
        pass
