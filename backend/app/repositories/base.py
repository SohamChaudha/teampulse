"""Abstract repository interfaces enabling seamless Phase 7 DynamoDB cutover."""

from abc import ABC, abstractmethod
from typing import Any

from app.models.domain import PlayerRecord, RefreshSessionRecord, TeamRecord, UserRecord


class UserRepository(ABC):
    """Persistence interface for users, email uniqueness, and refresh sessions."""

    @abstractmethod
    def create_user(self, user: UserRecord) -> UserRecord: ...

    @abstractmethod
    def get_by_id(self, user_id: str) -> UserRecord | None: ...

    @abstractmethod
    def get_by_email(self, email: str) -> UserRecord | None: ...

    @abstractmethod
    def update_role_and_status(self, user_id: str, *, role: str | None = None, is_active: bool | None = None) -> UserRecord | None: ...

    @abstractmethod
    def link_player_profile(self, user_id: str, *, player_id: str, team_id: str) -> None: ...

    @abstractmethod
    def save_refresh_session(self, session: RefreshSessionRecord) -> None: ...

    @abstractmethod
    def get_refresh_session(self, jti: str) -> RefreshSessionRecord | None: ...

    @abstractmethod
    def revoke_refresh_session(self, jti: str) -> None: ...

    @abstractmethod
    def revoke_all_user_refresh_sessions(self, user_id: str) -> None: ...

    @abstractmethod
    def rotate_refresh_session(self, old_jti: str, new_session: RefreshSessionRecord) -> None: ...


class TeamRepository(ABC):
    """Persistence interface for teams and memberships."""

    @abstractmethod
    def create_team(self, team: TeamRecord) -> TeamRecord: ...

    @abstractmethod
    def get_by_id(self, team_id: str) -> TeamRecord | None: ...

    @abstractmethod
    def list_all(self) -> list[TeamRecord]: ...

    @abstractmethod
    def list_for_user(self, user_id: str) -> list[TeamRecord]: ...

    @abstractmethod
    def update_team(self, team_id: str, updates: dict[str, Any]) -> TeamRecord | None: ...

    @abstractmethod
    def is_user_team_member(self, team_id: str, user_id: str) -> bool: ...


class PlayerRepository(ABC):
    """Persistence interface for cricket players."""

    @abstractmethod
    def create_player(self, player: PlayerRecord) -> PlayerRecord: ...

    @abstractmethod
    def get_by_id(self, player_id: str, *, include_archived: bool = False) -> PlayerRecord | None: ...

    @abstractmethod
    def list_by_team(
        self,
        team_id: str,
        *,
        search: str | None = None,
        playing_role: str | None = None,
        status: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[PlayerRecord], int]: ...

    @abstractmethod
    def update_player(self, player_id: str, updates: dict[str, Any]) -> PlayerRecord | None: ...

    @abstractmethod
    def archive_player(self, player_id: str, *, archived_at: str) -> PlayerRecord | None: ...
