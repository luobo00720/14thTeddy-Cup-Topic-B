from __future__ import annotations

from app.models.contracts import QuerySlots, SessionState


class SessionStore:
    def __init__(self) -> None:
        self._sessions: dict[str, SessionState] = {}

    def get(self, session_id: str) -> SessionState:
        if session_id not in self._sessions:
            self._sessions[session_id] = SessionState(session_id=session_id)
        return self._sessions[session_id]

    def save(self, state: SessionState) -> None:
        self._sessions[state.session_id] = state

    def clear(self, session_id: str) -> None:
        self._sessions[session_id] = SessionState(session_id=session_id, slots=QuerySlots())
