import discord
from discord import app_commands
from discord.ext import commands

from bot_core.music import MusicManager


def register_commands(bot: commands.Bot, manager: MusicManager) -> None:
    async def context(interaction: discord.Interaction):
        if interaction.guild is None:
            raise app_commands.AppCommandError("このコマンドはサーバー内で使用してください")
        member = interaction.user
        if not isinstance(member, discord.Member) or not member.voice or not member.voice.channel:
            raise app_commands.AppCommandError("先にボイスチャンネルへ参加してください")
        return interaction.guild.id, member.voice.channel.id

    @bot.tree.command(name="play", description="YouTubeの動画または再生リストをキューに追加")
    @app_commands.describe(url="YouTube動画または再生リストのURL")
    async def play(interaction: discord.Interaction, url: str):
        await interaction.response.defer(ephemeral=True)
        try:
            guild_id, channel_id = await context(interaction)
            session, count = await manager.add_from_url(guild_id, channel_id, url)
            await interaction.followup.send(
                f"**{count}曲**をキューに追加しました。再生Bot: {session.player_index + 1}",
                ephemeral=True,
            )
        except Exception as exc:
            await interaction.followup.send(f"追加できませんでした: {exc}", ephemeral=True)

    @bot.tree.command(name="queue", description="現在のボイスチャンネルのキューを表示")
    async def queue(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            session = await manager.get_session(guild_id, channel_id)
            if not session:
                message = "このチャンネルでは再生していません。"
            else:
                lines = []
                if session.current:
                    lines.append(f"**再生中:** {session.current.title}")
                for i, track in enumerate(list(session.queue)[:15], start=1):
                    lines.append(f"`{i}.` {track.title}")
                if len(session.queue) > 15:
                    lines.append(f"ほか {len(session.queue) - 15} 曲")
                message = "\n".join(lines) or "キューは空です。"
            await interaction.response.send_message(message, ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="nowplaying", description="現在再生中の曲を表示")
    async def nowplaying(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            session = await manager.get_session(guild_id, channel_id)
            title = session.current.title if session and session.current else "再生していません"
            await interaction.response.send_message(title, ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="skip", description="現在の曲をスキップ")
    async def skip(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            ok = await manager.skip(guild_id, channel_id)
            await interaction.response.send_message("スキップしました。" if ok else "再生中の曲がありません。", ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="pause", description="一時停止")
    async def pause(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            ok = await manager.pause(guild_id, channel_id)
            await interaction.response.send_message("一時停止しました。" if ok else "一時停止できません。", ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="resume", description="再生を再開")
    async def resume(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            ok = await manager.resume(guild_id, channel_id)
            await interaction.response.send_message("再開しました。" if ok else "再開できません。", ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="stop", description="再生を停止してキューを消去")
    async def stop(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            ok = await manager.stop(guild_id, channel_id)
            await interaction.response.send_message("停止してキューを消去しました。" if ok else "再生セッションがありません。", ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="remove", description="キューから指定した番号の曲を削除")
    @app_commands.describe(position="キューの番号（1から）")
    async def remove(interaction: discord.Interaction, position: app_commands.Range[int, 1, 100]):
        try:
            guild_id, channel_id = await context(interaction)
            track = await manager.remove(guild_id, channel_id, position)
            message = f"削除しました: {track.title}" if track else "その番号の曲はありません。"
            await interaction.response.send_message(message, ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.tree.command(name="leave", description="再生Botをボイスチャンネルから退出")
    async def leave(interaction: discord.Interaction):
        try:
            guild_id, channel_id = await context(interaction)
            ok = await manager.leave(guild_id, channel_id)
            await interaction.response.send_message("退出しました。" if ok else "再生セッションがありません。", ephemeral=True)
        except Exception as exc:
            await interaction.response.send_message(str(exc), ephemeral=True)

    @bot.event
    async def on_ready():
        await bot.tree.sync()
        print(f"Slash commands synced: {bot.user}")
