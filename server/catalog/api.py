from uuid import UUID

from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Q, Count
from django.conf import settings
from django.http import HttpResponseRedirect
from django.utils import timezone

from ninja import Router
from ninja.errors import HttpError

from .models import (
    Playlist, Track, Entry, PlaylistTrack
)
from .schemas import (
    AlbumListOut, AlbumDetailOut, AlbumPageOut,
    PlaylistIn, PlaylistOut,
    EntryIn, EntryOut,
)


albums_router = Router()

def _artist_rows(track):
    def main_before_feat_numeric(artist):
        return (artist.role != "main",
                artist.position,
                artist.artist.name,
        )

    artists = sorted(
        track.trackartist_set.all(),
        key=main_before_feat_numeric,
    )

    result = []
    for val in artists:
        result.append({
                "id": val.artist.id,
                "name": val.artist.name,
                "role": val.role,
                "position": val.position,
            }
        )
    return result

def _track_dict(track):
    return {
        "id": track.id,
        "title": track.title,
        "duration": track.duration,
        "playable": any(not src.missing for src in track.sources.all()),
        "artists": _artist_rows(track),
    }

@albums_router.get("/", response=AlbumPageOut)
def list_albums(request, search="", page=1, page_size=50):
    qs = (Playlist.objects
        .filter(type="album", admin_confirmed_correct=True)
        .select_related("album_artist")
        .annotate(track_count=Count("playlisttrack"))
        .order_by("title"))

    if search:
        qs = qs.filter(
            Q(title__icontains=search)
            | Q(album_artist__name__icontains=search)
            | Q(album_artist__display_name__icontains=search)
        )

    paginator = Paginator(qs, page_size)
    page_obj = paginator.get_page(page)

    results = []
    for album in page_obj:
        results.append({
            "id": album.id,
            "title": album.title,
            "album_artist": str(album.album_artist) if album.album_artist else None,
            "display_released": album.display_released,
            "track_count": album.track_count,
        })

    return {
        "results": results,
        "total": paginator.count,
        "page": page_obj.number,
        "page_size": page_size,
    }

@albums_router.get("/{album_id}/", response=AlbumDetailOut)
def get_album(request, album_id: UUID):
    album = (Playlist.objects
            .filter(type="album", admin_confirmed_correct=True, id=album_id)
            .select_related("album_artist")
            .prefetch_related(
                "playlisttrack_set__track__trackartist_set__artist",
                "playlisttrack_set__track__sources",
            ).first())

    if album is None:
        raise HttpError(404, "Album not found")

    tracks = []
    for ptrack in album.playlisttrack_set.all():
        tracks.append(_track_dict(ptrack.track))

    return {
        "id": album.id,
        "title": album.title,
        "album_artist": str(album.album_artist) if album.album_artist else None,
        "display_released": album.display_released,
        "tracks": tracks,
    }


tracks_router = Router()

@tracks_router.get("/{track_id}/stream/")
def stream_track(request, track_id: UUID):
    track = Track.objects.filter(id=track_id).first()
    if track is None:
        raise HttpError(404, "Track not found")

    source = track.sources.filter(missing=False).first()
    if source is None:
        raise HttpError(409, "Track not playable")

    url = (
        f"{settings.NAVIDROME_PUBLIC_URL.rstrip('/')}/rest/stream"
        f"?id={source.navidrome_id}"
        f"&v=1.16.1&c=pickle&format=raw"
        f"&apiKey={settings.NAVIDROME_STREAM_KEY}"
    )

    return HttpResponseRedirect(url)


playlists_router = Router()

def accessible_playlists(user):
    """Returns all Playlist objects given user is allowed to access."""

    return Playlist.objects.filter(
        Q(owner=user) | Q(visibility="public"),
        type="playlist",
    )

