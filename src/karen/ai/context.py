"""Conversation context selection for model calls (Day 6).

Turns stored :class:`~karen.memory.conversations.Message` rows into the bounded,
chronological list of :class:`ChatMessage` objects sent to the model.

Rules
-----
1. Only ``user`` / ``assistant`` turns are used (stored ``system`` rows are
   ignored; the live system prompt always comes from :mod:`karen.ai.prompts`).
2. Chronological order is preserved (sorted by message id).
3. Consecutive duplicates (same role + same text) are collapsed to one.
4. At most ``max_history_messages`` messages are considered.
5. The newest messages are kept within a ``max_context_chars`` budget; a single
   oversized message is never cut mid-way, it is dropped together with
   everything older than it.
6. The window never starts with an ``assistant`` turn, so the model always sees
   the question that a remembered answer belongs to.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

from karen.ai.provider import ChatMessage
from karen.config import ConversationConfig
from karen.memory.conversations import Message

_CONTEXT_ROLES = ("user", "assistant")


@dataclass(frozen=True, slots=True)
class ContextWindow:
    """History selected for one model call."""

    messages: list[ChatMessage] = field(default_factory=list)
    available: int = 0          # usable history messages before limits
    duplicates_removed: int = 0
    truncated: bool = False     # True if older messages were left out

    @property
    def total_chars(self) -> int:
        return sum(len(m.content) for m in self.messages)


class ContextBuilder:
    """Selects bounded, ordered, de-duplicated history for the model."""

    def __init__(self, config: ConversationConfig) -> None:
        self._config = config

    @property
    def max_history_messages(self) -> int:
        return self._config.max_history_messages

    def build(self, history: Iterable[Message], *, reserved_chars: int = 0) -> ContextWindow:
        """Return the context window for ``history``.

        Args:
            history:        Stored messages (any order; sorted by id here).
            reserved_chars: Characters already used by the system prompt and
                            current user message; subtracted from the budget.
        """
        ordered = sorted(
            (m for m in history if m.role in _CONTEXT_ROLES and m.content.strip()),
            key=lambda m: m.id,
        )

        deduped: list[Message] = []
        duplicates = 0
        for msg in ordered:
            if deduped and deduped[-1].role == msg.role and deduped[-1].content.strip() == msg.content.strip():
                duplicates += 1
                continue
            deduped.append(msg)

        available = len(deduped)
        candidates = deduped[-self._config.max_history_messages:]
        budget = max(0, self._config.max_context_chars - max(0, reserved_chars))

        selected: list[Message] = []
        used = 0
        for msg in reversed(candidates):
            size = len(msg.content)
            if used + size > budget:
                break
            selected.append(msg)
            used += size
        selected.reverse()

        while selected and selected[0].role == "assistant":
            selected.pop(0)

        return ContextWindow(
            messages=[ChatMessage(m.role, m.content) for m in selected],
            available=available,
            duplicates_removed=duplicates,
            truncated=len(selected) < available,
        )
