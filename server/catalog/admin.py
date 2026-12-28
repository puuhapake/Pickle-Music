import re
from collections import Counter, defaultdict

from django.shortcuts import render, redirect
from django.urls import path, reverse
from django.http import HttpResponseBadRequest
from django.contrib import admin
from django.db import transaction
from django.db.models import Q
from django.db.models.functions import Lower

from catalog.models import Track, Playlist, PlaylistTrack, Artist, TrackArtist, TrackSource, Genre
from catalog.utils import normalize



from django.utils.translation import gettext_lazy as lazy
class UnassignedTrackFilter(admin.SimpleListFilter):
    title = lazy("track assignment")
    parameter_name = "unassigned"

    def lookups(self, request, model_admin):
        return [
            ('yes', lazy("Unassigned (no track)")),
            ('no', lazy("Assigned")),
        ]
    
    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(track__isnull=True)
        if self.value() == 'no':
            return queryset.filter(track__isnull=False)
        return queryset

def resolve_album_artist(artist, track_ids):
    if artist:
        a = Artist.objects.filter(
            Q(name__iexact=artist)
            | Q(display_name__iexact=artist)
        ).first()
        if a:
            return a
        norm = normalize(artist)
        if norm:
            for a in Artist.objects.all():
                if normalize(a.name) == norm:
                    return a
                if a.display_name and normalize(a.display_name) == norm:
                    return a
    
    counts = Counter(
        TrackArtist.objects.filter(
            track_id__in=track_ids, role=TrackArtist.Role.MAIN
        ).values_list("artist_id", flat=True)
    )
    if not counts:
        return None
    top_id = sorted(counts.items(), key=lambda p: (-p[1], p[0]))[0][0]
    return Artist.objects.get(pk=top_id)


class TrackArtistInline(admin.TabularInline):
    model = TrackArtist
    autocomplete_fields = ["artist"]

class TrackSourceInline(admin.TabularInline):
    model = TrackSource
    fields = [
        "navidrome_id", 
        "path", 
        "missing", 
        "duration", 
        "disc_number", 
        "coverart_id",
    ]
    readonly_fields = ["navidrome_id", "path"]
    extra = 0

class PlaylistTrackInline(admin.TabularInline):
    model = PlaylistTrack
    autocomplete_fields = ["track"]

    def get_queryset(self, request):
        return super().get_queryset(request).select_related("track").prefetch_related(
            "track__trackartist_set__artist"
        )


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    list_display = ["name_sortable", "display_name"]
    search_fields = ["name", "display_name"]

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_name_lower=Lower("name"))

    @admin.display(description="Name", ordering="_name_lower")
    def name_sortable(self, obj):
        return obj.name

@admin.action(description="Mark selected tracks as nonalbum")
def mark_nonalbum(modeladmin, request, queryset):
    n = queryset.update(nonalbum=True)
    modeladmin.message_user(request, f"Marked {n} track(s) as nonalbum.")

@admin.action(description="Remove nonalbum designation from selected tracks")
def unmark_nonalbum(modeladmin, request, queryset):
    n = queryset.update(nonalbum=False)
    modeladmin.message_user(request, f"{n} track(s) removed nonalbum mark.")

@admin.register(Track)
class TrackAdmin(admin.ModelAdmin):
    list_display = ["title_sortable", "primary_artists", "duration", "nonalbum"]
    search_fields = ["title", "artists__name"]
    list_filter = ["genres", "nonalbum"]
    inlines = [TrackArtistInline, TrackSourceInline]
    actions = [mark_nonalbum, unmark_nonalbum]

    def get_queryset(self, request):
        return (
            super().get_queryset(request)
            .annotate(_title_lower=Lower("title"))
            .prefetch_related("trackartist_set__artist")
        )
    
    @admin.display(description="Title", ordering="_title_lower")
    def title_sortable(self, obj):
        return obj.title
    
    @admin.display(description="Artists")
    def primary_artists(self, obj):
        return ', '.join(str(a.artist) for a in obj.trackartist_set.all()) or '-'

@admin.action(description="Duplicate selected playlist(s)")
def duplicate_playlists(modeladmin, request, queryset):
    copied = 0
    with transaction.atomic():
        for playlist in queryset:
            is_album = playlist.type == Playlist.Type.ALBUM
            new = Playlist.objects.create(
                title=f"{playlist.title} (copy)",
                type=playlist.type,
                album_artist=playlist.album_artist,
                display_released=playlist.display_released,
                owner=None if is_album else playlist.owner,
                visibility=(
                    Playlist.Visibility.UNUSED if is_album
                    else playlist.visibility
                ),
                admin_confirmed_correct=False,
            )
            for pt in playlist.playlisttrack_set.all():
                PlaylistTrack.objects.create(
                    playlist=new, track=pt.track, position=pt.position,
                )
            copied += 1
    modeladmin.message_user(request, f"Duplicated {copied} playlist(s).")

