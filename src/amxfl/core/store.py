"""Session/state store protocol and isolated in-memory implementation."""
from __future__ import annotations

import asyncio
from typing import Protocol

from amxfl.core.contracts import InteractionTurn, utcnow
from amxfl.core.errors import StateNotFoundError
from amxfl.core.state import GroupState, LearnerState, SessionState


class SessionStore(Protocol):
    async def create_session(self, session: SessionState) -> SessionState: ...
    async def get_session(self, session_id: str) -> SessionState: ...
    async def save_session(self, session: SessionState) -> None: ...
    async def append_turn(self, session_id: str, turn: InteractionTurn) -> SessionState: ...
    async def get_learner(self, session_id: str, learner_id: str) -> LearnerState | None: ...
    async def save_learner(self, learner: LearnerState) -> None: ...
    async def get_group(self, session_id: str) -> GroupState | None: ...
    async def save_group(self, group: GroupState) -> None: ...


class InMemorySessionStore:
    """In-memory store returning defensive copies to prevent shared mutation."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._sessions: dict[str, SessionState] = {}
        self._learners: dict[tuple[str, str], LearnerState] = {}
        self._groups: dict[str, GroupState] = {}

    async def create_session(self, session: SessionState) -> SessionState:
        async with self._lock:
            if session.session_id in self._sessions:
                raise ValueError(f"Session {session.session_id!r} already exists")
            self._sessions[session.session_id] = session.model_copy(deep=True)
            return session.model_copy(deep=True)

    async def get_session(self, session_id: str) -> SessionState:
        async with self._lock:
            try:
                return self._sessions[session_id].model_copy(deep=True)
            except KeyError as exc:
                raise StateNotFoundError(f"Session {session_id!r} was not found") from exc

    async def save_session(self, session: SessionState) -> None:
        async with self._lock:
            if session.session_id not in self._sessions:
                raise StateNotFoundError(f"Session {session.session_id!r} was not found")
            self._sessions[session.session_id] = session.model_copy(deep=True)

    async def append_turn(self, session_id: str, turn: InteractionTurn) -> SessionState:
        async with self._lock:
            try:
                current = self._sessions[session_id]
            except KeyError as exc:
                raise StateNotFoundError(f"Session {session_id!r} was not found") from exc
            updated = current.model_copy(
                update={
                    "interaction_history": (*current.interaction_history, turn),
                    "updated_at": utcnow(),
                }
            )
            self._sessions[session_id] = updated.model_copy(deep=True)
            return updated.model_copy(deep=True)

    async def get_learner(self, session_id: str, learner_id: str) -> LearnerState | None:
        async with self._lock:
            learner = self._learners.get((session_id, learner_id))
            return learner.model_copy(deep=True) if learner is not None else None

    async def save_learner(self, learner: LearnerState) -> None:
        async with self._lock:
            self._learners[(learner.session_id, learner.learner_id)] = learner.model_copy(
                deep=True
            )

    async def get_group(self, session_id: str) -> GroupState | None:
        async with self._lock:
            group = self._groups.get(session_id)
            return group.model_copy(deep=True) if group is not None else None

    async def save_group(self, group: GroupState) -> None:
        async with self._lock:
            self._groups[group.session_id] = group.model_copy(deep=True)

    async def list_sessions(self) -> tuple[SessionState, ...]:
        async with self._lock:
            return tuple(
                session.model_copy(deep=True)
                for session in self._sessions.values()
            )

    async def delete_session(self, session_id: str) -> bool:
        async with self._lock:
            existed = session_id in self._sessions
            self._sessions.pop(session_id, None)
            learner_keys = [
                key for key in self._learners if key[0] == session_id
            ]
            for key in learner_keys:
                self._learners.pop(key, None)
            self._groups.pop(session_id, None)
            return existed

    async def erase_learner(self, session_id: str, learner_id: str) -> bool:
        """Erase a learner's stored state and learner contributions in a session."""
        async with self._lock:
            changed = (session_id, learner_id) in self._learners
            self._learners.pop((session_id, learner_id), None)

            session = self._sessions.get(session_id)
            if session is not None:
                filtered_history = tuple(
                    turn
                    for turn in session.interaction_history
                    if not (
                        turn.speaker_id == learner_id
                        and turn.role == "learner"
                    )
                )
                participants = tuple(
                    participant
                    for participant in session.participant_ids
                    if participant != learner_id
                )
                if (
                    len(filtered_history) != len(session.interaction_history)
                    or len(participants) != len(session.participant_ids)
                ):
                    changed = True
                    self._sessions[session_id] = session.model_copy(
                        update={
                            "interaction_history": filtered_history,
                            "participant_ids": participants,
                            "updated_at": utcnow(),
                        }
                    ).model_copy(deep=True)

            group = self._groups.get(session_id)
            if group is not None:
                participants = tuple(
                    participant
                    for participant in group.participant_ids
                    if participant != learner_id
                )
                snapshots = tuple(
                    snapshot.model_copy(
                        update={
                            "value": {
                                key: value
                                for key, value in snapshot.value.items()
                                if key != learner_id
                            }
                        }
                    )
                    for snapshot in group.participation_distribution
                )
                snapshots_changed = any(
                    learner_id in old.value
                    for old in group.participation_distribution
                )
                if snapshots_changed or len(participants) != len(
                    group.participant_ids
                ):
                    changed = True
                    self._groups[session_id] = group.model_copy(
                        update={
                            "participant_ids": participants,
                            "participation_distribution": snapshots,
                            "updated_at": utcnow(),
                        }
                    ).model_copy(deep=True)
            return changed
