import { NavLink } from 'react-router-dom';
import {
  Activity,
  BarChart3,
  Bot,
  Calendar,
  Dumbbell,
  LayoutDashboard,
  Shield,
  Users,
} from 'lucide-react';
import { useAuth } from '../../hooks/useAuth.js';
import { canManageTeams } from '../../utils/permissions.js';

export default function Sidebar({ isOpen, onClose }) {
  const { user } = useAuth();

  const navItems = [
    { to: '/dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { to: '/players', label: 'Players', icon: Users },
    { to: '/matches', label: 'Matches', icon: Calendar },
    { to: '/training', label: 'Training', icon: Dumbbell },
    { to: '/statistics', label: 'Statistics', icon: BarChart3 },
    { to: '/ai-coach', label: 'AI Coach', icon: Bot },
  ];

  if (canManageTeams(user)) {
    navItems.push({ to: '/teams', label: 'Team Setup', icon: Shield });
  }

  return (
    <>
      <div
        className={`sidebar-backdrop ${isOpen ? 'open' : ''}`}
        onClick={onClose}
        aria-hidden="true"
      />
      <aside className={`sidebar ${isOpen ? 'open' : ''}`} aria-label="Primary Navigation">
        <div className="sidebar-brand">
          <Activity size={22} />
          <span>TeamPulse</span>
        </div>
        <nav className="sidebar-nav">
          {navItems.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={onClose}
              className={({ isActive }) => `sidebar-link ${isActive ? 'active' : ''}`}
            >
              <Icon size={18} />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </aside>
    </>
  );
}
