"""Maintainable cricket drill reference catalog aligned with TeamPulse TrainingTypes."""

from dataclasses import dataclass


@dataclass(frozen=True)
class CricketDrillTemplate:
    """Reference training drill mapped to measurable cricket objectives and injury safety."""

    drill_id: str
    training_type: str
    drill_name: str
    drill_description: str
    training_objective: str
    roles: tuple[str, ...]
    finding_tags: tuple[str, ...]
    default_duration_minutes: int
    intensity: str  # "low" | "moderate" | "high"
    injury_safe: bool
    measurable_improvement_target: str
    recovery_notes: str


CRICKET_DRILL_CATALOG: tuple[CricketDrillTemplate, ...] = (
    CricketDrillTemplate(
        drill_id="bat_temperament_anchor",
        training_type="batting",
        drill_name="First-15-Balls Channel & Leave Simulation",
        drill_description="Structured net blocks focusing on leaving/defending top-of-off deliveries before expanding shot selection.",
        training_objective="Reduce early dismissals and improve innings stability",
        roles=("batsman", "all_rounder", "wicket_keeper"),
        finding_tags=("bat_declining_average", "bat_inconsistent_scoring"),
        default_duration_minutes=60,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Target reaching 15+ balls faced consistently in upcoming practice/match innings.",
        recovery_notes="Hydrate between 20-ball sets; light shoulder/forearm mobility cooldown.",
    ),
    CricketDrillTemplate(
        drill_id="bat_strike_rotation",
        training_type="batting",
        drill_name="Target-Pace Strike Rotation & Gap Placement",
        drill_description="Scenario nets awarding bonus points for rotating strike with soft-hands singles alongside boundary options.",
        training_objective="Increase scoring tempo without sacrificing wicket preservation",
        roles=("batsman", "all_rounder", "wicket_keeper"),
        finding_tags=("bat_declining_strike_rate", "bat_consistent_contributor"),
        default_duration_minutes=60,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Track boundary + single-rotation scoring cadence across 30-ball scenario blocks.",
        recovery_notes="Include hip and hamstring stretch post-session due to quick running between wickets.",
    ),
    CricketDrillTemplate(
        drill_id="bowl_channel_containment",
        training_type="bowling",
        drill_name="Target-Cone Channel Containment Drill",
        drill_description="Spot bowling with corridor markers emphasizing repeatable top-of-off and wide-yorker lines under scoring pressure.",
        training_objective="Tighten line-and-length consistency to lower runs conceded per over",
        roles=("bowler", "all_rounder"),
        finding_tags=("bowl_increasing_economy",),
        default_duration_minutes=60,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Track target-zone landing accuracy over 36-delivery spells.",
        recovery_notes="Monitor bowling workload; 48h lower-back recovery after high-volume spells.",
    ),
    CricketDrillTemplate(
        drill_id="bowl_strike_variations",
        training_type="bowling",
        drill_name="Stock-Ball + Wicket-Taking Variation Pairing",
        drill_description="Practice sequencing 4 stock balls with 2 planned wicket-taking variations (seam-up, slower ball, or flight dip).",
        training_objective="Improve breakthrough frequency during sustained spells",
        roles=("bowler", "all_rounder"),
        finding_tags=("bowl_reduced_wicket_taking", "bowl_wicketless_run", "bowl_consistent_wicket_taker"),
        default_duration_minutes=60,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Measure delivery execution consistency and variation disguise in net scenarios.",
        recovery_notes="Cap maximal-effort deliveries; follow with scapular and lower-limb recovery.",
    ),
    CricketDrillTemplate(
        drill_id="wk_reaction_footwork",
        training_type="wicketkeeping",
        drill_name="Glovework Alignment & Stump-Line Footwork",
        drill_description="Close-in and standing-back lateral footwork repetitions focusing on clean balance through the ball.",
        training_objective="Maintain sharp wicketkeeping balance and clean gathering",
        roles=("wicket_keeper",),
        finding_tags=("wk_recorded_dismissals",),
        default_duration_minutes=45,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Track clean-take repetitions across 50-delivery sets.",
        recovery_notes="Focus on hip flexor and knee recovery after sustained squatting posture.",
    ),
    CricketDrillTemplate(
        drill_id="field_fundamentals",
        training_type="fielding",
        drill_name="Low-Impact Ground Pickups & Throwing Alignment",
        drill_description="Controlled technical fielding footwork focusing on head stillness and accurate relay throws.",
        training_objective="Reinforce fielding fundamentals and throwing efficiency",
        roles=("batsman", "bowler", "all_rounder", "wicket_keeper"),
        finding_tags=(),
        default_duration_minutes=45,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Measure clean pickup and target-hit accuracy across controlled sets.",
        recovery_notes="Warm up rotator cuff progressively before full-strength throws.",
    ),
    CricketDrillTemplate(
        drill_id="general_foundational_review",
        training_type="general_practice",
        drill_name="Balanced Multi-Skill Foundational Practice",
        drill_description="Exploratory all-round technical skills session paired with match awareness review while match sample accumulates.",
        training_objective="Build a structured technical baseline and gather match data",
        roles=("batsman", "bowler", "all_rounder", "wicket_keeper"),
        finding_tags=(),
        default_duration_minutes=60,
        intensity="moderate",
        injury_safe=False,
        measurable_improvement_target="Complete structured drills and review subsequent completed match metrics.",
        recovery_notes="Standard post-practice cooldown and hydration.",
    ),
    CricketDrillTemplate(
        drill_id="injury_safe_tactical_review",
        training_type="general_practice",
        drill_name="Non-Physical Tactical Match Review & Coach Clearance Check-In",
        drill_description="Seated video/scorecard tactical planning, shot/field placement mapping, and coach clearance check with zero physical strain.",
        training_objective="Support tactical readiness safely while respecting active injury restrictions",
        roles=("batsman", "bowler", "all_rounder", "wicket_keeper"),
        finding_tags=("injured",),
        default_duration_minutes=30,
        intensity="low",
        injury_safe=True,
        measurable_improvement_target="Complete coach/medical clearance checklist prior to resuming physical net workloads.",
        recovery_notes="No physical exertion permitted until coach/medical clearance updates status to 'active'.",
    ),
    CricketDrillTemplate(
        drill_id="injury_safe_mental_visualization",
        training_type="general_practice",
        drill_name="Low-Intensity Match Awareness & Routine Planning",
        drill_description="Mental rehearsal of match-phase routines, batting/bowling plans, and attendance scheduling coordination.",
        training_objective="Maintain tactical engagement without aggravating recorded injury status",
        roles=("batsman", "bowler", "all_rounder", "wicket_keeper"),
        finding_tags=("injured",),
        default_duration_minutes=30,
        intensity="low",
        injury_safe=True,
        measurable_improvement_target="Document phase-specific game plans for return-to-play review.",
        recovery_notes="Prioritize medical rest guidance and avoid unapproved net or fitness drills.",
    ),
)
