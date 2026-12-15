export const ROLES = {
  ADMIN: 'admin',
  MANAGER: 'manager',
  COACH: 'coach',
  PLAYER: 'player',
};

const ROLE_LABELS = {
  [ROLES.ADMIN]: 'Admin',
  [ROLES.MANAGER]: 'Team Manager',
  [ROLES.COACH]: 'Coach',
  [ROLES.PLAYER]: 'Player',
};

export function getRoleLabel(role) {
  return ROLE_LABELS[role] || 'User';
}

export function hasAnyRole(user, allowedRoles) {
  if (!user?.role) return false;
  return allowedRoles.includes(user.role);
}

export function canManageTeams(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER]);
}

export function canManagePlayers(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER]);
}

export function canUpdatePlayerStatus(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH]);
}

export function canManageMatches(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER]);
}

export function canRecordMatchStats(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH]);
}

export function canManageTraining(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH]);
}

export function canTriggerAiAnalysis(user) {
  return hasAnyRole(user, [ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH]);
}

export function canViewAiRecommendations(user, targetPlayerId) {
  if (!user?.role) return false;
  if ([ROLES.ADMIN, ROLES.MANAGER, ROLES.COACH].includes(user.role)) {
    return true;
  }
  return user.role === ROLES.PLAYER && Boolean(targetPlayerId) && user.player_id === targetPlayerId;
}
