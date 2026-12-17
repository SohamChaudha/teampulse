import { useCallback, useEffect, useState } from 'react';
import {
  analyzePlayerPerformance,
  getPlayerRecommendations,
  queryTeamInsights,
} from '../api/aiApi.js';
import { listTeamPlayers } from '../api/playersApi.js';
import { approveTrainingPlan, createTrainingPlan } from '../api/trainingApi.js';
import AiAssistantPanel from '../components/ai/AiAssistantPanel.jsx';
import PlayerAnalysisPanel from '../components/ai/PlayerAnalysisPanel.jsx';
import TeamInsightsPanel from '../components/ai/TeamInsightsPanel.jsx';
import EmptyState from '../components/ui/EmptyState.jsx';
import ErrorBanner from '../components/ui/ErrorBanner.jsx';
import { useAuth } from '../hooks/useAuth.js';
import { useTeam } from '../hooks/useTeam.js';
import {
  canTriggerAiAnalysis,
  canViewAiRecommendations,
  ROLES,
} from '../utils/permissions.js';

export default function AiCoachPage() {
  const { user } = useAuth();
  const { activeTeamId, activeTeam } = useTeam();
  const [players, setPlayers] = useState([]);
  const [selectedPlayerId, setSelectedPlayerId] = useState('');
  const [recommendations, setRecommendations] = useState([]);
  const [latestAnalysis, setLatestAnalysis] = useState(null);
  const [planScope, setPlanScope] = useState('weekly');
  const [matchFormat, setMatchFormat] = useState('');
  const [coachObjectives, setCoachObjectives] = useState('');
  const [loadingRecs, setLoadingRecs] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [savingDraft, setSavingDraft] = useState(false);
  const [playersError, setPlayersError] = useState(null);
  const [recsError, setRecsError] = useState(null);

  const isPlayerRole = user?.role === ROLES.PLAYER;
  const allowTrigger = canTriggerAiAnalysis(user);

  useEffect(() => {
    if (!activeTeamId) return;
    setPlayersError(null);
    setLatestAnalysis(null);

    if (isPlayerRole && user?.player_id) {
      setSelectedPlayerId(user.player_id);
      setPlayers([{ player_id: user.player_id, full_name: user.full_name, playing_role: 'player' }]);
      return;
    }

    listTeamPlayers(activeTeamId)
      .then((list) => {
        setPlayers(list);
        setSelectedPlayerId((prev) => {
          if (prev && list.some((p) => p.player_id === prev)) return prev;
          return list[0]?.player_id || '';
        });
      })
      .catch((err) => setPlayersError(err));
  }, [activeTeamId, isPlayerRole, user?.player_id, user?.full_name]);

  const loadRecommendations = useCallback(async (playerId) => {
    if (!playerId || !canViewAiRecommendations(user, playerId)) {
      setRecommendations([]);
      return;
    }
    setLoadingRecs(true);
    setRecsError(null);
    try {
      const recs = await getPlayerRecommendations(playerId);
      setRecommendations(recs);
    } catch (err) {
      setRecsError(err);
      setRecommendations([]);
    } finally {
      setLoadingRecs(false);
    }
  }, [user]);

  useEffect(() => {
    if (selectedPlayerId) {
      setLatestAnalysis(null);
      loadRecommendations(selectedPlayerId);
    }
  }, [selectedPlayerId, loadRecommendations]);

  const handleAnalyzePlayer = async (playerId) => {
    setAnalyzing(true);
    setRecsError(null);
    try {
      const payload = { plan_scope: planScope };
      if (planScope === 'custom') payload.duration_days = 14;
      if (matchFormat) payload.match_format = matchFormat;
      if (coachObjectives.trim()) payload.coach_objectives = coachObjectives.trim();
      const result = await analyzePlayerPerformance(playerId, payload);
      if (result?.assessment || result?.draft_recommendation) {
        setLatestAnalysis(result);
      }
      await loadRecommendations(playerId);
    } catch (err) {
      setRecsError(err);
    } finally {
      setAnalyzing(false);
    }
  };

  const handleSaveDraft = async (draft) => {
    if (!activeTeamId || !draft) return;
    setSavingDraft(true);
    setRecsError(null);
    try {
      await createTrainingPlan(activeTeamId, {
        target_type: 'player',
        player_id: draft.player_id,
        target_player_ids: [draft.player_id],
        title: draft.title,
        plan_scope: draft.plan_scope,
        duration_days: draft.duration_days,
        match_format: draft.match_format,
        analysis_period_start: draft.analysis_period_start,
        analysis_period_end: draft.analysis_period_end,
        objectives: draft.objectives,
        evidence_snapshot: draft.evidence_snapshot || {},
        activities: draft.activities || [],
        baseline_metrics: draft.baseline_metrics || {},
        source: 'ai_generated',
      });
      setLatestAnalysis(null);
      await loadRecommendations(draft.player_id);
    } catch (err) {
      setRecsError(err);
    } finally {
      setSavingDraft(false);
    }
  };

  const handleApprovePlan = async (planId) => {
    setRecsError(null);
    try {
      await approveTrainingPlan(planId);
      if (selectedPlayerId) await loadRecommendations(selectedPlayerId);
    } catch (err) {
      setRecsError(err);
    }
  };

  if (!activeTeamId) {
    return <EmptyState title="Select a Team" description="Choose or create a cricket team to open AI Coach." />;
  }

  return (
    <div className="stack">
      <div className="page-header">
        <div>
          <h1 className="page-title">AI Cricket Coach</h1>
          <p className="page-subtitle">
            {activeTeam?.name} performance insights and training recommendations (powered by Google ADK + Gemini in Phases 5–6)
          </p>
        </div>
      </div>

      <AiAssistantPanel teamId={activeTeamId} teamName={activeTeam?.name} user={user} />

      {playersError && (
        <ErrorBanner error={playersError} pendingPhase="Phase 3" pendingFeature="Squad player lookup" />
      )}

      {isPlayerRole && !user?.player_id ? (
        <EmptyState
          title="Player Profile Not Linked"
          description="Your user account is not linked to a squad player profile yet."
        />
      ) : (
        <PlayerAnalysisPanel
          players={players}
          selectedPlayerId={selectedPlayerId}
          onSelectPlayer={setSelectedPlayerId}
          recommendations={recommendations}
          latestAnalysis={latestAnalysis}
          planScope={planScope}
          onChangePlanScope={setPlanScope}
          matchFormat={matchFormat}
          onChangeMatchFormat={setMatchFormat}
          coachObjectives={coachObjectives}
          onChangeCoachObjectives={setCoachObjectives}
          loading={loadingRecs}
          analyzing={analyzing}
          savingDraft={savingDraft}
          error={recsError}
          canTrigger={allowTrigger}
          canSelectOtherPlayers={!isPlayerRole}
          onAnalyze={handleAnalyzePlayer}
          onSaveDraft={handleSaveDraft}
          onApprovePlan={handleApprovePlan}
        />
      )}

      <TeamInsightsPanel
        teamId={activeTeamId}
        canTrigger={allowTrigger}
        onQueryInsights={queryTeamInsights}
      />
    </div>
  );
}
