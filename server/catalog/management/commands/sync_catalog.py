import re

import requests
from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from catalog.models import Artist, Genre, Track, TrackArtist, TrackSource
from catalog.utils import normalize


def split_genres(genre_str):
    """Split genres on literal backslash, stripped, preserving order."""
    if not genre_str:
        return []
    
    result = []
    for p in re.split(r"\\", genre_str):
        if not p.strip():
            continue
        result.append(p.strip())
    return result

def fetch_all_songs():
    base_url = settings.NAVIDROME_INTERNAL_URL.rstrip("/")
    api_key = settings.NAVIDROME_SYNC_KEY
    if not api_key:
        raise CommandError("SYNC API key is not set. Add it to .env (server)")

    auth = {
        "apiKey": api_key,
        "v": "1.16.1",
        "c": "pickle-sync",
        "f": "json",
    }

    songs = []
    offset = 0
    page_size = 500

    # TODO refactor - self documenting, nested or helper function?
    while True:
        params = {
            **auth,
            "query": "",
            "songCount": page_size,
            "songOffset": offset,
            "albumCount": 0,
            "artistCount": 0,
        }

        try:
            resp = requests.get(
                f"{base_url}/rest/search3", params=params, timeout=30
            )
            resp.raise_for_status()
        except requests.RequestException as e:
            raise CommandError(f"Failed to reach Navidrome at {base_url}: {e}")

        data = resp.json().get("subsonic-response", {})
        if data.get("status") != "ok":
            raise CommandError(
                f"Navidrome error: {data.get('error', 'unknown')}"
            )

        page = data.get("searchResult3", {}).get("song", [])
        songs.extend(page)
        if len(page) < page_size:
            break
        offset += page_size

    return songs


