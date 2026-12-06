import React, { useState, useEffect, useCallback } from 'react';
import { api } from './services/api';
import Sidebar from './components/Sidebar';
import HomePage from './components/HomePage';
import DashboardOverview from './components/DashboardOverview';
import InventoryPanel from './components/InventoryPanel';
import SalesInsightsPanel from './components/SalesInsightsPanel';
import CustomerAnalyticsPanel from './components/CustomerAnalyticsPanel';
import DemandForecastPanel from './components/DemandForecastPanel';
import RecommendationsPanel from './components/RecommendationsPanel';
import AnomaliesPanel from './components/AnomaliesPanel';
import DynamicPricingPanel from './components/DynamicPricingPanel';
import SupplierPanel from './components/SupplierPanel';
import SalesHeatmapPanel from './components/SalesHeatmapPanel';
import DataSetupPanel from './components/DataSetupPanel';
import ChatBot from './components/ChatBot';
import ThemeDialog from './components/ThemeDialog';
import { ErrorBoundary } from './components/ErrorBoundary';
import { ColumnMappingProvider } from './context/ColumnMappingContext';
import { AuthProvider } from './context/AuthContext';

const PANELS = {
  home: HomePage,
  dashboard: DashboardOverview,
  inventory: InventoryPanel,
  sales: SalesInsightsPanel,
  customers: CustomerAnalyticsPanel,
  forecast: DemandForecastPanel,
  recommendations: RecommendationsPanel,
  anomalies: AnomaliesPanel,
  pricing: DynamicPricingPanel,
  suppliers: SupplierPanel,
  heatmap: SalesHeatmapPanel,
  datasetup: DataSetupPanel,
};

export default function App() {
  // Always default to 'home' whenever anyone opens the link
  const [active, setActive] = useState('home');
  const [flags, setFlags] = useState(null);

  const refreshFlags = useCallback(() => {
    api.getUploadStatus().then(s => {
      setFlags(s.feature_flags || {});
    }).catch(() => {
      setFlags({});
    });
  }, []);

  useEffect(() => {
    refreshFlags();
  }, [refreshFlags]);

  const handleFlagsUpdate = useCallback((newFlags) => {
    setFlags(newFlags);
  }, []);

  const handleNavigateAfterImport = useCallback(() => {
    setActive('dashboard');
    refreshFlags();
  }, [refreshFlags]);

  const handleAuthStateChange = useCallback((action) => {
    refreshFlags();
    if (action === 'logout') {
      setActive('home');
    }
  }, [refreshFlags]);

  const mainRef = React.useRef(null);

  useEffect(() => {
    if (mainRef.current) {
      mainRef.current.scrollTo({ top: 0, behavior: 'instant' });
    }
  }, [active]);

  const Panel = PANELS[active] || HomePage;

  let panelProps = {};
  if (active === 'home') {
    panelProps = { onNavigate: setActive, flags, onRefreshFlags: refreshFlags };
  } else if (active === 'datasetup') {
    panelProps = { onFlagsUpdate: handleFlagsUpdate, onNavigateToDashboard: handleNavigateAfterImport };
  }

  return (
    <AuthProvider onAuthStateChange={handleAuthStateChange}>
      <ColumnMappingProvider>
        <Sidebar active={active} onNavigate={setActive} flags={flags} />
        <main ref={mainRef} className="main-content">
          <ErrorBoundary key={active}>
            <Panel {...panelProps} />
          </ErrorBoundary>
        </main>
        <ChatBot />
        <ThemeDialog />
      </ColumnMappingProvider>
    </AuthProvider>
  );
}