@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = [
        "title_sortable",
        "type",
        "album_artist",
        "visibility",
        "admin_confirmed_correct",
    ]
    list_filter = ["type", "visibility", "admin_confirmed_correct"]
    search_fields = ["title", "album_artist__name"]
    inlines = [PlaylistTrackInline]
    actions = [duplicate_playlists]

    change_list_template = "admin/catalog/playlist/change_list.html"
    change_form_template = "admin/catalog/playlist/change_form.html"

    def get_queryset(self, request):
        return super().get_queryset(request).annotate(_title_lower=Lower("title"))
    
    @admin.display(description="Title", ordering="_title_lower")
    def title_sortable(self, obj):
        return obj.title

    def get_urls(self):
        custom = [
            path(
                "album-builder/",
                self.admin_site.admin_view(self.album_builder_view),
                name="catalog_playlist_album_builder",
            ),
            path(
                "album-builder/bulk-create/",
                self.admin_site.admin_view(self.album_builder_bulk_create),
                name="catalog_playlist_album_builder_bulk_create",
            ),
            path(
                "album-builder/bulk-nonalbum/",
                self.admin_site.admin_view(self.album_builder_bulk_nonalbum),
                name="catalog_playlist_album_builder_bulk_nonalbum",
            ),
        ]
        return custom + super().get_urls()

    def album_builder_view(self, request):
        show_all = request.GET.get("show_all") == "1"

        tracks = (
            Track.objects
            .filter(sources__missing=False, sources__album_hint__gt="")
            .exclude(playlisttrack__playlist__type=Playlist.Type.ALBUM)
            .prefetch_related("sources", "trackartist_set__artist")
            .distinct()
        )
        if not show_all:
            tracks = tracks.exclude(nonalbum=True)

        groups = defaultdict(list)
        for t in tracks:
            src = next(
                (s for s in t.sources.all() if not s.missing and s.album_hint)
            )
            if src is None:
                continue
            key = (src.album_hint, src.album_artist_hint, src.year_hint)
            groups[key].append((t, src))
        
        for key, items in groups.items():
            items.sort(key=lambda pair: (
                pair[1].disc_number or 0,
                pair[1].track_number_hint or 0,
                pair[1].path,
            ))
        
        context = {
            "groups": [
                {"key": key, "items": items}
                for key, items in sorted(groups.items())
            ],
            **self.admin_site.each_context(request),
        }
        return render(request, "admin/catalog/album_builder.html", context)

    def _extract_groups(self, request):
        indices = set()
        
        for key in request.POST:
            m = re.match(r"^g(\d+)_", key)
            if m:
                indices.add(int(m.group(1)))
        
        for i in sorted(indices):
            if f"g{i}_include" not in request.POST:
                continue
            yield (
                request.POST.get(f"g{i}_album_hint", "").strip(),
                request.POST.get(f"g{i}_album_artist_hint", "").strip(),
                request.POST.get(f"g{i}_year_hint", "").strip(),
                request.POST.getlist(f"g{i}_track_ids"),
            )

    def album_builder_bulk_create(self, request):
        if request.method != "POST":
            return HttpResponseBadRequest()
        
        created = 0
        with transaction.atomic():
            for t in self._extract_groups(request):
                album_hint, album_artist_hint, year_hint, track_ids = t
                if not album_hint or not track_ids:
                    continue

                album_artist = resolve_album_artist(album_artist_hint, track_ids)

                playlist = Playlist.objects.create(
                    title=album_hint,
                    type=Playlist.Type.ALBUM,
                    album_artist=album_artist,
                    display_released=year_hint if re.fullmatch(r"\d{4}", year_hint) else "",
                    visibility=Playlist.Visibility.UNUSED,
                    admin_confirmed_correct=False,
                )

                for position, track_id in enumerate(track_ids, start=1):
                    PlaylistTrack.objects.create(
                        playlist=playlist, track_id=track_id, position=position,
                    )
                created += 1

        self.message_user(request, f"Created {created} album(s).")
        return redirect(
            reverse("admin:catalog_playlist_changelist")
            + "?type__exact=album&admin_confirmed_correct__exact=0"
        )

    def album_builder_bulk_nonalbum(self, request):
        if request.method != "POST":
            return HttpResponseBadRequest()

        track_ids = []
        for _, _, _, ids in self._extract_groups(request):
            track_ids.extend(ids)

        if not track_ids:
            return HttpResponseBadRequest("No tracks selected.")

        n = Track.objects.filter(pk__in=track_ids).update(nonalbum=True)
        self.message_user(request, f"Marked {n} track(s) as nonalbum.")

        return redirect("admin:catalog_playlist_album_builder")


@admin.register(TrackSource)
class TrackSourceAdmin(admin.ModelAdmin):
    list_display = ["path", "navidrome_id", "missing", "track"]
    list_filter = ["missing", UnassignedTrackFilter]
    search_fields = ["path", "navidrome_id", "track__title"]
    autocomplete_fields = ["track"]
    readonly_fields = ["navidrome_id", "path", 
        "album_hint", "album_artist_hint", "track_number_hint", "year_hint"]

    def get_queryset(self, request):
        return (super()
            .get_queryset(request)
            .select_related("track")
            .prefetch_related("track__trackartist_set__artist")
        )


admin.site.register([Genre])