class Command(BaseCommand):
    help = "Sync catalog with Navidrome's indexed files."

    def add_arguments(self, parser):
        parser.add_argument(
            "--commit", action="store_true",
            help="Accept changes."
        )
        parser.add_argument(
            "--force", action="store_true",
            help="Proceed even if Navidrome returns 0 songs."
        )

    def handle(self, *args, **options):
        accept = options["commit"]

        self.stdout.write(f"Fetch songs (Navidrome {settings.NAVIDROME_INTERNAL_URL})...")
        songs = fetch_all_songs()
        self.stdout.write(f"Fetched {len(songs)} songs.")

        if len(songs) == 0 and TrackSource.objects.exists():
            self.stdout.write(self.style.WARNING(
                "WARNING: Navidrome returned 0 songs but sources exist. "
                "All sources will be marked missing."
            ))
            if not options["force"]:
                raise CommandError("Aborting. Use --force to proceed.")

        if not accept:
            self.stdout.write(self.style.WARNING("Preview changes."))

        report = {
            "created_tracks": [],
            "linked_sources": [],
            "updated_sources": [],
            "unresolved_sources": [],
            "missing_sources": [],
        }

        artist_lookup = {}
        for a in Artist.objects.all():
            _name = normalize(a.name)
            artist_lookup[_name] = a
            if a.display_name:
                artist_lookup.setdefault(normalize(a.display_name), a)

        with transaction.atomic():
            seen_ids = {song["id"] for song in songs}
            seen_paths = {song["path"].lower() for song in songs}

            sources_by_id = {}
            sources_by_path = {}

            for source in TrackSource.objects.all():
                sources_by_id[source.navidrome_id] = source
                sources_by_path.setdefault(source.path.lower(), source)

                if source.missing:
                    continue

                present = (
                    source.navidrome_id in seen_ids
                    or source.path.lower() in seen_paths
                )

                if not present:
                    source.missing = True
                    source.save(update_fields=["missing"])
                    report["missing_sources"].append(source.path)

            unassigned_tracks = {}
            for track in (
                Track.objects.exclude(sources__missing=False)
                .prefetch_related("trackartist_set__artist")
            ):
                _title = normalize(track.title)
                unassigned_tracks.setdefault(_title, []).append(track)

            for song in songs:
                self._process_song(
                    song, report, artist_lookup, unassigned_tracks,
                    sources_by_id, sources_by_path,
                )
            
            if not accept:
                # undo
                transaction.set_rollback(True)

        self._print_report(report, accept)

    def _process_song(self, song, report, artist_lookup, 
        unassigned_tracks, sources_by_id, sources_by_path
    ):
        source = (
            sources_by_id.get(song["id"])
            or sources_by_path.get(song["path"].lower())
        )

        if source is not None:
            fields = self._update_source(source, song)
            if fields:
                report["updated_sources"].append((source.path, fields))
            return

        candidates = self._find_candidates(song, unassigned_tracks)
        if len(candidates) == 1:
            track = candidates[0]
            self._create_source(song, track)
            report["linked_sources"].append((song["path"], track.title))
        elif len(candidates) == 0:
            track = self._create_track_from_song(song, artist_lookup)
            self._create_source(song, track)
            report["created_tracks"].append(track.title)
        else:
            self._create_source(song, None)
            report["unresolved_sources"].append({
                "path": song["path"],
                "candidates": [c.title for c in candidates],
            })

    def _update_source(self, source, song):
        fields = []

        def changed(key, current):
            return song.get(key) is not None and current != song[key]

        if source.navidrome_id != song["id"]:
            source.navidrome_id = song["id"]
            fields.append("navidrome_id")
        if source.path != song["path"]:
            source.path = song["path"]
            fields.append("path")
        
        if changed("duration", source.duration):
            source.duration = song["duration"]
            fields.append("duration")
        if changed("discNumber", source.disc_number):
            source.disc_number = song["discNumber"]
            fields.append("disc_number")
        if changed("coverArt", source.coverart_id):
            source.coverart_id = song["coverArt"]
            fields.append("coverart_id")

        # Hints
        if changed("album", source.album_hint):
            source.album_hint = song["album"]
            fields.append("album_hint")
        if changed("albumArtist", source.album_artist_hint):
            source.album_artist_hint = song["albumArtist"]
            fields.append("album_artist_hint")
        if changed("track", source.track_number_hint):
            source.track_number_hint = song["track"]
            fields.append("track_number_hint")
        if song.get("year") is not None and source.year_hint != str(song["year"]):
            source.year_hint = str(song["year"])
            fields.append("year_hint")

        if source.missing:
            source.missing = False
            fields.append("missing")
        if fields:
            source.save(update_fields=fields)

        return fields

    def _find_candidates(self, song, unassigned_tracks):
        title = normalize(song["title"])
        song_artists = {normalize(a["name"]) for a in self._song_artists(song)}
        song_duration = song.get("duration")

        candidates = []
        for track in unassigned_tracks.get(title, []):
            track_artists = {
                normalize(ta.artist.name) for ta in track.trackartist_set.all()
            }

            if not song_artists.issubset(track_artists):
                continue

            if track.duration is not None and song_duration is not None:
                if abs(track.duration - song_duration) > 2:
                    continue
            candidates.append(track)

        return candidates

    def _song_artists(self, song):
        artists = song.get("artists")
        if artists:
            return artists
        return [{"name": song.get("artist", "")}]

    def _create_source(self, song, track):
        return TrackSource.objects.create(
            track=track,
            navidrome_id=song["id"],
            path=song["path"],
            duration=song.get("duration"),
            disc_number=song.get("discNumber"),
            coverart_id=song.get("coverArt"),
            album_hint=song.get("album") or "",
            album_artist_hint=song.get("albumArtist") or "",
            track_number_hint=song.get("track"),
            year_hint=str(song["year"]) if song.get("year") is not None else "",
            missing=False,
        )

    def _create_track_from_song(self, song, artist_lookup):
        track = Track.objects.create(
            title=song["title"],
            duration=song.get("duration"),
        )

        seen = set()
        for i, artist_data in enumerate(self._song_artists(song), start=1):
            name = artist_data["name"]
            key = normalize(name)
            if key in seen:
                continue
            seen.add(key)
            artist = artist_lookup.get(key)
            if artist is None:
                artist = Artist.objects.create(name=name)
                artist_lookup[key] = artist
            TrackArtist.objects.create(
                track=track,
                artist=artist,
                position=i,
                role=TrackArtist.Role.MAIN,
            )

        for genre_name in split_genres(song.get("genre", "")):
            genre = Genre.objects.filter(name__iexact=genre_name).first()
            if genre is None:
                genre = Genre.objects.create(name=genre_name)
            track.genres.add(genre)

        return track

    def _print_report(self, report, accept):
        prefix = "Would " if not accept else ""
        limit = 50

        def _list(items, fmt):
            for item in items[:limit]:
                self.stdout.write(f"  - {fmt(item)}")
            if len(items) > limit:
                self.stdout.write(f"  ... and {len(items) - limit} more")

        self.stdout.write("")

        if report["created_tracks"]:
            self.stdout.write(f"{prefix}create {len(report['created_tracks'])} tracks:")
            _list(report["created_tracks"], lambda t: t)

        if report["linked_sources"]:
            self.stdout.write(
                f"{prefix}link {len(report['linked_sources'])} sources to existing tracks:"
            )
            _list(report["linked_sources"], lambda p: f"{p[0]} -> {p[1]}")

        if report["updated_sources"]:
            self.stdout.write(f"{prefix}update {len(report['updated_sources'])} sources:")
            _list(report["updated_sources"], lambda p: f"{p[0]}: {', '.join(p[1])}")

        if report["unresolved_sources"]:
            self.stdout.write(
                f"{prefix}flag {len(report['unresolved_sources'])} unresolved sources:"
            )
            _list(
                report["unresolved_sources"],
                lambda u: f"{u['path']}: candidates: {u['candidates']}",
            )

        if report["missing_sources"]:
            self.stdout.write(
                f"{prefix}mark {len(report['missing_sources'])} sources as missing:"
            )
            _list(report["missing_sources"], lambda p: p)

        self.stdout.write("")
        self.stdout.write(
            f"Summary: {len(report['created_tracks'])} created, "
            f"{len(report['linked_sources'])} linked, "
            f"{len(report['updated_sources'])} updated, "
            f"{len(report['unresolved_sources'])} unresolved, "
            f"{len(report['missing_sources'])} missing."
        )
        if not accept:
            self.stdout.write(self.style.WARNING("No changes committed. Use --commit to accept."))
