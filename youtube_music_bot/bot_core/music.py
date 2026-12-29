from __future__ import annotations
import tempfile
from contextlib import contextmanager
import asyncio
import logging
import os
from collections import deque
from dataclasses import dataclass
from typing import Optional

import discord
import yt_dlp

log = logging.getLogger(__name__)

MAX_PLAYLIST_ITEMS = int(os.getenv("MAX_PLAYLIST_ITEMS", "50"))
MAX_QUEUE_ITEMS = int(os.getenv("MAX_QUEUE_ITEMS", "500"))
AUDIO_BITRATE = int(os.getenv("AUDIO_BITRATE", "256"))
IDLE_DISCONNECT_SECONDS = int(os.getenv("IDLE_DISCONNECT_SECONDS", "300"))

YOUTUBE_COOKIES = os.getenv("YOUTUBE_COOKIES", "").strip()



# ----------------------------------------------------
# yt-dlp 共通設定
# ----------------------------------------------------

PO_TOKEN_SERVER_HOME = "/root/bgutil-ytdlp-pot-provider/server"

YDL_BASE_OPTIONS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": False,
    "verbose": False,
    # JavaScript実行環境
    "js_runtimes": {"deno": {}},
    # PO Token Provider
    "extractor_args": {"youtubepot-bgutilscript": {"server_home": [PO_TOKEN_SERVER_HOME]}},
    # YouTubeへのアクセス制御
    "socket_timeout": 20,
    "retries": 1,
    "extractor_retries": 1,
    "sleep_interval_requests": 1,
}

# ----------------------------------------------------
# 動画・再生リスト取得設定
# ----------------------------------------------------

YDL_OPTIONS = {
    **YDL_BASE_OPTIONS,
    "noplaylist": False,
    "extract_flat": "in_playlist",
    "playlistend": MAX_PLAYLIST_ITEMS,
}


@contextmanager
def youtube_ydl_options(base_options):
    options = dict(base_options)
    cookies = YOUTUBE_COOKIES
    cookie_path = None

    try:
        if cookies:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",suffix=".txt",delete=False) as f:
                f.write(cookies)
                cookie_path = f.name
            options["cookiefile"] = cookie_path
        yield options
    finally:
        if cookie_path:
            try:
                os.remove(cookie_path)
            except OSError:
                pass
    
@dataclass
class Track:
    title: str
    webpage_url: str
    duration: Optional[int] = None
    uploader: Optional[str] = None


class MusicSession:
    def __init__(self, guild_id: int, channel_id: int, player_index: int, voice: discord.VoiceClient):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.player_index = player_index
        self.voice = voice
        self.queue: deque[Track] = deque()
        self.current: Optional[Track] = None
        self.lock = asyncio.Lock()
        self.idle_task: Optional[asyncio.Task] = None


