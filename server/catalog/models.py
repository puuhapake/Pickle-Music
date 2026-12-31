import uuid

from django.conf import settings
from django.core.validators import RegexValidator
from django.db import models
from django.utils import timezone


class Base(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    created = models.DateTimeField(auto_now_add=True)
    updated = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True


class Artist(Base):
    name = models.CharField(max_length=500, unique=True)
    display_name = models.CharField(max_length=500, blank=True)
    # MusicBrainz will be used as a fallback library for non-catalog items.
    mbid = None

    def __str__(self):
        return self.display_name or self.name

class Genre(models.Model):
    name = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return self.name

class Track(Base):
    title = models.CharField(max_length=500)
    duration = models.PositiveIntegerField(null=True, blank=True)
    artists = models.ManyToManyField(Artist, through="TrackArtist")
    genres = models.ManyToManyField(Genre, blank=True)
    mbid = None

    # True=Does not belong on an album, and is hidden from album builder.
    # Intended for loose singles and B-sides.
    nonalbum = models.BooleanField(default=False)

    @property
    def playable(self):
        return self.sources.filter(missing=False).exists()
    
    def __str__(self):
        artists = list(self.trackartist_set.all())
        if not artists:
            return self.title
        names = [str(a.artist) for a in artists[:2]]
        extra = f" +{len(artists) - 2}" if len(artists) > 2 else ""
        return f"{self.title} - {', '.join(names)}{extra}"

class TrackArtist(models.Model):
    class Role(models.TextChoices):
        MAIN = "main"
        FEAT = "featured"

    track = models.ForeignKey(Track, on_delete=models.CASCADE)
    artist = models.ForeignKey(Artist, on_delete=models.PROTECT)
    position = models.PositiveSmallIntegerField(default=1)
    role = models.CharField(max_length=10, choices=Role, default=Role.MAIN)

    class Meta:
        ordering = ["position"]
        constraints = [models.UniqueConstraint(
            fields=["track", "artist"],
            name="unique_track_artist"
        )]

class TrackSource(Base):
    track = models.ForeignKey(
        Track, on_delete=models.SET_NULL, 
        null=True, blank=True,
        related_name="sources"
    )
    
    navidrome_id = models.CharField(max_length=100, unique=True)
    path = models.CharField(max_length=1000)
    missing = models.BooleanField(default=False)

    duration = models.PositiveIntegerField(null=True, blank=True)
    disc_number = models.PositiveSmallIntegerField(null=True, blank=True)
    coverart_id = models.CharField(max_length=100, null=True, blank=True)

    # Hints only aid admin panel curation. The system does not use them.
    # Based on embedded file tags.
    album_hint = models.CharField(max_length=500, blank=True)
    album_artist_hint = models.CharField(max_length=500, blank=True)
    track_number_hint = models.PositiveSmallIntegerField(null=True, blank=True)
    year_hint = models.CharField(max_length=4, blank=True)

class Playlist(Base):
    class Type(models.TextChoices):
        ALBUM = "album"
        PLAYLIST = "playlist"

    class Visibility(models.TextChoices):
        PRIVATE = "private"
        FRIENDS_ONLY = "friends"
        PUBLIC = "public"
        UNUSED = "unused"

    title = models.CharField(max_length=500)
    type = models.CharField(max_length=10, choices=Type)
    album_artist = models.ForeignKey(
        Artist, 
        null=True, blank=True, 
        on_delete=models.PROTECT
    )

    display_released = models.CharField(
        max_length = 10, blank=True,
        validators=[RegexValidator(r"^\d{4}(-\d{2}(-\d{2})?)?$")]
    )

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, 
        null=True, blank=True, 
        on_delete=models.CASCADE
    )

#    mbid = None # When missing from catalog, fall back to MusicBrainz.
    visibility = models.CharField(
        max_length=10, choices=Visibility, default=Visibility.PRIVATE
    )
    tracks = models.ManyToManyField(Track, through="PlaylistTrack")
    admin_confirmed_correct = models.BooleanField(default=False)

    class Meta:
        constraints = [
            models.CheckConstraint(
                condition=models.Q(type="playlist", owner__isnull=False)
                | models.Q(type="album", owner__isnull=True),
                name="no_user_owns_album"
            ),
            models.CheckConstraint(
                condition=models.Q(type="album", visibility="unused")
                | models.Q(type="playlist"),
                name="album_visibility_unused"
            ),
        ]
    
    def __str__(self):
        return self.title

class PlaylistTrack(models.Model):
    playlist = models.ForeignKey(Playlist, on_delete=models.CASCADE)
    track = models.ForeignKey(Track, on_delete=models.PROTECT)
    position = models.PositiveIntegerField()

    class Meta:
        ordering = ["position"]

class Entry(Base):
    class TargetType(models.TextChoices):
        COLLECTION = "collection"
        TRACK = "track"
    
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE)
    
    target_type = models.CharField(max_length=10, choices=TargetType)
    collection = models.ForeignKey(
        Playlist, null=True, blank=True,
        on_delete=models.CASCADE, related_name="entries")
    track = models.ForeignKey(
        Track, null=True, blank=True,
        on_delete=models.SET_NULL, related_name="entries")
    
    log_time = models.DateTimeField(default=timezone.now)
    first_time = models.BooleanField(default=True)
    
    rating = models.DecimalField(
        max_digits=2, decimal_places=1, null=True, blank=True)
    liked = models.BooleanField(default=False)
    review = models.TextField(blank=True)
    tags = models.JSONField(default=list, blank=True)

    class Meta:
        constraints = [
            models.CheckConstraint(condition=~models.Q(
                collection__isnull=False, 
                track__isnull=False),
                name="entry_at_most_one_target",
            ),
        ]
