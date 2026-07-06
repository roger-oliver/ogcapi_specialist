import { useMap } from './MapContainer';
import { useChat } from '../../contexts/ChatContext';
import { FiZoomIn, FiZoomOut, FiMaximize2 } from 'react-icons/fi';
import View from 'ol/View';

export function MapControls() {
  const { getMap } = useMap();
  const { features } = useChat();

  const zoomIn = () => {
    const map = getMap();
    if (map) {
      const view = map.getView();
      view.animate({ zoom: (view.getZoom() ?? 8) + 1, duration: 200 });
    }
  };

  const zoomOut = () => {
    const map = getMap();
    if (map) {
      const view = map.getView();
      view.animate({ zoom: (view.getZoom() ?? 8) - 1, duration: 200 });
    }
  };

  const resetView = () => {
    const map = getMap();
    if (map) {
      map.setView(
        new View({
          center: [5.3, 52.1],
          zoom: 8,
          projection: 'EPSG:4326',
        }),
      );
    }
  };

  return (
    <div className="absolute bottom-4 left-4 flex flex-col gap-1 z-10">
      <button
        onClick={zoomIn}
        className="w-9 h-9 bg-white rounded-lg shadow-md border border-gray-200 flex items-center justify-center hover:bg-gray-50 transition-colors"
        title="Zoom in"
      >
        <FiZoomIn size={16} className="text-gray-600" />
      </button>
      <button
        onClick={zoomOut}
        className="w-9 h-9 bg-white rounded-lg shadow-md border border-gray-200 flex items-center justify-center hover:bg-gray-50 transition-colors"
        title="Zoom out"
      >
        <FiZoomOut size={16} className="text-gray-600" />
      </button>
      <button
        onClick={resetView}
        className="w-9 h-9 bg-white rounded-lg shadow-md border border-gray-200 flex items-center justify-center hover:bg-gray-50 transition-colors"
        title="Reset view to Netherlands"
      >
        <FiMaximize2 size={16} className="text-gray-600" />
      </button>
      {features.length > 0 && (
        <div
          className="w-9 h-9 bg-blue-500 rounded-lg shadow-md border border-blue-600 flex items-center justify-center"
          title={`${features.length} features on map`}
        >
          <span className="text-white text-xs font-bold">{features.length}</span>
        </div>
      )}
    </div>
  );
}
