"""Team management business logic and ownership validation."""

from datetime import datetime, timezone
import uuid

from app.core.exceptions import AuthorizationError, NotFoundError, ValidationDomainError
from app.core.logging import audit_log
from app.models.domain import TeamRecord, UserRecord, UserRole
from app.repositories.base import TeamRepository, UserRepository
from app.schemas.team import TeamCreate, TeamResponse, TeamUpdate
from app.utils.sanitize import clean_optional_text, clean_text


def to_team_response(team: TeamRecord) -> TeamResponse:
    """Map internal TeamRecord to TeamResponse schema."""
    return TeamResponse(
        team_id=team.team_id,
        name=team.name,
        club_or_academy=team.club_or_academy,
        sport_type=team.sport_type,
        age_group_or_division=team.age_group_or_division,
        manager_user_id=team.manager_user_id,
        coach_user_ids=team.coach_user_ids,
        season=team.season,
        created_at=team.created_at,
        updated_at=team.updated_at,
    )


class TeamService:
    """Enforce RBAC and ownership rules for cricket teams."""

    def __init__(self, team_repo: TeamRepository, user_repo: UserRepository) -> None:
        self._team_repo = team_repo
        self._user_repo = user_repo

    def create_team(self, payload: TeamCreate, *, current_user: UserRecord) -> TeamResponse:
        """Create a cricket team; only Admins may designate a different manager."""
        if current_user.role not in {UserRole.ADMIN, UserRole.MANAGER}:
            raise AuthorizationError("Only admins or managers can create teams.")

        manager_id = current_user.user_id
        if payload.manager_user_id and payload.manager_user_id != current_user.user_id:
            if current_user.role != UserRole.ADMIN:
                raise AuthorizationError("Only admins can assign another user as team manager.")
            target_mgr = self._user_repo.get_by_id(payload.manager_user_id)
            if not target_mgr:
                raise NotFoundError("Assigned manager user not found.")
            if target_mgr.role not in {UserRole.ADMIN, UserRole.MANAGER}:
                raise ValidationDomainError("Assigned user must hold the manager or admin role.")
            manager_id = target_mgr.user_id

        now = datetime.now(timezone.utc).isoformat()
        team = TeamRecord(
            team_id=str(uuid.uuid4()),
            name=clean_text(payload.name),
            club_or_academy=clean_optional_text(payload.club_or_academy),
            sport_type="cricket",
            age_group_or_division=clean_optional_text(payload.age_group_or_division),
            manager_user_id=manager_id,
            coach_user_ids=[],
            season=clean_optional_text(payload.season),
            created_at=now,
            updated_at=now,
        )
        created = self._team_repo.create_team(team)
        audit_log("team_created", team_id=created.team_id, actor_user_id=current_user.user_id)
        return to_team_response(created)

    def list_teams(self, *, current_user: UserRecord) -> list[TeamResponse]:
        """List teams visible to the authenticated user."""
        teams = (
            self._team_repo.list_all()
            if current_user.role == UserRole.ADMIN
            else self._team_repo.list_for_user(current_user.user_id)
        )
        return [to_team_response(t) for t in teams]

    def get_team(self, team_id: str, *, current_user: UserRecord) -> TeamResponse:
        """Return team details if caller is Admin or an authorized team member."""
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")
        if current_user.role != UserRole.ADMIN and not self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            raise AuthorizationError("You do not have access to this team.")
        return to_team_response(team)

    def update_team(
        self, team_id: str, payload: TeamUpdate, *, current_user: UserRecord
    ) -> TeamResponse:
        """Update team metadata and coach assignments."""
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise NotFoundError("Team not found.")

        if current_user.role != UserRole.ADMIN and team.manager_user_id != current_user.user_id:
            raise AuthorizationError("Only an admin or the team manager can update this team.")

        updates = payload.model_dump(exclude_unset=True)
        updates.pop("sport_type", None)

        if "name" in updates and updates["name"] is not None:
            updates["name"] = clean_text(updates["name"])
        for opt_field in ("club_or_academy", "age_group_or_division", "season"):
            if opt_field in updates:
                updates[opt_field] = clean_optional_text(updates[opt_field])

        if "manager_user_id" in updates and updates["manager_user_id"] is not None:
            if updates["manager_user_id"] != team.manager_user_id and current_user.role != UserRole.ADMIN:
                raise AuthorizationError("Only admins can reassign team managers.")
            mgr = self._user_repo.get_by_id(updates["manager_user_id"])
            if not mgr:
                raise NotFoundError("Assigned manager user not found.")
            if mgr.role not in {UserRole.ADMIN, UserRole.MANAGER}:
                raise ValidationDomainError("Assigned manager must hold the manager or admin role.")

        if "coach_user_ids" in updates and updates["coach_user_ids"] is not None:
            validated_coaches: list[str] = []
            for coach_id in dict.fromkeys(updates["coach_user_ids"]):
                coach = self._user_repo.get_by_id(coach_id)
                if not coach:
                    raise NotFoundError("Assigned coach user not found.")
                if coach.role not in {UserRole.COACH, UserRole.MANAGER, UserRole.ADMIN}:
                    raise ValidationDomainError("Assigned coach user must hold coach, manager, or admin role.")
                validated_coaches.append(coach_id)
            updates["coach_user_ids"] = validated_coaches

        updated = self._team_repo.update_team(team_id, updates)
        if not updated:
            raise NotFoundError("Team not found.")
        audit_log("team_updated", team_id=team_id, actor_user_id=current_user.user_id)
        return to_team_response(updated)
