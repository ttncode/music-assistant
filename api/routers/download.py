import asyncio
import logging
from datetime import datetime
from pathlib import Path
from urllib.parse import quote
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.responses import FileResponse
from pydantic import BaseModel
from config import Settings, get_settings
from models import DeviceDownload, Song, SongsFile
from store import read_songs, write_songs
from routers.auth import get_device_id, require_registered_device
from services.downloader import download_song, download_slots, get_file_path, _get_lock

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/download", tags=["download"])


class TikTokBody(BaseModel):
    url: str


@router.post("/{song_id}/prepare")
async def prepare_download(
    song_id: str,
    device_id: str = Depends(get_device_id),
    settings: Settings = Depends(get_settings),
):
    data = read_songs(settings.data_dir)
    song = next((s for s in data.songs if s.id == song_id), None)
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")

    mp3_path = get_file_path(song.url, song.playlist, settings.music_dir)
    if not mp3_path:
        async with _get_lock(song_id):
            mp3_path = get_file_path(song.url, song.playlist, settings.music_dir)
            if not mp3_path:
                logger.info(f"👉 [prepare] {song.title} — downloading…")
                try:
                    async with download_slots(settings.max_concurrent_downloads):
                        mp3_path = await asyncio.to_thread(download_song, song.url, song.playlist, settings.music_dir)
                    logger.info(f"✅ [prepare] {song.title} — ready")
                except Exception as e:
                    logger.error(f"❌ [prepare] {song.title} — failed: {e}")
                    raise HTTPException(status_code=500, detail=str(e).replace('\r', ' ').strip())
    else:
        if not song.prepared:
            logger.info(f"✅ [prepare] {song.title} — already on disk, marking prepared")

    if not song.prepared or has_placeholder_title(song):
        mark_song_prepared(song_id, settings.data_dir, mp3_path)

    return {"status": "ready"}


def has_placeholder_title(song: Song) -> bool:
    return song.title == song.url  # a song added by link is stored with its URL as title


def mark_song_prepared(song_id: str, data_dir: str, mp3_path: str) -> None:
    # Re-read: the download awaited by the caller can take minutes, and writing
    # the snapshot read before it would undo every change made meanwhile.
    data = read_songs(data_dir)
    song = next((s for s in data.songs if s.id == song_id), None)
    if not song:
        return

    song.prepared = True
    if has_placeholder_title(song):
        song.title = Path(mp3_path).stem
    write_songs(data, data_dir)


@router.get("/{song_id}")
async def serve_download(
    song_id: str,
    device_id: str = Query(...),
    settings: Settings = Depends(get_settings),
):
    require_registered_device(device_id, settings.data_dir)
    data = read_songs(settings.data_dir)
    song = next((s for s in data.songs if s.id == song_id), None)
    if not song:
        raise HTTPException(status_code=404, detail="Song not found")

    mp3_path = get_file_path(song.url, song.playlist, settings.music_dir)
    if not mp3_path or not Path(mp3_path).exists():
        async with _get_lock(song_id):
            # Re-check after acquiring lock — a concurrent prepare may have finished
            mp3_path = get_file_path(song.url, song.playlist, settings.music_dir)
            if not mp3_path or not Path(mp3_path).exists():
                try:
                    async with download_slots(settings.max_concurrent_downloads):
                        mp3_path = await asyncio.to_thread(download_song, song.url, song.playlist, settings.music_dir)
                except Exception as e:
                    raise HTTPException(status_code=500, detail=str(e).replace('\r', ' ').strip())

    filename = Path(mp3_path).name
    response = FileResponse(
        mp3_path,
        media_type="audio/mpeg",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
    )

    record_device_download(song_id, device_id, settings.data_dir)

    return response


def record_device_download(song_id: str, device_id: str, data_dir: str) -> None:
    # Re-read for the same reason as mark_song_prepared.
    data = read_songs(data_dir)
    song = next((s for s in data.songs if s.id == song_id), None)
    if not song:
        return

    mark_downloaded_by_device(song, device_id, data)
    write_songs(data, data_dir)


def mark_downloaded_by_device(song: Song, device_id: str, data: SongsFile) -> None:
    if device_id not in song.device_downloads:
        device = next((d for d in data.devices if d.id == device_id), None)
        song.device_downloads[device_id] = DeviceDownload(name=device.name if device else "Unknown")
    song.device_downloads[device_id].downloaded = True
    song.device_downloads[device_id].downloaded_at = datetime.utcnow()
    song.prepared = True


@router.post("/tiktok")
async def download_tiktok(
    body: TikTokBody,
    device_id: str = Depends(get_device_id),
    settings: Settings = Depends(get_settings),
):
    async with _get_lock(body.url):
        data = read_songs(settings.data_dir)
        existing = next((s for s in data.songs if s.url == body.url), None)
        playlist = existing.playlist if existing else "TikTok"

        mp3_path = get_file_path(body.url, playlist, settings.music_dir) if existing else None
        if not mp3_path or not Path(mp3_path).exists():
            try:
                async with download_slots(settings.max_concurrent_downloads):
                    mp3_path = await asyncio.to_thread(download_song, body.url, playlist, settings.music_dir)
            except Exception as e:
                raise HTTPException(status_code=500, detail=str(e).replace('\r', ' ').strip())

        # Re-read for the same reason as mark_song_prepared.
        data = read_songs(settings.data_dir)
        song = next((s for s in data.songs if s.url == body.url), None)
        if not song:
            song = Song(
                title=Path(mp3_path).stem,
                url=body.url,
                platform="tiktok",
                playlist="TikTok",
                manually_added=True,
            )
            data.songs.insert(0, song)
            if "TikTok" not in data.playlists:
                data.playlists.append("TikTok")

        data.playlist_sources["TikTok"] = "tiktok"
        mark_downloaded_by_device(song, device_id, data)
        write_songs(data, settings.data_dir)

    filename = Path(mp3_path).name
    return FileResponse(
        mp3_path,
        media_type="audio/mpeg",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename, safe='')}"},
    )
