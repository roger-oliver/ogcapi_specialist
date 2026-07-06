import { useState, useEffect, useCallback } from 'react';
import { FiSettings } from 'react-icons/fi';
import Feature from 'ol/Feature';
import OlMap from 'ol/Map';
import { MapContainer } from './components/Map/MapContainer';
import { FeatureLayer } from './components/Map/FeatureLayer';
import { FeaturePopup } from './components/Map/FeaturePopup';
import { MapControls } from './components/Map/MapControls';
import { MapLegend } from './components/Map/MapLegend';
import { ChatPanel } from './components/Chat/ChatPanel';
import { SettingsModal } from './components/UI/SettingsModal';
import { useChat } from './contexts/ChatContext';

function AppContent() {
  const { features, checkHealth, isConnected } = useChat();
  const [chatOpen, setChatOpen] = useState(true);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [popupFeature, setPopupFeature] = useState<Feature | null>(null);
  const [popupCoordinate, setPopupCoordinate] = useState<number[] | null>(null);
  const [map, setMap] = useState<OlMap | null>(null);

  // Check health on mount
  useEffect(() => {
    checkHealth();
  }, [checkHealth]);

  const handleMapReady = useCallback((m: OlMap) => {
    setMap(m);
  }, []);

  const handleFeatureClick = useCallback((feature: Feature, coordinate: number[]) => {
    setPopupFeature(feature);
    setPopupCoordinate(coordinate);
  }, []);

  const closePopup = useCallback(() => {
    setPopupFeature(null);
    setPopupCoordinate(null);
  }, []);

  return (
    <div className="w-screen h-screen overflow-hidden relative">
      {/* Map */}
      <MapContainer onMapReady={handleMapReady}>
        {map && (
          <FeatureLayer
            features={features}
            onFeatureClick={handleFeatureClick}
          />
        )}
        {map && <FeaturePopup feature={popupFeature} coordinate={popupCoordinate} onClose={closePopup} />}
        <MapControls />
        <MapLegend />
      </MapContainer>

      {/* Header overlay */}
      <div className="absolute top-0 left-0 right-12 z-30 pointer-events-none">
        <div className="flex items-center gap-3 px-4 py-3">
          <div className="bg-white/90 backdrop-blur-sm rounded-xl shadow-md px-4 py-2 flex items-center gap-3 pointer-events-auto">
            <div className="w-8 h-8 rounded-lg bg-blue-600 flex items-center justify-center flex-shrink-0">
              <span className="text-white text-xs font-bold">OGC</span>
            </div>
            <div>
              <h1 className="text-sm font-semibold text-gray-800 leading-tight">
                OGC Features Specialist
              </h1>
              <p className="text-[10px] text-gray-500 leading-tight">
                NL-to-GeoJSON geospatial agent
              </p>
            </div>
            <div className="flex items-center gap-2 ml-2">
              <div
                className={`w-2 h-2 rounded-full ${
                  isConnected ? 'bg-green-500' : 'bg-red-500'
                }`}
                title={isConnected ? 'Connected to API' : 'API not reachable'}
              />
              <button
                onClick={() => setSettingsOpen(true)}
                className="p-1.5 rounded-lg hover:bg-gray-100 text-gray-500 transition-colors"
                title="Settings"
              >
                <FiSettings size={16} />
              </button>
            </div>
          </div>
        </div>
      </div>

      {/* Chat panel */}
      <ChatPanel isOpen={chatOpen} onToggle={() => setChatOpen(!chatOpen)} />

      {/* Settings modal */}
      <SettingsModal isOpen={settingsOpen} onClose={() => setSettingsOpen(false)} />
    </div>
  );
}

export default function App() {
  return (
    <AppContent />
  );
}
