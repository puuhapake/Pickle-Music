from uuid import UUID
from typing import Optional
from ninja import Schema
from datetime import datetime


class ArtistOut(Schema):
    id: UUID
    name: str
    role: str
    position: int

class TrackOut(Schema):
    id: UUID
    title: str
    duration: Optional[int]
    playable: bool
    artists: list[ArtistOut]

class AlbumListOut(Schema):
    id: UUID
    title: str
    album_artist: Optional[str]
    display_released: str
    track_count: int

class AlbumDetailOut(Schema):
    id: UUID
    title: str
    album_artist: Optional[str]
    display_released: str
    tracks: list[TrackOut]

class AlbumPageOut(Schema):
    results: list[AlbumListOut]
    total: int
    page: int
    page_size: int

class PlaylistIn(Schema):
    title: str
    visibility: str = "private"
    track_ids: list[UUID]

class PlaylistOut(Schema):
    id: UUID
    title: str
    visibility: str
    tracks: list[TrackOut]

class EntryIn(Schema):
    collection_id: Optional[UUID] = None
    track_id: Optional[UUID] = None
    log_time: Optional[datetime] = None
    first_time: bool = True
    rating: Optional[float] = None
    liked: bool = False
    review: str = ""
    tags: list[str] = []

class EntryOut(Schema):
    id: UUID
    target_type: str
    collection_id: Optional[UUID]
    collection_title: Optional[str]
    track_id: Optional[UUID]
    track_title: Optional[str]
    log_time: datetime
    first_time: bool
    rating: Optional[str]
    liked: bool
    review: str
    tags: list[str]
