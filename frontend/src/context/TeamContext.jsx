import { createContext, useCallback, useEffect, useState } from 'react';
import { listTeams } from '../api/teamsApi.js';
import { useAuth } from '../hooks/useAuth.js';

export const TeamContext = createContext(null);

export function TeamProvider({ children }) {
  const { isAuthenticated } = useAuth();
  const [teams, setTeams] = useState([]);
  const [activeTeamId, setActiveTeamId] = useState('');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const fetchTeams = useCallback(async () => {
    if (!isAuthenticated) {
      setTeams([]);
      setActiveTeamId('');
      setError(null);
      return;
    }

    setLoading(true);
    setError(null);
    try {
      const items = await listTeams();
      setTeams(items);
      setActiveTeamId((prev) => {
        if (prev && items.some((t) => t.team_id === prev)) {
          return prev;
        }
        return items[0]?.team_id || '';
      });
    } catch (err) {
      setTeams([]);
      setError(err);
    } finally {
      setLoading(false);
    }
  }, [isAuthenticated]);

  useEffect(() => {
    fetchTeams();
  }, [fetchTeams]);

  const activeTeam = teams.find((t) => t.team_id === activeTeamId) || null;

  return (
    <TeamContext.Provider
      value={{
        teams,
        activeTeam,
        activeTeamId,
        setActiveTeamId,
        loading,
        error,
        reloadTeams: fetchTeams,
      }}
    >
      {children}
    </TeamContext.Provider>
  );
}