class MusicManager:
    """One control bot manages a pool of playback bots.

    A playback bot can serve multiple guilds, but only one voice channel per guild.
    Add more playback bot tokens to PLAYER_BOT_TOKENS to increase same-guild capacity.
    """

    def __init__(self, player_bots: list[discord.Client]):
        self.player_bots = player_bots
        self.sessions: dict[tuple[int, int], MusicSession] = {}
        self.assignments: dict[int, dict[int, int]] = {
            i: {} for i in range(len(player_bots))
        }

    @staticmethod
    async def _extract(url: str) -> list[Track]:
        def work() -> list[Track]:
            with youtube_ydl_options(YDL_OPTIONS) as options:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(url, download=False)
            if info is None:
                raise ValueError("YouTubeから動画情報を取得できませんでした")
            entries = info.get("entries")
            if entries is None:
                entries = [info]
            tracks: list[Track] = []
            for item in entries:
                if not item:
                    continue
                video_url = item.get("webpage_url") or item.get("url")
                video_id = item.get("id")
                if video_url and not str(video_url).startswith("http") and video_id:
                    video_url = f"https://www.youtube.com/watch?v={video_id}"
                if not video_url and video_id:
                    video_url = f"https://www.youtube.com/watch?v={video_id}"
                if not video_url:
                    continue
                tracks.append(Track(
                    title=item.get("title") or "タイトル不明",
                    webpage_url=video_url,
                    duration=item.get("duration"),
                    uploader=item.get("uploader") or item.get("channel"),
                ))
            return tracks
        return await asyncio.to_thread(work)

    async def _choose_player(self, guild_id: int) -> tuple[int, discord.Client]:
        for index, bot in enumerate(self.player_bots):
            if guild_id not in self.assignments[index]:
                return index, bot
        raise RuntimeError(
            "このサーバーで利用できる再生用Botがありません。"
            "再生用Botを追加するか、別のボイスチャンネルの再生を終了してください。"
        )

    async def _get_voice_channel(self, bot: discord.Client, channel_id: int):
        channel = bot.get_channel(channel_id)
        if channel is None:
            channel = await bot.fetch_channel(channel_id)
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            raise RuntimeError("再生用Botから対象ボイスチャンネルを確認できません")
        return channel

    async def add_from_url(self, guild_id: int, channel_id: int, url: str) -> tuple[MusicSession, int]:
        key = (guild_id, channel_id)
        tracks = await self._extract(url)
        if not tracks:
            raise RuntimeError("再生できる動画が見つかりませんでした")

        session = self.sessions.get(key)
        if session is None:
            player_index, player_bot = await self._choose_player(guild_id)
            channel = await self._get_voice_channel(player_bot, channel_id)
            voice = channel.guild.voice_client
            if voice is None:
                voice = await channel.connect()
            elif voice.channel.id != channel_id:
                raise RuntimeError("再生用Botがこのサーバーの別チャンネルを使用中です")
            session = MusicSession(guild_id, channel_id, player_index, voice)
            self.sessions[key] = session
            self.assignments[player_index][guild_id] = channel_id

        async with session.lock:
            available = MAX_QUEUE_ITEMS - len(session.queue)
            if available <= 0:
                raise RuntimeError(f"キュー上限（{MAX_QUEUE_ITEMS}曲）に達しています")
            accepted = tracks[:available]
            session.queue.extend(accepted)
            if session.idle_task:
                session.idle_task.cancel()
                session.idle_task = None
            if not session.voice.is_playing() and not session.voice.is_paused():
                asyncio.create_task(self._play_next(key))
        return session, len(accepted)

    async def _play_next(self, key: tuple[int, int]) -> None:
        session = self.sessions.get(key)
        if session is None:
            return
        async with session.lock:
            if session.voice.is_playing() or session.voice.is_paused():
                return
            if not session.queue:
                session.current = None
                if session.idle_task is None:
                    session.idle_task = asyncio.create_task(self._idle_disconnect(key))
                return
            track = session.queue.popleft()
            session.current = track

        try:
            stream_url = await self._get_stream_url(track.webpage_url)
            source = discord.FFmpegOpusAudio(
                stream_url,
                before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",
                options="-vn",
                bitrate=max(64, min(AUDIO_BITRATE, 256)),
            )
            loop = asyncio.get_running_loop()

            def after(error: Optional[Exception]) -> None:
                if error:
                    log.warning("Playback error for %s: %s", track.title, error)
                loop.call_soon_threadsafe(
                    lambda: asyncio.create_task(self._play_next(key))
                )

            session.voice.play(source, after=after)
            log.info("Playing guild=%s channel=%s: %s", key[0], key[1], track.title)
        except Exception:
            log.exception("Could not start track: %s", track.title)
            asyncio.create_task(self._play_next(key))

    
    @staticmethod
    async def _get_stream_url(webpage_url: str) -> str:
        def work() -> str:
            opts = {**YDL_BASE_OPTIONS,"noplaylist": True,}
            with youtube_ydl_options(opts) as options:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(webpage_url,download=False)
            if not info:
                raise RuntimeError("YouTubeから音声情報を取得できませんでした")
            stream_url = info.get("url")
            if not stream_url:
                raise RuntimeError("音声ストリームURLが見つかりませんでした")
            return stream_url
        return await asyncio.to_thread(work)

    async def _idle_disconnect(self, key: tuple[int, int]) -> None:
        try:
            await asyncio.sleep(IDLE_DISCONNECT_SECONDS)
            session = self.sessions.get(key)
            if session and not session.queue and not session.voice.is_playing():
                await self.leave(*key)
        except asyncio.CancelledError:
            return

    async def get_session(self, guild_id: int, channel_id: int) -> Optional[MusicSession]:
        return self.sessions.get((guild_id, channel_id))

    async def skip(self, guild_id: int, channel_id: int) -> bool:
        session = self.sessions.get((guild_id, channel_id))
        if not session or not session.current:
            return False
        session.voice.stop()
        return True

    async def pause(self, guild_id: int, channel_id: int) -> bool:
        session = self.sessions.get((guild_id, channel_id))
        if not session or not session.voice.is_playing():
            return False
        session.voice.pause()
        return True

    async def resume(self, guild_id: int, channel_id: int) -> bool:
        session = self.sessions.get((guild_id, channel_id))
        if not session or not session.voice.is_paused():
            return False
        session.voice.resume()
        return True

    async def stop(self, guild_id: int, channel_id: int) -> bool:
        session = self.sessions.get((guild_id, channel_id))
        if not session:
            return False
        session.queue.clear()
        session.current = None
        if session.voice.is_playing() or session.voice.is_paused():
            session.voice.stop()
        return True

    async def remove(self, guild_id: int, channel_id: int, position: int) -> Optional[Track]:
        session = self.sessions.get((guild_id, channel_id))
        if not session or position < 1 or position > len(session.queue):
            return None
        items = list(session.queue)
        removed = items.pop(position - 1)
        session.queue = deque(items)
        return removed

    async def leave(self, guild_id: int, channel_id: int) -> bool:
        key = (guild_id, channel_id)
        session = self.sessions.pop(key, None)
        if not session:
            return False
        if session.idle_task:
            session.idle_task.cancel()
        if session.voice.is_connected():
            await session.voice.disconnect(force=True)
        self.assignments[session.player_index].pop(guild_id, None)
        return True

    async def close(self) -> None:
        for guild_id, channel_id in list(self.sessions):
            try:
                await self.leave(guild_id, channel_id)
            except Exception:
                log.exception("Error while closing music session")
