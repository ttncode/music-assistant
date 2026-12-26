import pytest
from unittest.mock import patch
from pathlib import Path
from fastapi.testclient import TestClient
from models import SongsFile, Song, Device
from store import write_songs, read_songs


def test_get_file_path_returns_none_when_not_downloaded(tmp_path):
    from services.downloader import get_file_path
    result = get_file_path("https://youtube.com/watch?v=abc", "Chill", str(tmp_path))
    assert result is None


def test_get_file_path_returns_path_when_sidecar_exists(tmp_path):
    from services.downloader import get_file_path, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=abc"
    playlist = "Chill"
    folder = tmp_path / _sanitize(playlist)
    folder.mkdir()
    mp3 = str(folder / "Song Title.mp3")
    sidecar = folder / f".{_url_hash(url)}.done"
    sidecar.write_text(mp3)
    assert get_file_path(url, playlist, str(tmp_path)) == mp3


def test_get_file_path_relocates_file_from_different_playlist_folder(tmp_path):
    from services.downloader import get_file_path, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=moved"
    old_folder = tmp_path / _sanitize("OldPlaylist")
    old_folder.mkdir()
    mp3 = old_folder / "Moved Song.mp3"
    mp3.write_text("fake")
    old_sidecar = old_folder / f".{_url_hash(url)}.done"
    old_sidecar.write_text(str(mp3))

    result = get_file_path(url, "NewPlaylist", str(tmp_path))

    new_folder = tmp_path / _sanitize("NewPlaylist")
    new_mp3 = new_folder / "Moved Song.mp3"
    assert result == str(new_mp3)
    assert new_mp3.exists()
    assert not mp3.exists()
    assert not old_sidecar.exists()
    assert (new_folder / f".{_url_hash(url)}.done").exists()


def test_get_file_path_cleans_up_stale_sidecar_in_other_folder(tmp_path):
    from services.downloader import get_file_path, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=gone"
    old_folder = tmp_path / _sanitize("OldPlaylist")
    old_folder.mkdir()
    old_sidecar = old_folder / f".{_url_hash(url)}.done"
    old_sidecar.write_text(str(old_folder / "Deleted Song.mp3"))  # mp3 never actually created

    result = get_file_path(url, "NewPlaylist", str(tmp_path))

    assert result is None
    assert not old_sidecar.exists()


def test_build_sidecar_index_maps_hash_to_sidecar_across_playlists(tmp_path):
    from services.downloader import build_sidecar_index, _url_hash, _sanitize
    folder_a = tmp_path / _sanitize("Chill")
    folder_a.mkdir()
    url_a = "https://youtube.com/watch?v=aaa"
    sidecar_a = folder_a / f".{_url_hash(url_a)}.done"
    sidecar_a.write_text(str(folder_a / "Song A.mp3"))

    folder_b = tmp_path / _sanitize("Workout")
    folder_b.mkdir()
    url_b = "https://youtube.com/watch?v=bbb"
    sidecar_b = folder_b / f".{_url_hash(url_b)}.done"
    sidecar_b.write_text(str(folder_b / "Song B.mp3"))

    index = build_sidecar_index(str(tmp_path))

    assert index[_url_hash(url_a)] == sidecar_a
    assert index[_url_hash(url_b)] == sidecar_b


def test_build_sidecar_index_empty_when_music_dir_missing(tmp_path):
    from services.downloader import build_sidecar_index
    missing = tmp_path / "does-not-exist"
    assert build_sidecar_index(str(missing)) == {}


def test_sanitize_rejects_dot_dot():
    from services.downloader import _sanitize
    assert _sanitize("..") == "_"


def test_sanitize_rejects_single_dot():
    from services.downloader import _sanitize
    assert _sanitize(".") == "_"


def test_sanitize_rejects_empty_string():
    from services.downloader import _sanitize
    assert _sanitize("") == "_"


def test_get_file_path_does_not_escape_music_dir_with_dot_dot_playlist(tmp_path):
    music_dir = tmp_path / "music"
    music_dir.mkdir()
    result = _download_with_fake_yt_dlp("https://youtube.com/watch?v=escape", "..", music_dir, "Escape Attempt")
    # must land inside music_dir/_, never in music_dir's parent
    assert str(music_dir / "_") in result
    assert ".." not in Path(result).parts


