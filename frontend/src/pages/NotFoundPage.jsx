import { Link } from 'react-router-dom';
import EmptyState from '../components/ui/EmptyState.jsx';

export default function NotFoundPage() {
  return (
    <EmptyState
      title="Page Not Found"
      description="The route you requested does not exist in TeamPulse."
      action={
        <Link to="/dashboard" className="btn btn-primary">
          Return to Dashboard
        </Link>
      }
    />
  );
}
