from django.contrib import admin

from .models import Candidate, FeedItem, FeedSource, RepurposeTask


@admin.register(FeedSource)
class FeedSourceAdmin(admin.ModelAdmin):
    list_display = ["name", "account", "kind", "active", "last_synced_at", "last_status"]
    list_filter = ["kind", "active", "account"]
    search_fields = ["name", "url"]


@admin.register(FeedItem)
class FeedItemAdmin(admin.ModelAdmin):
    list_display = ["title", "source", "status", "published_at"]
    list_filter = ["status", "source__kind", "account"]
    search_fields = ["title", "external_id"]


@admin.register(RepurposeTask)
class RepurposeTaskAdmin(admin.ModelAdmin):
    list_display = ["id", "account", "source_publication", "status", "expires_at"]
    list_filter = ["status", "account"]


@admin.register(Candidate)
class CandidateAdmin(admin.ModelAdmin):
    list_display = ["title", "plan", "kind", "status", "rank", "total_score", "ranked_at"]
    list_filter = ["kind", "status", "plan__account"]
    search_fields = ["title"]
    readonly_fields = ["topic", "feed_item", "repurpose_task", "duplicate_of", "proposed_slot"]
