"""Personalized cricket training recommendation generator with injury and Gemini safeguards."""

from datetime import datetime, timezone
import json
import re
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.agents.drill_catalog import CRICKET_DRILL_CATALOG, CricketDrillTemplate
from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.core.config import Settings
from app.core.exceptions import AuthorizationError, ValidationDomainError
from app.models.domain import (
    EvidenceSufficiency,
    PlayerStatus,
    SessionStatus,
    TrainingPlanScope,
    TrainingType,
    UserRecord,
    UserRole,
)
from app.repositories.base import TeamRepository, TrainingRepository
from app.schemas.analysis import (
    PlayerAssessmentReport,
    TrainingActivityItem,
    TrainingRecommendationDraft,
)
from app.services.strength_weakness_service import StrengthWeaknessService
from app.utils.sanitize import clean_optional_text, clean_text

_UNSAFE_SCIENTIFIC_OR_MEDICAL_PATTERNS = (
    re.compile(r"\b(guaranteed improvement|100% guarantee|scientifically proven|medically cleared)\b", re.I),
    re.compile(r"\b(diagnosed|diagnosis|torn ligament|fracture|concussion|proves weakness against spin)\b", re.I),
)


class _GeminiActivitiesPayload(BaseModel):
    title: str = Field(min_length=5, max_length=120)
    objectives: str = Field(min_length=10, max_length=500)
    activities: list[TrainingActivityItem] = Field(min_length=1, max_length=6)


