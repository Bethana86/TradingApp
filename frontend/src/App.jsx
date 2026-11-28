import React from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import Layout from './components/Layout';
import Dashboard from './pages/Dashboard';
import StockList from './pages/StockList';
import StockDetail from './pages/StockDetail';
import ForecastView from './pages/ForecastView';
import Recommendations from './pages/Recommendations';
import AgentChat from './pages/AgentChat';

export default function App() {
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route path="/" element={<Dashboard />} />
        <Route path="/stocks" element={<StockList />} />
        <Route path="/stocks/:symbol" element={<StockDetail />} />
        <Route path="/forecast" element={<ForecastView />} />
        <Route path="/forecast/:symbol" element={<ForecastView />} />
        <Route path="/recommendations" element={<Recommendations />} />
        <Route path="/agent" element={<AgentChat />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}
