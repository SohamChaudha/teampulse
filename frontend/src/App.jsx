import { Navigate, Route, Routes } from 'react-router-dom';
import AppLayout from './components/layout/AppLayout.jsx';
import ProtectedRoute from './components/layout/ProtectedRoute.jsx';
import AiCoachPage from './pages/AiCoachPage.jsx';
import DashboardPage from './pages/DashboardPage.jsx';
import LoginPage from './pages/LoginPage.jsx';
import MatchDetailPage from './pages/MatchDetailPage.jsx';
import MatchesPage from './pages/MatchesPage.jsx';
import NotFoundPage from './pages/NotFoundPage.jsx';
import PlayerDetailPage from './pages/PlayerDetailPage.jsx';
import PlayersPage from './pages/PlayersPage.jsx';
import RegisterPage from './pages/RegisterPage.jsx';
import StatisticsPage from './pages/StatisticsPage.jsx';
import TeamSetupPage from './pages/TeamSetupPage.jsx';
import TrainingPage from './pages/TrainingPage.jsx';
import { ROLES } from './utils/permissions.js';

export default function App() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />

      <Route
        element={
          <ProtectedRoute>
            <AppLayout />
          </ProtectedRoute>
        }
      >
        <Route index element={<Navigate to="/dashboard" replace />} />
        <Route path="/dashboard" element={<DashboardPage />} />
        <Route
          path="/teams"
          element={
            <ProtectedRoute allowedRoles={[ROLES.ADMIN, ROLES.MANAGER]}>
              <TeamSetupPage />
            </ProtectedRoute>
          }
        />
        <Route path="/players" element={<PlayersPage />} />
        <Route path="/players/:playerId" element={<PlayerDetailPage />} />
        <Route path="/matches" element={<MatchesPage />} />
        <Route path="/matches/:matchId" element={<MatchDetailPage />} />
        <Route path="/training" element={<TrainingPage />} />
        <Route path="/statistics" element={<StatisticsPage />} />
        <Route path="/ai-coach" element={<AiCoachPage />} />
        <Route path="*" element={<NotFoundPage />} />
      </Route>
    </Routes>
  );
}