class CoachingService:
    """Build role-aligned, injury-safe, evidence-backed draft training recommendations."""

    def __init__(
        self,
        *,
        strength_weakness: StrengthWeaknessService,
        team_repo: TeamRepository,
        training_repo: TrainingRepository,
        settings: Settings | None = None,
        thresholds: AnalysisThresholds = DEFAULT_ANALYSIS_THRESHOLDS,
    ) -> None:
        self._assessor = strength_weakness
        self._team_repo = team_repo
        self._training_repo = training_repo
        self._settings = settings
        self._thresholds = thresholds

    def _require_staff_member(self, team_id: str, current_user: UserRecord) -> None:
        team = self._team_repo.get_by_id(team_id)
        if not team:
            raise AuthorizationError("Team not found or inaccessible.")
        if current_user.role == UserRole.ADMIN:
            return
        if current_user.role == UserRole.MANAGER and team.manager_user_id == current_user.user_id:
            return
        if current_user.role == UserRole.COACH and self._team_repo.is_user_team_member(
            team_id, current_user.user_id
        ):
            return
        raise AuthorizationError(
            "Only admins, team managers, or assigned coaches can generate training recommendations."
        )

    def _resolve_scope_and_duration(
        self, plan_scope: str, duration_days: int | None
    ) -> tuple[TrainingPlanScope, int, int]:
        try:
            scope = TrainingPlanScope(plan_scope)
        except ValueError as exc:
            raise ValidationDomainError(
                "plan_scope must be 'single_session', 'weekly', or 'custom'."
            ) from exc

        if scope == TrainingPlanScope.SINGLE_SESSION:
            return scope, 1, 1
        if scope == TrainingPlanScope.WEEKLY:
            return scope, 7, 3

        days = duration_days if duration_days is not None else 7
        if (
            days < self._thresholds.plan_min_duration_days
            or days > self._thresholds.plan_max_duration_days
        ):
            raise ValidationDomainError(
                f"duration_days must be between {self._thresholds.plan_min_duration_days} "
                f"and {self._thresholds.plan_max_duration_days}."
            )
        target_count = max(2, min(5, (days + 2) // 3))
        return scope, days, target_count

    def _select_catalog_drills(
        self,
        *,
        report: PlayerAssessmentReport,
        target_count: int,
        injury_restricted: bool,
    ) -> list[CricketDrillTemplate]:
        if injury_restricted:
            safe_pool = [d for d in CRICKET_DRILL_CATALOG if d.injury_safe]
            return safe_pool[: min(target_count, len(safe_pool))]

        role = report.playing_role
        weakness_ids = [f.finding_id for f in report.weaknesses]
        strength_ids = [f.finding_id for f in report.strengths]

        scored: list[tuple[int, CricketDrillTemplate]] = []
        for drill in CRICKET_DRILL_CATALOG:
            if drill.injury_safe:
                continue
            score = 0
            if role in drill.roles:
                score += 2
            if any(tag in weakness_ids for tag in drill.finding_tags):
                score += 6
            elif any(tag in strength_ids for tag in drill.finding_tags):
                score += 3
            if drill.training_type == "general_practice" and report.insufficient_data:
                score += 4
            scored.append((score, drill))

        scored.sort(key=lambda pair: (-pair[0], pair[1].drill_id))
        chosen = [pair[1] for pair in scored[:target_count]]
        return chosen or [d for d in CRICKET_DRILL_CATALOG if not d.injury_safe][:target_count]

    def _template_to_activity(
        self,
        tmpl: CricketDrillTemplate,
        *,
        report: PlayerAssessmentReport,
        injury_restricted: bool,
    ) -> TrainingActivityItem:
        matching_finding = next(
            (
                f
                for f in report.weaknesses + report.strengths
                if f.finding_id in tmpl.finding_tags
            ),
            None,
        )
        if injury_restricted:
            reason = (
                f"Player status is '{report.status}'; high-intensity physical drills are withheld "
                "until coach/medical clearance."
            )
            evidence = f"Recorded player availability status: {report.status}."
        elif report.insufficient_data:
            reason = (
                "Exploratory foundational activity while additional completed match history is gathered."
            )
            evidence = (
                report.insufficient_data_reason
                or "Insufficient completed match sample for targeted weakness diagnosis."
            )
        elif matching_finding is not None:
            reason = f"Addresses '{matching_finding.title}': {matching_finding.possible_explanation}"
            evidence = matching_finding.measured_facts
        else:
            reason = f"Role-aligned {report.playing_role} skill reinforcement."
            evidence = (
                f"Based on {report.analysis.analysis_period.total_completed_matches} completed "
                f"{report.evaluated_format or 'team'} matches."
            )

        return TrainingActivityItem(
            training_objective=tmpl.training_objective,
            training_type=tmpl.training_type,
            drill_name=tmpl.drill_name,
            drill_description=tmpl.drill_description,
            duration_minutes=tmpl.default_duration_minutes,
            intensity="low" if injury_restricted else tmpl.intensity,
            reason_for_recommendation=reason[:400],
            supporting_evidence=evidence[:400],
            measurable_improvement_target=tmpl.measurable_improvement_target,
            recovery_notes=tmpl.recovery_notes,
        )

    @staticmethod
    def _validate_activities_safety(
        activities: list[TrainingActivityItem], *, injury_restricted: bool
    ) -> bool:
        valid_types = {str(t) for t in TrainingType}
        for act in activities:
            if act.training_type not in valid_types:
                return False
            if injury_restricted and (
                act.intensity != "low" or act.training_type == str(TrainingType.FITNESS)
            ):
                return False
            joined = " ".join(
                (
                    act.training_objective,
                    act.drill_name,
                    act.drill_description,
                    act.reason_for_recommendation,
                    act.measurable_improvement_target,
                )
            )
            if any(pat.search(joined) for pat in _UNSAFE_SCIENTIFIC_OR_MEDICAL_PATTERNS):
                return False
        return True

    def _try_gemini_refinement(
        self,
        *,
        report: PlayerAssessmentReport,
        coach_objectives: str | None,
        scope: TrainingPlanScope,
        days: int,
        target_count: int,
        injury_restricted: bool,
        fallback_title: str,
        fallback_objectives: str,
        fallback_activities: list[TrainingActivityItem],
    ) -> tuple[str, str, list[TrainingActivityItem], str]:
        if not self._settings or not self._settings.has_valid_gemini_credentials:
            return fallback_title, fallback_objectives, fallback_activities, "deterministic"

        context_payload = {
            "player_name": report.full_name,
            "playing_role": report.playing_role,
            "player_status": report.status,
            "injury_restricted": injury_restricted,
            "evaluated_format": report.evaluated_format,
            "evidence_sufficiency": str(report.overall_sufficiency),
            "exploratory_only": report.insufficient_data,
            "plan_scope": str(scope),
            "duration_days": days,
            "requested_activities_count": target_count,
            "coach_objectives": coach_objectives,
            "weaknesses": [w.model_dump() for w in report.weaknesses],
            "strengths": [s.model_dump() for s in report.strengths],
            "baseline_activities": [a.model_dump() for a in fallback_activities],
        }
        prompt = (
            "Refine these cricket training recommendations into concise coaching JSON matching "
            "{title, objectives, activities}.\n"
            "Strict rules:\n"
            "1. Keep exact factual supporting metrics; never invent numbers or scientific/guaranteed claims.\n"
            "2. Allowed training_type values: batting, bowling, fielding, fitness, wicketkeeping, general_practice.\n"
            "3. If injury_restricted is true, EVERY activity MUST have intensity='low' and training_type='general_practice' with medical/coach clearance notes.\n"
            "4. Never claim unproven causes (e.g. weakness against spin).\n\n"
            f"INPUT:\n{json.dumps(context_payload)}"
        )
        try:
            client = genai.Client(
                api_key=self._settings.google_api_key.strip(),
                http_options=types.HttpOptions(timeout=20000),
            )
            resp = client.models.generate_content(
                model=self._settings.gemini_model,
                contents=prompt,
                config=types.GenerateContentConfig(
                    temperature=0.2,
                    max_output_tokens=1024,
                    response_mime_type="application/json",
                ),
            )
            parsed = _GeminiActivitiesPayload.model_validate_json((resp.text or "").strip())
            if any(
                pat.search(f"{parsed.title} {parsed.objectives}")
                for pat in _UNSAFE_SCIENTIFIC_OR_MEDICAL_PATTERNS
            ):
                return fallback_title, fallback_objectives, fallback_activities, "deterministic"
            if not self._validate_activities_safety(
                parsed.activities, injury_restricted=injury_restricted
            ):
                return fallback_title, fallback_objectives, fallback_activities, "deterministic"
            return (
                clean_text(parsed.title)[:120],
                clean_text(parsed.objectives)[:500],
                parsed.activities[:target_count],
                "gemini",
            )
        except Exception:
            return fallback_title, fallback_objectives, fallback_activities, "deterministic"

    def generate_player_recommendation(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        plan_scope: str = "weekly",
        duration_days: int | None = None,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        coach_objectives: str | None = None,
        use_llm: bool = False,
    ) -> TrainingRecommendationDraft:
        """Generate a personalized draft training recommendation without saving to training_plans."""
        report = self._assessor.assess_player(
            player_id,
            current_user=current_user,
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
            use_llm_explanation=False,
        )
        self._require_staff_member(report.team_id, current_user)

        scope, resolved_days, target_count = self._resolve_scope_and_duration(
            plan_scope, duration_days
        )
        clean_objectives = clean_optional_text(coach_objectives)
        injury_restricted = report.status in {str(PlayerStatus.INJURED), str(PlayerStatus.INACTIVE)}

        # Inspect upcoming sessions already booked for context
        now_iso = datetime.now(timezone.utc).isoformat()
        upcoming_sessions = [
            s
            for s in self._training_repo.list_by_team(
                report.team_id, status=str(SessionStatus.SCHEDULED)
            )
            if s.end_time >= now_iso
        ]

        templates = self._select_catalog_drills(
            report=report,
            target_count=target_count,
            injury_restricted=injury_restricted,
        )
        fallback_activities = [
            self._template_to_activity(tmpl, report=report, injury_restricted=injury_restricted)
            for tmpl in templates
        ]

        if injury_restricted:
            fallback_title = f"{report.full_name} — Low-Impact Recovery & Review Plan"
            fallback_objectives = (
                f"Maintain tactical preparation safely while player availability is '{report.status}'; "
                "require coach/medical clearance before physical drills."
            )
        elif report.insufficient_data:
            fallback_title = f"{report.full_name} — Exploratory {scope.value.replace('_', ' ').title()} Plan"
            fallback_objectives = (
                clean_objectives
                or f"Build foundational {report.playing_role} skills while collecting match evidence."
            )
        else:
            focus_titles = ", ".join(w.title for w in report.weaknesses[:2]) or f"{report.playing_role} development"
            fallback_title = f"{report.full_name} — {scope.value.replace('_', ' ').title()} Cricket Plan"
            fallback_objectives = (
                clean_objectives
                or f"Targeted {resolved_days}-day focus: {focus_titles}."
            )

        if use_llm:
            title, objectives, activities, gen_source = self._try_gemini_refinement(
                report=report,
                coach_objectives=clean_objectives,
                scope=scope,
                days=resolved_days,
                target_count=target_count,
                injury_restricted=injury_restricted,
                fallback_title=fallback_title,
                fallback_objectives=fallback_objectives,
                fallback_activities=fallback_activities,
            )
        else:
            title, objectives, activities, gen_source = (
                fallback_title,
                fallback_objectives,
                fallback_activities,
                "deterministic",
            )

        baseline_metrics = {
            "evaluated_format": report.evaluated_format,
            "matches_played": report.analysis.batting.matches_played,
            "batting_average": report.analysis.batting.batting_average,
            "strike_rate": report.analysis.batting.strike_rate,
            "bowling_average": report.analysis.bowling.bowling_average,
            "economy_rate": report.analysis.bowling.economy_rate,
            "total_wickets": report.analysis.bowling.total_wickets,
            "attendance_percentage": report.analysis.training.overall_summary.get(
                "attendance_percentage"
            ),
        }
        evidence_snapshot = {
            "overall_sufficiency": str(report.overall_sufficiency),
            "exploratory_only": report.insufficient_data,
            "strengths": [s.model_dump() for s in report.strengths],
            "weaknesses": [w.model_dump() for w in report.weaknesses],
            "observations": [o.model_dump() for o in report.observations],
        }
        disclaimers = list(report.disclaimers)
        disclaimers.append(
            "Generated training plan is a draft and creates no saved plans or training sessions until explicitly approved and confirmed."
        )

        return TrainingRecommendationDraft(
            player_id=report.player_id,
            team_id=report.team_id,
            full_name=report.full_name,
            playing_role=report.playing_role,
            player_status=report.status,
            title=title,
            plan_scope=str(scope),
            duration_days=resolved_days,
            match_format=report.evaluated_format,
            analysis_period_start=report.analysis.analysis_period.start_date,
            analysis_period_end=report.analysis.analysis_period.end_date,
            objectives=objectives,
            injury_caution=injury_restricted,
            clearance_required=injury_restricted,
            exploratory_only=report.insufficient_data,
            evidence_sufficiency=report.overall_sufficiency,
            existing_upcoming_sessions_count=len(upcoming_sessions),
            evidence_snapshot=evidence_snapshot,
            baseline_metrics=baseline_metrics,
            activities=activities,
            generation_source=gen_source,
            disclaimers=disclaimers,
            status="draft",
        )
