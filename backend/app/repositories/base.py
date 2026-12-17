"""Abstract repository interfaces enabling seamless Phase 7 DynamoDB cutover."""

from abc import ABC, abstractmethod
from typing import Any

from app.models.domain import (
    AiConversationRecord,
    AiMessageRecord,
    AiPendingActionRecord,
    MatchPerformanceRecord,
    MatchRecord,
    MatchSquadRecord,
    PlayerRecord,
    RefreshSessionRecord,
    TeamRecord,
    TrainingAttendanceRecord,
    TrainingSessionRecord,
    UserRecord,
)


class UserRepository(ABC):
    """Persistence interface for users, email uniqueness, and refresh sessions."""

    @abstractmethod
    def create_user(self, user: UserRecord) -> UserRecord: ...

    @abstractmethod
    def get_by_id(self, user_id: str) -> UserRecord | None: ...

    @abstractmethod
    def get_by_email(self, email: str) -> UserRecord | None: ...

    @abstractmethod
    def list_users(
        self, *, role: str | None = None, is_active: bool | None = None
    ) -> list[UserRecord]: ...

    @abstractmethod
    def update_role_and_status(self, user_id: str, *, role: str | None = None, is_active: bool | None = None) -> UserRecord | None: ...

    @abstractmethod
    def link_player_profile(self, user_id: str, *, player_id: str, team_id: str) -> None: ...

    @abstractmethod
    def unlink_player_profile(self, user_id: str, *, team_id: str | None = None) -> None: ...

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

    @abstractmethod
    def update_career_summary(self, player_id: str, summary: dict[str, Any]) -> None: ...


class MatchRepository(ABC):
    """Persistence interface for cricket matches, squads, and conflict checks."""

    @abstractmethod
    def create_match(self, match: MatchRecord) -> MatchRecord: ...

    @abstractmethod
    def get_by_id(self, match_id: str) -> MatchRecord | None: ...

    @abstractmethod
    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[MatchRecord]: ...

    @abstractmethod
    def update_match(self, match_id: str, updates: dict[str, Any]) -> MatchRecord | None: ...

    @abstractmethod
    def get_squad(self, match_id: str) -> list[MatchSquadRecord]: ...

    @abstractmethod
    def replace_squad(
        self, match_id: str, members: list[MatchSquadRecord]
    ) -> list[MatchSquadRecord]: ...

    @abstractmethod
    def check_schedule_conflicts(
        self,
        *,
        team_ids: list[str],
        venue: str | None,
        start_time: str,
        end_time: str,
        player_ids: list[str] | None = None,
        exclude_match_id: str | None = None,
        exclude_session_id: str | None = None,
    ) -> None: ...

    @abstractmethod
    def create_match_checked(self, match: MatchRecord) -> MatchRecord: ...

    @abstractmethod
    def update_match_checked(
        self,
        match_id: str,
        updates: dict[str, Any],
        *,
        teams_to_check: list[str],
        venue_to_check: str | None,
        start_time: str,
        end_time: str,
        check_conflicts: bool = True,
    ) -> MatchRecord | None: ...

    @abstractmethod
    def replace_squad_checked(
        self,
        match_id: str,
        members: list[MatchSquadRecord],
        *,
        start_time: str,
        end_time: str,
    ) -> list[MatchSquadRecord]: ...