@pytest.mark.parametrize("use_index", [False, True])
def test_get_file_path_relocates_file_from_different_playlist_folder_with_and_without_index(tmp_path, use_index):
    from services.downloader import get_file_path, build_sidecar_index, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=moved2"
    old_folder = tmp_path / _sanitize("OldPlaylist")
    old_folder.mkdir()
    mp3 = old_folder / "Moved Song.mp3"
    mp3.write_text("fake")
    old_sidecar = old_folder / f".{_url_hash(url)}.done"
    old_sidecar.write_text(str(mp3))

    index = build_sidecar_index(str(tmp_path)) if use_index else None
    result = get_file_path(url, "NewPlaylist", str(tmp_path), index)

    new_folder = tmp_path / _sanitize("NewPlaylist")
    new_mp3 = new_folder / "Moved Song.mp3"
    assert result == str(new_mp3)
    assert new_mp3.exists()
    assert not mp3.exists()
    assert not old_sidecar.exists()
    assert (new_folder / f".{_url_hash(url)}.done").exists()


@pytest.mark.parametrize("use_index", [False, True])
def test_get_file_path_cleans_up_stale_sidecar_with_and_without_index(tmp_path, use_index):
    from services.downloader import get_file_path, build_sidecar_index, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=gone2"
    old_folder = tmp_path / _sanitize("OldPlaylist")
    old_folder.mkdir()
    old_sidecar = old_folder / f".{_url_hash(url)}.done"
    old_sidecar.write_text(str(old_folder / "Deleted Song.mp3"))

    index = build_sidecar_index(str(tmp_path)) if use_index else None
    result = get_file_path(url, "NewPlaylist", str(tmp_path), index)

    assert result is None
    assert not old_sidecar.exists()


def test_get_file_path_with_stale_index_entry_returns_none_instead_of_raising(tmp_path):
    from services.downloader import get_file_path, _url_hash, _sanitize
    url = "https://youtube.com/watch?v=staleindex"
    sidecar_path = tmp_path / _sanitize("OldPlaylist") / f".{_url_hash(url)}.done"
    # index points at a sidecar file that was never actually created on disk
    stale_index = {_url_hash(url): sidecar_path}

    result = get_file_path(url, "NewPlaylist", str(tmp_path), stale_index)

    assert result is None


def _download_with_fake_yt_dlp(url, playlist, music_dir, title):
    """Run download_song with yt-dlp replaced by a fake that writes <title>.mp3 where outtmpl points."""
    from services.downloader import download_song
    with patch("yt_dlp.YoutubeDL") as MockYDL:
        def write_mp3(*args, **kwargs):
            outtmpl = MockYDL.call_args[0][0]["outtmpl"]
            (Path(outtmpl).parent / f"{title}.mp3").write_text(url)
            return {"title": title}

        MockYDL.return_value.__enter__.return_value.extract_info.side_effect = write_mp3
        return download_song(url, playlist, str(music_dir))


def test_download_song_calls_yt_dlp(tmp_path):
    result = _download_with_fake_yt_dlp("https://youtube.com/watch?v=x", "Chill", tmp_path, "Test Song")

    assert result == str(tmp_path / "Chill" / "Test Song.mp3")
    assert Path(result).exists()
    assert not list((tmp_path / "Chill").glob(".tmp-*"))


def test_download_song_strips_special_characters_from_filename(tmp_path):
    """# and friends break naive file-URL parsing on some playback apps (e.g. iOS Bass Booster)."""
    from services.downloader import _url_hash
    url = "https://youtube.com/watch?v=hashtag"

    result = _download_with_fake_yt_dlp(url, "Chill", tmp_path, "Song #1 Live at #RiverFlowsInYouShow")

    assert "#" not in result
    assert Path(result).exists()
    sidecar = tmp_path / "Chill" / f".{_url_hash(url)}.done"
    assert sidecar.read_text().strip() == result


