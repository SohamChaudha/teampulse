"""Evidence-based cricket strength and weakness assessment with guarded Gemini explanations."""

import json
import re
from typing import Any

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from app.core.analysis_config import DEFAULT_ANALYSIS_THRESHOLDS, AnalysisThresholds
from app.core.config import Settings
from app.models.domain import EvidenceSufficiency, UserRecord
from app.repositories.base import PerformanceRepository
from app.schemas.analysis import (
    DeterministicPlayerAnalysis,
    PlayerAssessmentReport,
    StructuredFinding,
)
from app.services.analysis_engine import AnalysisEngineService

_FORBIDDEN_CLAIM_PATTERNS = (
    re.compile(r"\b(diagnosed|diagnosis|medical condition|torn ligament|fracture|concussion|chronic injury)\b", re.I),
    re.compile(r"\b(proven cause|caused by|proves weakness against spin|struggles against spin|weakness against pace)\b", re.I),
)


class _GeminiNarrativeSchema(BaseModel):
    coaching_narrative: str = Field(min_length=20, max_length=1500)


def _format_period_label(analysis: DeterministicPlayerAnalysis) -> str:
    p = analysis.analysis_period
    fmt = p.evaluated_format or "unscoped"
    if p.start_date and p.end_date:
        return f"{fmt} ({p.start_date[:10]} to {p.end_date[:10]})"
    return f"{fmt} (last {p.total_completed_matches} completed matches)"


def _consecutive_wicketless_tail(rows: list[dict[str, Any]]) -> tuple[int, int]:
    """Count consecutive recent bowling spells without a wicket and total deliveries in that streak."""
    bowled = [
        r
        for r in rows
        if r.get("bowling_status") == "bowled" and int(r.get("legal_deliveries", 0)) > 0
    ]
    streak_spells = 0
    streak_deliveries = 0
    for row in reversed(bowled):
        if int(row.get("wickets_taken", 0)) == 0:
            streak_spells += 1
            streak_deliveries += int(row.get("legal_deliveries", 0))
        else:
            break
    return streak_spells, streak_deliveries


