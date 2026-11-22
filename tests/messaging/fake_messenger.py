"""A fake messenger for the HTTP-seam tests. It records topics and posts, and never calls out."""

from __future__ import annotations

from dataclasses import dataclass, field

from ops_desk.messaging.seam import IncomingMessage, MessengerUnavailableError


@dataclass(frozen=True)
class Post:
    conversation: str
    text: str
    notify: bool


@dataclass
class FakeMessenger:
    """Implements the messaging seam in memory.

    `topics` maps each conversation the fake created to its title, and `topic_groups` maps
    it to the chat group it was opened in. `inbox` holds messages
    that the next `receive` call returns, as if a person had just sent them. Set `reachable`
    to False to make every call fail as if the chat app were down.
    """

    topics: dict[str, str] = field(default_factory=dict)
    topic_groups: dict[str, str] = field(default_factory=dict)
    posts: list[Post] = field(default_factory=list)
    inbox: list[IncomingMessage] = field(default_factory=list)
    reachable: bool = True

    @property
    def provider(self) -> str:
        return "fake"

    def create_topic(self, title: str, group: str) -> str:
        self.fail_if_unreachable()
        conversation = f"topic-{len(self.topics) + 1}"
        self.topics[conversation] = title
        self.topic_groups[conversation] = group
        return conversation

    def post(self, conversation: str, text: str, notify: bool = False) -> None:
        self.fail_if_unreachable()
        self.posts.append(Post(conversation, text, notify))

    def receive(self) -> list[IncomingMessage]:
        self.fail_if_unreachable()
        received, self.inbox = self.inbox, []
        return received

    def fail_if_unreachable(self) -> None:
        if not self.reachable:
            raise MessengerUnavailableError("fake chat app is down")

    def send(self, external_user_id: str, conversation: str, text: str) -> None:
        """Queue a message from a person for the bot to receive."""
        self.inbox.append(IncomingMessage(external_user_id, conversation, text))

    def posts_to(self, conversation: str) -> list[Post]:
        return [post for post in self.posts if post.conversation == conversation]

    def topic_titled(self, prefix: str) -> str:
        """The conversation of the one topic whose title starts with `prefix`."""
        matches = [key for key, title in self.topics.items() if title.startswith(prefix)]
        if len(matches) != 1:
            raise LookupError(f"expected one topic titled {prefix!r}, found {matches}")
        return matches[0]
