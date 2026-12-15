import { useContext } from 'react';
import { TeamContext } from '../context/TeamContext.jsx';

export function useTeam() {
  const ctx = useContext(TeamContext);
  if (!ctx) {
    throw new Error('useTeam must be used inside a TeamProvider');
  }
  return ctx;
}