def test_download_song_keeps_both_files_when_two_songs_share_a_title(tmp_path):
    first = _download_with_fake_yt_dlp("https://youtube.com/watch?v=one", "Chill", tmp_path, "Intro")
    second = _download_with_fake_yt_dlp("https://youtube.com/watch?v=two", "Chill", tmp_path, "Intro")

    assert first != second
    assert Path(first).read_text() == "https://youtube.com/watch?v=one"
    assert Path(second).read_text() == "https://youtube.com/watch?v=two"


def test_download_song_raises_when_no_mp3_was_produced(tmp_path):
    from services.downloader import download_song
    with patch("yt_dlp.YoutubeDL"), pytest.raises(RuntimeError):
        download_song("https://youtube.com/watch?v=none", "Chill", str(tmp_path))


# --- Route tests ---

DEV = "device-test"


@pytest.fixture
def music_dir(tmp_path):
    d = tmp_path / "music"
    d.mkdir()
    return d


@pytest.fixture
def client(monkeypatch, data_dir, music_dir):
    monkeypatch.setenv("ACCESS_CODE", "x")
    monkeypatch.setenv("DATA_DIR", data_dir)
    monkeypatch.setenv("MUSIC_DIR", str(music_dir))
    from config import get_settings
    get_settings.cache_clear()
    from main import app
    _seed(data_dir, [])
    return TestClient(app)


def _seed(data_dir, songs, playlists=("Pop",)):
    write_songs(SongsFile(songs=songs, playlists=list(playlists), devices=[Device(id=DEV, name="Dev")]), data_dir)


def _make_mp3(music_dir, playlist, filename):
    p = music_dir / playlist / filename
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"fake")
    return p


def test_prepare_calls_download_and_returns_ready(client, data_dir, music_dir):
    song = Song(title="New Song", url="https://youtube.com/watch?v=new",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "New Song.mp3")

    with patch("routers.download.get_file_path", return_value=None) as mock_path, \
         patch("routers.download.download_song", return_value=str(mp3)) as mock_dl:
        mock_path.side_effect = [None, None, str(mp3)]
        res = client.post(f"/api/download/{song.id}/prepare",
                          headers={"X-Device-ID": DEV})

    assert res.status_code == 200
    assert res.json() == {"status": "ready"}
    mock_dl.assert_called_once()