class StrengthWeaknessService:
    """Derive factual strengths/weaknesses from deterministic cricket metrics and explain safely."""

    def __init__(
        self,
        *,
        analysis_engine: AnalysisEngineService,
        perf_repo: PerformanceRepository,
        settings: Settings | None = None,
        thresholds: AnalysisThresholds = DEFAULT_ANALYSIS_THRESHOLDS,
    ) -> None:
        self._engine = analysis_engine
        self._perf_repo = perf_repo
        self._settings = settings
        self._thresholds = thresholds

    @staticmethod
    def _contains_unsupported_claim(text: str) -> bool:
        return any(pat.search(text) for pat in _FORBIDDEN_CLAIM_PATTERNS)

    def _build_deterministic_narrative(
        self,
        analysis: DeterministicPlayerAnalysis,
        strengths: list[StructuredFinding],
        weaknesses: list[StructuredFinding],
    ) -> str:
        if analysis.insufficient_data:
            return (
                f"Insufficient completed match data is currently recorded for {analysis.full_name} "
                f"({analysis.playing_role}) to draw reliable performance conclusions. "
                "Record at least 3–5 completed matches in the target format before assessing trends."
            )

        parts: list[str] = [
            f"Assessment for {analysis.full_name} ({analysis.playing_role}, format: "
            f"{analysis.analysis_period.evaluated_format or 'N/A'}, confidence: {analysis.overall_sufficiency}):"
        ]
        if strengths:
            parts.append(
                "Observed strengths: "
                + "; ".join(f"{f.title} ({f.measured_facts})" for f in strengths)
                + "."
            )
        if weaknesses:
            parts.append(
                "Priority improvement areas: "
                + "; ".join(f"{f.title} ({f.measured_facts})" for f in weaknesses)
                + "."
            )
        if not strengths and not weaknesses:
            parts.append(
                "Metrics remain steady within normal thresholds with no sharp positive or negative swings observed."
            )
        return " ".join(parts)

    def _try_gemini_narrative(
        self,
        *,
        analysis: DeterministicPlayerAnalysis,
        strengths: list[StructuredFinding],
        weaknesses: list[StructuredFinding],
        observations: list[StructuredFinding],
        fallback_text: str,
    ) -> tuple[str, str]:
        if not self._settings or not self._settings.has_valid_gemini_credentials or analysis.insufficient_data:
            return fallback_text, "deterministic"

        payload = {
            "player_name": analysis.full_name,
            "playing_role": analysis.playing_role,
            "evaluated_format": analysis.analysis_period.evaluated_format,
            "overall_sufficiency": str(analysis.overall_sufficiency),
            "strengths": [f.model_dump() for f in strengths],
            "weaknesses": [f.model_dump() for f in weaknesses],
            "observations": [f.model_dump() for f in observations],
        }
        prompt = (
            "You are a cricket coaching assistant summarizing ALREADY CALCULATED statistics.\n"
            "Rules:\n"
            "1. Keep every numeric figure identical to the input JSON.\n"
            "2. Distinguish facts from possible coaching explanations; never claim unproven causes "
            "(such as weakness against spin/pace or dropped-catch percentages) and never infer medical conditions.\n"
            "3. Return concise JSON matching {\"coaching_narrative\": \"...\"}.\n\n"
            f"DATA:\n{json.dumps(payload)}"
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
                    max_output_tokens=512,
                    response_mime_type="application/json",
                ),
            )
            raw_json = (resp.text or "").strip()
            parsed = _GeminiNarrativeSchema.model_validate_json(raw_json)
            if self._contains_unsupported_claim(parsed.coaching_narrative):
                return fallback_text, "deterministic"
            return parsed.coaching_narrative.strip(), "gemini"
        except Exception:
            return fallback_text, "deterministic"

    def assess_player(
        self,
        player_id: str,
        *,
        current_user: UserRecord,
        match_format: str | None = None,
        start_date: str | None = None,
        end_date: str | None = None,
        recent_matches: int | None = None,
        use_llm_explanation: bool = False,
    ) -> PlayerAssessmentReport:
        """Identify role-aware, evidence-based strengths, weaknesses, and safe coaching focus."""
        analysis = self._engine.analyze_player(
            player_id,
            current_user=current_user,
            match_format=match_format,
            start_date=start_date,
            end_date=end_date,
            recent_matches=recent_matches,
        )

        period_label = _format_period_label(analysis)
        role = analysis.playing_role
        t = self._thresholds
        strengths: list[StructuredFinding] = []
        weaknesses: list[StructuredFinding] = []
        observations: list[StructuredFinding] = []

        bat = analysis.batting
        bowl = analysis.bowling
        fld = analysis.fielding
        trn = analysis.training

        eval_fmt = analysis.analysis_period.evaluated_format
        raw_rows = self._perf_repo.list_eligible_for_player(
            player_id,
            match_format=None if eval_fmt == "overall" else eval_fmt,
            start_date=start_date,
            end_date=end_date,
        )

        # Evaluate batting patterns when batting sample >= low_confidence (or relevant to role)
        if bat.evidence_sufficiency != EvidenceSufficiency.INSUFFICIENT:
            if bat.trends.get("available"):
                avg_pct = bat.trends.get("average_pct_change")
                avg_delta = bat.trends.get("average_delta")
                sr_delta = bat.trends.get("strike_rate_delta")
                sr_pct = bat.trends.get("strike_rate_pct_change")
                rec_bat = bat.recent_window
                base_bat = bat.baseline_window or {}

                if (
                    avg_pct is not None
                    and avg_delta is not None
                    and avg_pct <= -t.batting_avg_decline_pct
                    and abs(avg_delta) >= t.batting_avg_decline_min_runs
                ):
                    weaknesses.append(
                        StructuredFinding(
                            finding_id="bat_declining_average",
                            polarity="weakness",
                            category="batting_average_trend",
                            title="Declining recent batting average",
                            supporting_metrics={
                                "recent_average": rec_bat.get("batting_average"),
                                "baseline_average": base_bat.get("batting_average"),
                                "average_delta": avg_delta,
                                "average_pct_change": avg_pct,
                            },
                            analysis_period=period_label,
                            sample_size=bat.innings_played,
                            evidence_sufficiency=bat.evidence_sufficiency,
                            measured_facts=(
                                f"Recent batting average {rec_bat.get('batting_average')} over "
                                f"{bat.trends['recent_innings']} innings vs baseline "
                                f"{base_bat.get('batting_average')} ({avg_pct}%)."
                            ),
                            statistical_observation="Dismissals per run scored increased in the recent window.",
                            possible_explanation=(
                                "May reflect shorter stays at the crease, higher-risk shot selection, "
                                "or stronger recent bowling opposition (exact cause cannot be determined without ball-by-ball footage)."
                            ),
                            suggested_improvement_area="Innings-building and temperament simulation drills.",
                        )
                    )
                elif avg_pct is not None and avg_pct >= t.improving_form_gain_pct:
                    strengths.append(
                        StructuredFinding(
                            finding_id="bat_improving_average",
                            polarity="strength",
                            category="batting_average_trend",
                            title="Improving recent batting average",
                            supporting_metrics={
                                "recent_average": rec_bat.get("batting_average"),
                                "baseline_average": base_bat.get("batting_average"),
                                "average_pct_change": avg_pct,
                            },
                            analysis_period=period_label,
                            sample_size=bat.innings_played,
                            evidence_sufficiency=bat.evidence_sufficiency,
                            measured_facts=(
                                f"Recent batting average rose to {rec_bat.get('batting_average')} "
                                f"from {base_bat.get('batting_average')} (+{avg_pct}%)."
                            ),
                            statistical_observation="Runs per dismissal improved substantially in recent matches.",
                            possible_explanation="Indicates more consistent conversion of starts into substantial scores.",
                            suggested_improvement_area="Maintain current pre-match batting preparation routine.",
                        )
                    )

                sr_cutoff = (
                    t.t10_t20_strike_rate_decline
                    if eval_fmt in {"T10", "T20"}
                    else t.odi_custom_strike_rate_decline
                )
                if sr_delta is not None and sr_delta <= -sr_cutoff:
                    weaknesses.append(
                        StructuredFinding(
                            finding_id="bat_declining_strike_rate",
                            polarity="weakness",
                            category="batting_scoring_rate",
                            title="Declining recent batting strike rate",
                            supporting_metrics={
                                "recent_strike_rate": rec_bat.get("strike_rate"),
                                "baseline_strike_rate": base_bat.get("strike_rate"),
                                "strike_rate_delta": sr_delta,
                            },
                            analysis_period=period_label,
                            sample_size=bat.innings_played,
                            evidence_sufficiency=bat.evidence_sufficiency,
                            measured_facts=(
                                f"Recent strike rate {rec_bat.get('strike_rate')} vs baseline "
                                f"{base_bat.get('strike_rate')} ({sr_delta} points)."
                            ),
                            statistical_observation="Scoring tempo slowed relative to prior innings in the same format.",
                            possible_explanation=(
                                "May relate to dot-ball pressure, tactical anchoring, or fewer boundaries "
                                "(specific bowler-type matchup cannot be inferred from aggregate totals)."
                            ),
                            suggested_improvement_area="Strike rotation and boundary-option scoring-rate drills.",
                        )
                    )
                elif sr_pct is not None and sr_pct >= t.improving_form_gain_pct:
                    strengths.append(
                        StructuredFinding(
                            finding_id="bat_improving_strike_rate",
                            polarity="strength",
                            category="batting_scoring_rate",
                            title="Improving batting scoring rate",
                            supporting_metrics={
                                "recent_strike_rate": rec_bat.get("strike_rate"),
                                "baseline_strike_rate": base_bat.get("strike_rate"),
                                "strike_rate_pct_change": sr_pct,
                            },
                            analysis_period=period_label,
                            sample_size=bat.innings_played,
                            evidence_sufficiency=bat.evidence_sufficiency,
                            measured_facts=(
                                f"Strike rate increased from {base_bat.get('strike_rate')} to "
                                f"{rec_bat.get('strike_rate')} (+{sr_pct}%)."
                            ),
                            statistical_observation="Runs per 100 balls increased across recent innings.",
                            possible_explanation="Suggests improved scoring intent and boundary efficiency.",
                            suggested_improvement_area="Reinforce shot execution under match-pace target scenarios.",
                        )
                    )

            if bat.evidence_sufficiency == EvidenceSufficiency.SUFFICIENT:
                cv = bat.consistency.get("coefficient_of_variation")
                low_ratio = bat.consistency.get("single_digit_dismissal_ratio")
                if (cv is not None and cv >= t.batting_inconsistency_cv) or (
                    low_ratio is not None and low_ratio >= t.single_digit_dismissal_ratio
                ):
                    weaknesses.append(
                        StructuredFinding(
                            finding_id="bat_inconsistent_scoring",
                            polarity="weakness",
                            category="batting_consistency",
                            title="Inconsistent batting scores",
                            supporting_metrics={
                                "coefficient_of_variation": cv,
                                "runs_std_dev": bat.consistency.get("runs_std_dev"),
                                "single_digit_dismissal_ratio": low_ratio,
                            },
                            analysis_period=period_label,
                            sample_size=bat.innings_played,
                            evidence_sufficiency=bat.evidence_sufficiency,
                            measured_facts=(
                                f"Score spread CV={cv}, single-digit dismissal ratio={low_ratio} "
                                f"across {bat.innings_played} innings."
                            ),
                            statistical_observation="Wide score dispersion or frequent early dismissals.",
                            possible_explanation="High variance can indicate difficulty getting settled early in an innings.",
                            suggested_improvement_area="Early-innings defense, ball-leaving, and first-15-balls focus drills.",
                        )
                    )
                elif bat.batting_average is not None and role in {"batsman", "all_rounder", "wicket_keeper"}:
                    if len([f for f in weaknesses if "bat_" in f.finding_id]) == 0 and (
                        bat.consistency.get("pct_scores_25_plus") or 0
                    ) >= 50.0:
                        strengths.append(
                            StructuredFinding(
                                finding_id="bat_consistent_contributor",
                                polarity="strength",
                                category="batting_consistency",
                                title="Consistent batting contributions",
                                supporting_metrics={
                                    "batting_average": bat.batting_average,
                                    "pct_scores_25_plus": bat.consistency.get("pct_scores_25_plus"),
                                    "total_runs": bat.total_runs,
                                },
                                analysis_period=period_label,
                                sample_size=bat.innings_played,
                                evidence_sufficiency=bat.evidence_sufficiency,
                                measured_facts=(
                                    f"{bat.total_runs} runs at average {bat.batting_average}, with "
                                    f"{bat.consistency.get('pct_scores_25_plus')}% of innings reaching 25+."
                                ),
                                statistical_observation="High proportion of meaningful batting starts across completed matches.",
                                possible_explanation="Indicates dependable early-innings judgement and repeatable scoring method.",
                                suggested_improvement_area="Target converting 25+ starts into match-winning 50+ scores.",
                            )
                        )

        # Evaluate bowling patterns
        if bowl.evidence_sufficiency != EvidenceSufficiency.INSUFFICIENT:
            if bowl.trends.get("available"):
                econ_delta = bowl.trends.get("economy_delta")
                bsr_pct = bowl.trends.get("bowling_strike_rate_pct_change")
                rec_b = bowl.recent_window
                base_b = bowl.baseline_window or {}

                if econ_delta is not None and econ_delta >= t.bowling_economy_increase_rpo:
                    weaknesses.append(
                        StructuredFinding(
                            finding_id="bowl_increasing_economy",
                            polarity="weakness",
                            category="bowling_economy",
                            title="Increasing recent bowling economy rate",
                            supporting_metrics={
                                "recent_economy": rec_b.get("economy_rate"),
                                "baseline_economy": base_b.get("economy_rate"),
                                "economy_delta": econ_delta,
                            },
                            analysis_period=period_label,
                            sample_size=bowl.innings_bowled,
                            evidence_sufficiency=bowl.evidence_sufficiency,
                            measured_facts=(
                                f"Recent economy {rec_b.get('economy_rate')} RPO vs baseline "
                                f"{base_b.get('economy_rate')} RPO (+{econ_delta})."
                            ),
                            statistical_observation="Runs conceded per over rose noticeably in recent spells.",
                            possible_explanation=(
                                "May indicate reduced line-and-length consistency or tougher phase workloads "
                                "(death overs vs powerplay split is not recorded)."
                            ),
                            suggested_improvement_area="Target-channel accuracy and containment plan drills.",
                        )
                    )
                elif econ_delta is not None and econ_delta <= -t.bowling_economy_increase_rpo:
                    strengths.append(
                        StructuredFinding(
                            finding_id="bowl_improving_economy",
                            polarity="strength",
                            category="bowling_economy",
                            title="Improving bowling economy rate",
                            supporting_metrics={
                                "recent_economy": rec_b.get("economy_rate"),
                                "baseline_economy": base_b.get("economy_rate"),
                                "economy_delta": econ_delta,
                            },
                            analysis_period=period_label,
                            sample_size=bowl.innings_bowled,
                            evidence_sufficiency=bowl.evidence_sufficiency,
                            measured_facts=(
                                f"Economy improved from {base_b.get('economy_rate')} to "
                                f"{rec_b.get('economy_rate')} RPO ({econ_delta})."
                            ),
                            statistical_observation="Fewer runs conceded per over in recent completed matches.",
                            possible_explanation="Consistent execution of defensive bowling channels.",
                            suggested_improvement_area="Combine tight lines with subtle pace/length variations to add wickets.",
                        )
                    )

                if bsr_pct is not None and bsr_pct >= t.bowling_sr_worsening_pct:
                    weaknesses.append(
                        StructuredFinding(
                            finding_id="bowl_reduced_wicket_taking",
                            polarity="weakness",
                            category="bowling_strike_rate",
                            title="Reduced recent wicket-taking frequency",
                            supporting_metrics={
                                "recent_bowling_sr": rec_b.get("bowling_strike_rate"),
                                "baseline_bowling_sr": base_b.get("bowling_strike_rate"),
                                "bowling_sr_pct_change": bsr_pct,
                            },
                            analysis_period=period_label,
                            sample_size=bowl.innings_bowled,
                            evidence_sufficiency=bowl.evidence_sufficiency,
                            measured_facts=(
                                f"Balls per wicket rose from {base_b.get('bowling_strike_rate')} to "
                                f"{rec_b.get('bowling_strike_rate')} (+{bsr_pct}%)."
                            ),
                            statistical_observation="Longer intervals between wickets in recent bowling appearances.",
                            possible_explanation="Could reflect fewer attacking deliveries or batters taking lower risk against the bowler.",
                            suggested_improvement_area="Wicket-taking delivery variations and setting attacking field scenarios.",
                        )
                    )

            streak_spells, streak_balls = _consecutive_wicketless_tail(raw_rows)
            if (
                streak_spells >= t.wicketless_min_spells
                and streak_balls >= t.wicketless_min_deliveries
                and not any(f.finding_id == "bowl_reduced_wicket_taking" for f in weaknesses)
            ):
                weaknesses.append(
                    StructuredFinding(
                        finding_id="bowl_wicketless_run",
                        polarity="weakness",
                        category="bowling_wicket_consistency",
                        title="Consecutive wicketless bowling spells",
                        supporting_metrics={
                            "consecutive_wicketless_spells": streak_spells,
                            "deliveries_without_wicket": streak_balls,
                        },
                        analysis_period=period_label,
                        sample_size=bowl.innings_bowled,
                        evidence_sufficiency=bowl.evidence_sufficiency,
                        measured_facts=(
                            f"{streak_spells} consecutive completed spells ({streak_balls} legal deliveries) without a wicket."
                        ),
                        statistical_observation="Recent spells yielded zero dismissals despite sustained workload.",
                        possible_explanation="Bowler may benefit from working on strike-ball patterns and crease angles.",
                        suggested_improvement_area="Targeted wicket-taking stock-ball + variation execution drills.",
                    )
                )

            if (
                bowl.evidence_sufficiency == EvidenceSufficiency.SUFFICIENT
                and role in {"bowler", "all_rounder"}
                and (bowl.consistency.get("wicket_taking_spell_pct") or 0) >= 75.0
            ):
                strengths.append(
                    StructuredFinding(
                        finding_id="bowl_consistent_wicket_taker",
                        polarity="strength",
                        category="bowling_wicket_consistency",
                        title="Consistent wicket-taking spells",
                        supporting_metrics={
                            "total_wickets": bowl.total_wickets,
                            "wicket_taking_spell_pct": bowl.consistency.get("wicket_taking_spell_pct"),
                            "economy_rate": bowl.economy_rate,
                        },
                        analysis_period=period_label,
                        sample_size=bowl.innings_bowled,
                        evidence_sufficiency=bowl.evidence_sufficiency,
                        measured_facts=(
                            f"{bowl.total_wickets} wickets across {bowl.innings_bowled} spells; "
                            f"took >=1 wicket in {bowl.consistency.get('wicket_taking_spell_pct')}% of spells."
                        ),
                        statistical_observation="Reliable breakthrough contributor across completed matches.",
                        possible_explanation="Demonstrates repeatable threatening lines and effective match plans.",
                        suggested_improvement_area="Continue workload pacing and phase-specific tactical drills.",
                    )
                )

        # Wicketkeeping & fielding observations
        if fld.matches_played >= t.min_innings_sufficient and role == "wicket_keeper" and fld.total_dismissals > 0:
            strengths.append(
                StructuredFinding(
                    finding_id="wk_recorded_dismissals",
                    polarity="strength",
                    category="wicketkeeping",
                    title="Active wicketkeeping dismissal involvement",
                    supporting_metrics={
                        "catches": fld.catches,
                        "stumpings": fld.stumpings,
                        "dismissals_per_match": fld.dismissals_per_match,
                    },
                    analysis_period=period_label,
                    sample_size=fld.matches_played,
                    evidence_sufficiency=EvidenceSufficiency.SUFFICIENT,
                    measured_facts=(
                        f"Recorded {fld.catches} catches and {fld.stumpings} stumpings in "
                        f"{fld.matches_played} matches ({fld.dismissals_per_match}/match)."
                    ),
                    statistical_observation="Consistent involvement in recorded dismissals behind the stumps.",
                    possible_explanation="Active glovework positioning; note drop rates are not tracked.",
                    suggested_improvement_area="Stump-line footwork and standing-up reaction drills.",
                )
            )

        # Training attendance pattern (kept separate from performance causality)
        eligible_att = trn.overall_summary.get("eligible_sessions", 0)
        att_pct = trn.overall_summary.get("attendance_percentage")
        if eligible_att >= t.min_attendance_sessions_pattern and att_pct is not None:
            if att_pct < t.low_attendance_threshold_pct:
                observations.append(
                    StructuredFinding(
                        finding_id="train_low_attendance",
                        polarity="observation",
                        category="training_attendance",
                        title="Low recorded training attendance",
                        supporting_metrics={
                            "attendance_percentage": att_pct,
                            "present": trn.overall_summary.get("present"),
                            "eligible_sessions": eligible_att,
                        },
                        analysis_period=f"Training ({eligible_att} eligible sessions)",
                        sample_size=eligible_att,
                        evidence_sufficiency=trn.evidence_sufficiency,
                        measured_facts=(
                            f"Attended {trn.overall_summary.get('present')} of {eligible_att} "
                            f"eligible sessions ({att_pct}%)."
                        ),
                        statistical_observation="Participation rate is below the team's 70% threshold.",
                        possible_explanation="Could reflect scheduling conflicts or availability constraints; attendance alone does not measure training effectiveness.",
                        suggested_improvement_area="Review training schedule compatibility with coach and player.",
                    )
                )
            elif att_pct >= 85.0:
                observations.append(
                    StructuredFinding(
                        finding_id="train_high_attendance",
                        polarity="observation",
                        category="training_attendance",
                        title="Consistent training attendance",
                        supporting_metrics={
                            "attendance_percentage": att_pct,
                            "eligible_sessions": eligible_att,
                        },
                        analysis_period=f"Training ({eligible_att} eligible sessions)",
                        sample_size=eligible_att,
                        evidence_sufficiency=trn.evidence_sufficiency,
                        measured_facts=f"Attended {att_pct}% of {eligible_att} eligible sessions.",
                        statistical_observation="Regular training participation recorded.",
                        possible_explanation="High participation supports structured drill repetition without guaranteeing match outcomes.",
                        suggested_improvement_area="Align high-attendance sessions with targeted skill priorities.",
                    )
                )

        insufficient_reason = (
            f"Fewer than {t.min_innings_low_confidence} completed innings recorded in the evaluated format "
            f"({eval_fmt or 'none'}); reliable strengths and weaknesses cannot be established yet."
            if analysis.insufficient_data
            else None
        )

        fallback_narrative = self._build_deterministic_narrative(analysis, strengths, weaknesses)
        if use_llm_explanation:
            narrative, source = self._try_gemini_narrative(
                analysis=analysis,
                strengths=strengths,
                weaknesses=weaknesses,
                observations=observations,
                fallback_text=fallback_narrative,
            )
        else:
            narrative, source = fallback_narrative, "deterministic"

        disclaimers = [
            "Measured statistics reflect completed TeamPulse match totals only; ball-by-ball matchup weaknesses are not inferred.",
            "Observed correlations and attendance rates do not establish medical conditions or single-factor causation.",
        ]
        if analysis.status == "injured":
            disclaimers.append(
                "Player status is recorded as 'injured': any training workload requires explicit coach/medical clearance."
            )

        return PlayerAssessmentReport(
            player_id=analysis.player_id,
            team_id=analysis.team_id,
            full_name=analysis.full_name,
            playing_role=role,
            status=analysis.status,
            evaluated_format=eval_fmt,
            overall_sufficiency=analysis.overall_sufficiency,
            insufficient_data=analysis.insufficient_data,
            insufficient_data_reason=insufficient_reason,
            strengths=strengths,
            weaknesses=weaknesses,
            observations=observations,
            coaching_narrative=narrative,
            narrative_source=source,
            disclaimers=disclaimers,
            analysis=analysis,
        )
