"""URL routes for chat account links, included from the root URLconf."""

from __future__ import annotations

from django.urls import path

from ops_desk.messaging import api, web

urlpatterns = [
    path("chat-links/", web.chat_link_page, name="chat-links"),
    path("api/chat-links/", api.link_list, name="api-chat-link-list"),
    path("api/chat-links/codes/", api.link_code_create, name="api-chat-link-code-create"),
]
