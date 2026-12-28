from django.contrib import admin
from .models import *


from django.utils.translation import gettext_lazy as lazy
class UnassignedTrackFilter(admin.SimpleListFilter):
    title = lazy("track assignment")
    parameter_name = "unassigned"

    def lookups(self, request, model_admin):
        return [
            ('yes', lazy("Unassigned (no track)")),
            ('yes', lazy("Assigned")),
        ]
    
    def queryset(self, request, queryset):
        if self.value() == 'yes':
            return queryset.filter(track__isnull=True)
        if self.value() == 'no':
            return queryset.filter(track__isnull=False)
        return queryset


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


@admin.register(Artist)
class ArtistAdmin(admin.ModelAdmin):
    search_fields = ["name"]

@admin.register(Track)
class TrackAdmin(admin.ModelAdmin):
    inlines = [TrackArtistInline]
    search_fields = ["title", "artists__name"]
    list_filter = ["genres"]
    inlines = [TrackArtistInline, TrackSourceInline]

@admin.register(Playlist)
class PlaylistAdmin(admin.ModelAdmin):
    list_display = [
        "title",
        "type",
        "album_artist",
        "visibility",
        "reviewed",
    ]
    list_filter = ["type", "visibility", "reviewed"]
    search_fields = ["title", "album_artist__name"]
    inlines = [PlaylistTrackInline]

@admin.register(TrackSource)
class TrackSourceAdmin(admin.ModelAdmin):
    list_display = ["path", "navidrome_id", "missing", "track"]
    list_filter = ["missing", UnassignedTrackFilter]
    search_fields = ["path", "navidrome_id", "track__title"]
    autocomplete_fields = ["track"]


admin.site.register([Genre])