def test_prepare_skips_download_when_file_exists(client, data_dir, music_dir):
    song = Song(title="Cached Song", url="https://youtube.com/watch?v=cached",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "Cached Song.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)), \
         patch("routers.download.download_song") as mock_dl:
        res = client.post(f"/api/download/{song.id}/prepare",
                          headers={"X-Device-ID": DEV})

    assert res.status_code == 200
    assert res.json() == {"status": "ready"}
    mock_dl.assert_not_called()


def test_serve_download_non_ascii_filename_succeeds(client, data_dir, music_dir):
    """Filenames with non-latin-1 chars (e.g. en dash) must use RFC 5987 encoding."""
    song = Song(title="Song – Dash", url="https://youtube.com/watch?v=dash",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "Song – Dash.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)):
        res = client.get(f"/api/download/{song.id}?device_id={DEV}")

    assert res.status_code == 200
    assert "filename*=UTF-8''" in res.headers["content-disposition"]
    assert "%E2%80%93" in res.headers["content-disposition"]


def test_serve_download_ascii_filename_succeeds(client, data_dir, music_dir):
    song = Song(title="Normal Song", url="https://youtube.com/watch?v=normal",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "Normal Song.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)):
        res = client.get(f"/api/download/{song.id}?device_id={DEV}")

    assert res.status_code == 200
    assert "filename*=UTF-8''" in res.headers["content-disposition"]


def test_serve_download_marks_downloaded_on_success(client, data_dir, music_dir):
    song = Song(title="Good Song", url="https://youtube.com/watch?v=good",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "Good Song.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)):
        res = client.get(f"/api/download/{song.id}?device_id={DEV}")

    assert res.status_code == 200
    updated = next(s for s in read_songs(data_dir).songs if s.id == song.id)
    assert updated.device_downloads[DEV].downloaded is True


def test_serve_download_not_marked_on_download_failure(client, data_dir):
    song = Song(title="Fail Song", url="https://youtube.com/watch?v=fail",
                platform="youtube", playlist="Pop")
    _seed(data_dir, [song])

    with patch("routers.download.get_file_path", return_value=None), \
         patch("routers.download.download_song", side_effect=Exception("yt-dlp error")):
        res = client.get(f"/api/download/{song.id}?device_id={DEV}")

    assert res.status_code == 500
    updated = next(s for s in read_songs(data_dir).songs if s.id == song.id)
    assert DEV not in updated.device_downloads


def test_tiktok_download_adds_song_to_library(client, data_dir, music_dir):
    mp3 = _make_mp3(music_dir, "TikTok", "Cool Song.mp3")

    with patch("routers.download.download_song", return_value=str(mp3)):
        res = client.post(
            "/api/download/tiktok",
            json={"url": "https://www.tiktok.com/@user/video/123"},
            headers={"X-Device-ID": DEV},
        )

    assert res.status_code == 200
    data = read_songs(data_dir)
    assert len(data.songs) == 1
    song = data.songs[0]
    assert song.platform == "tiktok"
    assert song.playlist == "TikTok"
    assert song.url == "https://www.tiktok.com/@user/video/123"
    assert "TikTok" in data.playlists
    assert data.playlist_sources["TikTok"] == "tiktok"
    assert song.device_downloads[DEV].downloaded is True


def test_tiktok_download_deduplicates_by_url(client, data_dir, music_dir):
    url = "https://www.tiktok.com/@user/video/456"
    existing = Song(title="Old", url=url, platform="tiktok", playlist="TikTok")
    _seed(data_dir, [existing], playlists=["TikTok"])
    mp3 = _make_mp3(music_dir, "TikTok", "Old.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)), \
         patch("routers.download.download_song") as mock_dl:
        res = client.post(
            "/api/download/tiktok",
            json={"url": url},
            headers={"X-Device-ID": DEV},
        )

    assert res.status_code == 200
    assert mock_dl.call_count == 0
    data = read_songs(data_dir)
    assert len(data.songs) == 1
    assert data.songs[0].device_downloads[DEV].downloaded is True
    assert data.playlist_sources.get("TikTok") == "tiktok"


def test_serve_download_rejects_unregistered_device(client, data_dir, music_dir):
    song = Song(title="S", url="https://youtube.com/watch?v=s", platform="youtube", playlist="Pop")
    _seed(data_dir, [song])

    res = client.get(f"/api/download/{song.id}?device_id=never-registered")

    assert res.status_code == 401


def test_prepare_keeps_changes_made_while_downloading(client, data_dir, music_dir):
    song = Song(title="Slow", url="https://youtube.com/watch?v=slow", platform="youtube", playlist="Pop")
    _seed(data_dir, [song])

    def download_while_library_changes(*args, **kwargs):
        data = read_songs(data_dir)
        data.songs.append(Song(title="Added meanwhile", url="https://youtube.com/watch?v=meanwhile",
                               platform="youtube", playlist="Pop"))
        write_songs(data, data_dir)
        return "unused.mp3"

    with patch("routers.download.get_file_path", return_value=None), \
         patch("routers.download.download_song", side_effect=download_while_library_changes):
        res = client.post(f"/api/download/{song.id}/prepare", headers={"X-Device-ID": DEV})

    assert res.status_code == 200
    songs = read_songs(data_dir).songs
    assert {s.title for s in songs} == {"Slow", "Added meanwhile"}
    assert next(s for s in songs if s.id == song.id).prepared is True


def test_prepare_replaces_url_title_of_link_added_song(client, data_dir, music_dir):
    url = "https://youtube.com/watch?v=added"
    song = Song(title=url, url=url, platform="youtube", playlist="Pop", manually_added=True, prepared=True)
    _seed(data_dir, [song])
    mp3 = _make_mp3(music_dir, "Pop", "Real Title.mp3")

    with patch("routers.download.get_file_path", return_value=str(mp3)):
        res = client.post(f"/api/download/{song.id}/prepare", headers={"X-Device-ID": DEV})

    assert res.status_code == 200
    assert read_songs(data_dir).songs[0].title == "Real Title"
