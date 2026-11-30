import { NavLink, Outlet } from "react-router-dom";
import HealthStatus from "./HealthStatus";
import { useConnectionStatus, type ConnectionStatus } from "../services/realtime";

// Phase 12: dashboard WebSocket status (WS /api/ws).
const LIVE_STYLES: Record<ConnectionStatus, string> = {
  connected: "bg-emerald-100 text-emerald-700 ring-emerald-300",
  connecting: "bg-amber-100 text-amber-700 ring-amber-300",
  down: "bg-red-100 text-red-700 ring-red-300",
};

function LiveStatus() {
  const status = useConnectionStatus();
  return (
    <span
      className={`px-3 py-1 rounded-full text-sm font-medium ring-1 ${LIVE_STYLES[status]}`}
      title="Live updates over WebSocket. When down, screens fall back to polling."
    >
      Live: {status}
    </span>
  );
}

export default function AppLayout() {
  return (
    <div className="min-h-screen bg-slate-50">
      <header className="bg-white border-b border-slate-200 px-6 py-4 flex items-center justify-between">
        <span className="text-lg font-semibold text-emerald-700">
          🌱 Smart Greenhouse
        </span>
        <nav className="flex items-center gap-6">
          <NavLink to="/" className={({ isActive }) => isActive ? "text-emerald-600 font-medium" : "text-slate-500 hover:text-slate-800"}>
            Home
          </NavLink>
          <NavLink to="/dashboard" className={({ isActive }) => isActive ? "text-emerald-600 font-medium" : "text-slate-500 hover:text-slate-800"}>
            Dashboard
          </NavLink>
          <HealthStatus />
          <LiveStatus />
        </nav>
      </header>
      <main className="p-6">
        <Outlet />
      </main>
    </div>
  );
}