def _playlist_detail(playlist):
    tracks = []
    for track in playlist.playlisttrack_set.all():
        tracks.append(_track_dict(track.track))

    return {
        "id": playlist.id,
        "title": playlist.title,
        "visibility": playlist.visibility,
        "tracks": tracks,
    }

@playlists_router.get("/", response=list[PlaylistOut])
def list_playlists(request):
    user = request.auth
    result = []
    for playlist in accessible_playlists(user):
        result.append(_playlist_detail(playlist))
    return result

@playlists_router.post("/", response=PlaylistOut)
def create_playlist(request, data: PlaylistIn):
    with transaction.atomic():
        playlist = Playlist.objects.create(
            title = data.title,
            type="playlist",
            owner=request.auth,
            visibility=data.visibility or "private",
        )

        tracks = []
        for i, track_id in enumerate(data.track_ids, start=1):
            tracks.append(
                PlaylistTrack(playlist=playlist, track_id=track_id, position=i)
            )

        PlaylistTrack.objects.bulk_create(tracks)
    return _playlist_detail(playlist)

@playlists_router.get("/{playlist_id}/", response=PlaylistOut)
def get_playlist(request, playlist_id: UUID):
    playlist = (accessible_playlists(request.auth)
        .filter(id=playlist_id)
        .first())

    if playlist is None:
        raise HttpError(404, "Playlist not found")

    return _playlist_detail(playlist)

@playlists_router.patch("/{playlist_id}/", response=PlaylistOut)
def update_playlist(request, playlist_id: UUID, data: PlaylistIn):
    playlist = Playlist.objects.filter(
        id=playlist_id,
        owner=request.auth,
        type="playlist"
    ).first()

    if playlist is None:
        raise HttpError(404, "Playlist not found")

    with transaction.atomic():
        playlist.title = data.title
        if data.visibility:
            playlist.visibility = data.visibility

        playlist.save()
        PlaylistTrack.objects.filter(playlist=playlist).delete()

        tracks = []
        for i, track_id in enumerate(data.track_ids, start=1):
            tracks.append(
                PlaylistTrack(playlist=playlist, track_id=track_id, position=i)
            )
        PlaylistTrack.objects.bulk_create(tracks)

    return _playlist_detail(playlist)

@playlists_router.delete("/{playlist_id}/")
def delete_playlist(request, playlist_id: UUID):
    deleted, _ = Playlist.objects.filter(
        id=playlist_id,
        owner=request.auth,
        type="playlist"
    ).delete()

    if not deleted:
        raise HttpError(404, "Playlist not found")

    return {
        "ok": True
    }


entries_router = Router()

@entries_router.post("/", response=EntryOut)
def create_entry(request, data: EntryIn):
    collection = Playlist.objects.filter(id=data.collection_id)

    if not collection.exists:
        raise HttpError(404, "Collection not found")

    entry = Entry.objects.create(
        user=request.auth,
        collection_id=data.collection_id,
        log_time=data.log_time or timezone.localdate,
        first_time=data.first_time,
        rating=data.rating,
        liked=data.liked,
        review=data.review,
        tags=data.tags,
    )
    return {
        "id": entry.id,
        "collection_id": entry.collection_id,
        "log_time": entry.log_time,
        "first_time": entry.first_time,
        "rating": str(entry.rating) if entry.rating is not None else None,
        "liked": entry.liked,
        "review": entry.review,
        "tags": entry.tags,
    }

@entries_router.get("/", response=list[EntryOut])
def list_entries(request, collection_id: UUID | None = None):
    entries = Entry.objects.filter(user=request.auth).order_by("-log_time")

    if collection_id:
        entries = entries.filter(collection_id=collection_id)

    results = []
    for entry in entries:
        results.append({
            "id": entry.id,
            "collection_id": entry.collection_id,
            "log_time": entry.log_time,
            "first_time": entry.first_time,
            "rating": str(entry.rating) if entry.rating is not None else None,
            "liked": entry.liked,
            "review": entry.review,
            "tags": entry.tags,
        })
    return results
