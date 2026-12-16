import { useCallback, useEffect, useState } from 'react';
import {
  analyzePlayerPerformance,
  getPlayerRecommendations,
  queryTeamInsights,
} from '../api/aiApi.js';
import { listTeamPlayers } from '../api/playersApi.js';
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
  const [loadingRecs, setLoadingRecs] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [playersError, setPlayersError] = useState(null);
  const [recsError, setRecsError] = useState(null);

  const isPlayerRole = user?.role === ROLES.PLAYER;
  const allowTrigger = canTriggerAiAnalysis(user);

  useEffect(() => {
    if (!activeTeamId) return;
    setPlayersError(null);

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
      loadRecommendations(selectedPlayerId);
    }
  }, [selectedPlayerId, loadRecommendations]);

  const handleAnalyzePlayer = async (playerId) => {
    setAnalyzing(true);
    setRecsError(null);
    try {
      await analyzePlayerPerformance(playerId);
      await loadRecommendations(playerId);
    } catch (err) {
      setRecsError(err);
    } finally {
      setAnalyzing(false);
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
          loading={loadingRecs}
          analyzing={analyzing}
          error={recsError}
          canTrigger={allowTrigger}
          canSelectOtherPlayers={!isPlayerRole}
          onAnalyze={handleAnalyzePlayer}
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