class PerformanceRepository(ABC):
    """Persistence interface for match-level batting, bowling, and fielding performances."""

    @abstractmethod
    def upsert_performance(self, record: MatchPerformanceRecord) -> MatchPerformanceRecord: ...

    @abstractmethod
    def list_by_match(self, match_id: str) -> list[MatchPerformanceRecord]: ...

    @abstractmethod
    def list_eligible_for_player(
        self,
        player_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    def list_eligible_for_team(
        self,
        team_id: str,
        *,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]: ...


class TrainingRepository(ABC):
    """Persistence interface for training sessions and attendance."""

    @abstractmethod
    def create_session(
        self, session: TrainingSessionRecord, *, participant_player_ids: list[str] | None = None
    ) -> TrainingSessionRecord: ...

    @abstractmethod
    def get_by_id(self, session_id: str) -> TrainingSessionRecord | None: ...

    @abstractmethod
    def list_by_team(
        self,
        team_id: str,
        *,
        status: str | None = None,
        training_type: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[TrainingSessionRecord]: ...

    @abstractmethod
    def update_session(
        self,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord | None: ...

    @abstractmethod
    def get_attendance(self, session_id: str) -> list[TrainingAttendanceRecord]: ...

    @abstractmethod
    def upsert_attendance(
        self, session_id: str, team_id: str, records: list[TrainingAttendanceRecord]
    ) -> list[TrainingAttendanceRecord]: ...

    @abstractmethod
    def list_player_attendance(
        self,
        player_id: str,
        *,
        start_date: str | None = None,
        end_date: str | None = None,
    ) -> list[dict[str, Any]]: ...

    @abstractmethod
    def get_scheduled_player_ids(self, session_id: str) -> list[str]: ...

    @abstractmethod
    def create_session_checked(
        self,
        session: TrainingSessionRecord,
        *,
        participant_player_ids: list[str] | None = None,
    ) -> TrainingSessionRecord: ...

    @abstractmethod
    def update_session_checked(
        self,
        session_id: str,
        updates: dict[str, Any],
        *,
        participant_player_ids: list[str] | None = None,
        team_id: str,
        venue_to_check: str | None,
        start_time: str,
        end_time: str,
        check_conflicts: bool = True,
    ) -> TrainingSessionRecord | None: ...


class AiRepository(ABC):
    """Persistence interface for AI conversations, messages, and confirmation-gated actions."""

    @abstractmethod
    def create_conversation(self, conv: AiConversationRecord) -> AiConversationRecord: ...

    @abstractmethod
    def get_conversation(
        self, conversation_id: str, *, include_deleted: bool = False
    ) -> AiConversationRecord | None: ...

    @abstractmethod
    def list_conversations(
        self, user_id: str, *, team_id: str | None = None
    ) -> list[AiConversationRecord]: ...

    @abstractmethod
    def touch_conversation(self, conversation_id: str, *, updated_at: str) -> None: ...

    @abstractmethod
    def soft_delete_conversation(self, conversation_id: str, *, now_iso: str) -> bool: ...

    @abstractmethod
    def add_message(self, msg: AiMessageRecord) -> AiMessageRecord: ...

    @abstractmethod
    def list_messages(self, conversation_id: str, *, limit: int = 50) -> list[AiMessageRecord]: ...

    @abstractmethod
    def create_pending_action(self, action: AiPendingActionRecord) -> AiPendingActionRecord: ...

    @abstractmethod
    def get_pending_action(self, action_id: str) -> AiPendingActionRecord | None: ...

    @abstractmethod
    def list_pending_actions(self, conversation_id: str) -> list[AiPendingActionRecord]: ...

    @abstractmethod
    def claim_pending_action_for_execution(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]: ...

    @abstractmethod
    def complete_pending_action(
        self,
        action_id: str,
        *,
        status: str,
        resolved_at: str,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
    ) -> AiPendingActionRecord | None: ...

    @abstractmethod
    def reject_pending_action(
        self, action_id: str, *, user_id: str, now_iso: str
    ) -> tuple[str, AiPendingActionRecord | None]: ...


class TrainingPlanRepository(ABC):
    """Persistence interface for saved/approved training plans and linked sessions."""

    @abstractmethod
    def create(self, plan: Any) -> Any: ...

    @abstractmethod
    def get_by_id(self, plan_id: str) -> Any | None: ...

    @abstractmethod
    def list_by_team(
        self, team_id: str, *, player_id: str | None = None, status: str | None = None
    ) -> list[Any]: ...

    @abstractmethod
    def update(self, plan: Any) -> Any: ...

    @abstractmethod
    def link_session(
        self, plan_id: str, session_id: str, *, activity_index: int = 0, created_at: str
    ) -> None: ...

    @abstractmethod
    def list_linked_session_links(self, plan_id: str) -> list[dict[str, Any]]: ...

    @abstractmethod
    def schedule_session_checked(
        self,
        plan_id: str,
        session: TrainingSessionRecord,
        *,
        activity_index: int = 0,
        participant_player_ids: list[str] | None = None,
    ) -> tuple[Any, TrainingSessionRecord]: ...
