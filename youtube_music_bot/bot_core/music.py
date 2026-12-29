
from __future__ import annotations

import asyncio
import logging
import os
import tempfile
from collections import deque
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Optional

import discord
import yt_dlp

log = logging.getLogger(__name__)

MAX_PLAYLIST_ITEMS = int(os.getenv("MAX_PLAYLIST_ITEMS", "50"))
MAX_QUEUE_ITEMS = int(os.getenv("MAX_QUEUE_ITEMS", "500"))
AUDIO_BITRATE = int(os.getenv("AUDIO_BITRATE", "256"))
IDLE_DISCONNECT_SECONDS = int(os.getenv("IDLE_DISCONNECT_SECONDS", "300"))

# YouTubeアクセス制御
YOUTUBE_REQUEST_INTERVAL = float(os.getenv("YOUTUBE_REQUEST_INTERVAL", "10"))
YOUTUBE_429_COOLDOWN = int(os.getenv("YOUTUBE_429_COOLDOWN", "900"))

YOUTUBE_COOKIES = os.getenv("YOUTUBE_COOKIES", "").strip()

# YouTubeへのアクセスを全Botで共有して制御する
_youtube_request_lock = asyncio.Lock()
_youtube_next_request_at = 0.0
_youtube_cooldown_until = 0.0


class YouTubeRateLimitError(Exception):
    def __init__(self, retry_after: int):
        self.retry_after = retry_after
        super().__init__(
            f"YouTubeのアクセス制限を検出しました。"
            f"{retry_after}秒後に再試行してください。"
        )


def _is_youtube_429(error: Exception) -> bool:
    message = str(error).lower()
    return (
        "429" in message
        or "too many requests" in message
        or "rate limit" in message
    )


async def _run_ytdlp(work):
    """yt-dlpの処理を全Bot共通で順番に実行する。"""
    global _youtube_next_request_at, _youtube_cooldown_until

    async with _youtube_request_lock:
        loop = asyncio.get_running_loop()
        now = loop.time()

        # 429発生後の待機期間中はアクセスしない
        if _youtube_cooldown_until > now:
            remaining = int(_youtube_cooldown_until - now) + 1
            raise YouTubeRateLimitError(remaining)

        # 前回の処理から一定時間空ける
        wait = _youtube_next_request_at - now
        if wait > 0:
            await asyncio.sleep(wait)
        try:
            result = await asyncio.to_thread(work)
        except Exception as error:
            now = loop.time()

            if _is_youtube_429(error):
                _youtube_cooldown_until = now + YOUTUBE_429_COOLDOWN
                _youtube_next_request_at = _youtube_cooldown_until
                log.error("YouTube HTTP 429を検出。%s秒間アクセスを停止します。",YOUTUBE_429_COOLDOWN,)
                raise YouTubeRateLimitError(YOUTUBE_429_COOLDOWN) from error
            _youtube_next_request_at = now + YOUTUBE_REQUEST_INTERVAL
            raise
        _youtube_next_request_at = loop.time() + YOUTUBE_REQUEST_INTERVAL
        return result


# ----------------------------------------------------
# yt-dlp 共通設定
# ----------------------------------------------------

PO_TOKEN_SERVER_HOME = "/root/bgutil-ytdlp-pot-provider/server"

YDL_BASE_OPTIONS = {
    "format": "bestaudio/best",
    "quiet": True,
    "no_warnings": False,
    "verbose": False,
    "js_runtimes": {"deno": {}},
    "extractor_args": {"youtubepot-bgutilscript": {"server_home": [PO_TOKEN_SERVER_HOME]}},
    "socket_timeout": 20,
    "retries": 1,
    "extractor_retries": 1,
    "sleep_interval_requests": 2,
}

# ----------------------------------------------------
# 動画・再生リスト取得設定
# ----------------------------------------------------

YDL_OPTIONS = {**YDL_BASE_OPTIONS,"noplaylist": False,"extract_flat": "in_playlist","playlistend": MAX_PLAYLIST_ITEMS,}


@contextmanager
def youtube_ydl_options(base_options):
    options = dict(base_options)
    cookie_path = None

    try:
        if YOUTUBE_COOKIES:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",suffix=".txt",delete=False,) as file:
                file.write(YOUTUBE_COOKIES)
                cookie_path = file.name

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
    def __init__(self,guild_id: int,channel_id: int,player_index: int,voice: discord.VoiceClient,):
        self.guild_id = guild_id
        self.channel_id = channel_id
        self.player_index = player_index
        self.voice = voice
        self.queue: deque[Track] = deque()
        self.current: Optional[Track] = None
        self.lock = asyncio.Lock()
        self.idle_task: Optional[asyncio.Task] = None
        self.retry_task: Optional[asyncio.Task] = None
        self.loading = False


class MusicManager:
    """One control bot manages a pool of playback bots."""

    def __init__(self, player_bots: list[discord.Client]):
        self.player_bots = player_bots
        self.sessions: dict[tuple[int, int], MusicSession] = {}
        self.assignments: dict[int, dict[int, int]] = {i: {} for i in range(len(player_bots))}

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

                tracks.append(
                    Track(title=item.get("title") or "タイトル不明",webpage_url=video_url,duration=item.get("duration"),uploader=item.get("uploader") or item.get("channel"),))

            return tracks

        return await _run_ytdlp(work)

    async def _choose_player(self, guild_id: int) -> tuple[int, discord.Client]:
        for index, bot in enumerate(self.player_bots):
            if guild_id not in self.assignments[index]:
                return index, bot

        raise RuntimeError("このサーバーで利用できる再生用Botがありません。""再生用Botを追加するか、別のボイスチャンネルの再生を終了してください。")

    async def _get_voice_channel(self, bot: discord.Client, channel_id: int):
        channel = bot.get_channel(channel_id)
        if channel is None:
            channel = await bot.fetch_channel(channel_id)
        if not isinstance(channel, (discord.VoiceChannel, discord.StageChannel)):
            raise RuntimeError("再生用Botから対象ボイスチャンネルを確認できません")
        return channel

    async def add_from_url(self,guild_id: int,channel_id: int,url: str,) -> tuple[MusicSession, int]:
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
            if (
                not session.voice.is_playing()
                and not session.voice.is_paused()
                and not session.loading
                and not session.retry_task
            ):
                asyncio.create_task(self._play_next(key))
        return session, len(accepted)
    async def _play_next(self, key: tuple[int, int]) -> None:
        session = self.sessions.get(key)
        if session is None:
            return

        async with session.lock:
            if session.voice.is_playing() or session.voice.is_paused() or session.loading:
                return

            if not session.queue:
                session.current = None
                if session.idle_task is None:
                    session.idle_task = asyncio.create_task(self._idle_disconnect(key))
                return
            track = session.queue.popleft()
            session.current = track
            session.loading = True

        try:
            stream_url = await self._get_stream_url(track.webpage_url)
            source = discord.FFmpegOpusAudio(stream_url,before_options="-reconnect 1 -reconnect_streamed 1 -reconnect_delay_max 5",options="-vn",bitrate=max(64, min(AUDIO_BITRATE, 256)),)
            loop = asyncio.get_running_loop()

            def after(error: Optional[Exception]) -> None:
                if error:
                    log.warning("Playback error for %s: %s", track.title, error)
                loop.call_soon_threadsafe(lambda: asyncio.create_task(self._play_next(key)))

            async with session.lock:
                # 取得中に停止・退出された場合は再生しない
                if self.sessions.get(key) is not session or session.current is not track:
                    session.loading = False
                    return

                session.loading = False
                session.voice.play(source, after=after)

            log.info("Playing guild=%s channel=%s: %s", key[0], key[1], track.title)

        except YouTubeRateLimitError as error:
            log.warning("YouTubeのアクセス制限により再生を延期します: %s（%s秒）",track.title,error.retry_after,)

            async with session.lock:
                if self.sessions.get(key) is not session or session.current is not track:
                    session.loading = False
                    return

                session.loading = False
                session.current = None
                session.queue.appendleft(track)

                if session.retry_task is None or session.retry_task.done():
                    session.retry_task = asyncio.create_task(self._retry_after_rate_limit(key, error.retry_after))
        except Exception:
            log.exception("Could not start track: %s", track.title)
            async with session.lock:
                session.loading = False
            asyncio.create_task(self._play_next(key))
    async def _retry_after_rate_limit(
        self,
        key: tuple[int, int],
        delay: int,
    ) -> None:
        try:
            log.info("YouTubeへの再アクセスを%s秒後に試みます", delay)
            await asyncio.sleep(delay)
            session = self.sessions.get(key)
            if session is None:
                return
            async with session.lock:
                session.retry_task = None
            await self._play_next(key)
        except asyncio.CancelledError:
            return

    @staticmethod
    async def _get_stream_url(webpage_url: str) -> str:
        def work() -> str:
            opts = {**YDL_BASE_OPTIONS, "noplaylist": True}

            with youtube_ydl_options(opts) as options:
                with yt_dlp.YoutubeDL(options) as ydl:
                    info = ydl.extract_info(webpage_url, download=False)
            if not info:
                raise RuntimeError("YouTubeから音声情報を取得できませんでした")
            stream_url = info.get("url")
            if not stream_url:
                raise RuntimeError("音声ストリームURLが見つかりませんでした")
            return stream_url
        return await _run_ytdlp(work)

    async def _idle_disconnect(self, key: tuple[int, int]) -> None:
        try:
            await asyncio.sleep(IDLE_DISCONNECT_SECONDS)
            session = self.sessions.get(key)
            if (
                session
                and not session.queue
                and not session.voice.is_playing()
                and not session.loading
            ):
                await self.leave(*key)
        except asyncio.CancelledError:
            return

    async def get_session(self,guild_id: int,channel_id: int,) -> Optional[MusicSession]:
        return self.sessions.get((guild_id, channel_id))

    async def skip(self, guild_id: int, channel_id: int) -> bool:
        session = self.sessions.get((guild_id, channel_id))
        if not session or not session.current:
            return False

        if session.loading:
            async with session.lock:
                session.current = None
                session.loading = False
            asyncio.create_task(self._play_next((guild_id, channel_id)))
        else:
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
        session.loading = False
        if session.retry_task:
            session.retry_task.cancel()
            session.retry_task = None
        if session.voice.is_playing() or session.voice.is_paused():
            session.voice.stop()
        return True

    async def remove(self,guild_id: int,channel_id: int,position: int,) -> Optional[Track]:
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
        if session.retry_task:
            session.retry_task.cancel()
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
