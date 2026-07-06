import { useChat } from '../../contexts/ChatContext';
import { FiMapPin, FiMinus, FiSquare } from 'react-icons/fi';

export function MapLegend() {
  const { features } = useChat();

  if (features.length === 0) return null;

  const geometryTypes = new Set<string>();
  for (const f of features) {
    if (f.geometry?.type) {
      geometryTypes.add(f.geometry.type);
    }
  }

  const legendItems: { type: string; color: string; icon: React.ReactNode }[] = [];

  if (geometryTypes.has('Point') || geometryTypes.has('MultiPoint')) {
    legendItems.push({
      type: 'Point',
      color: '#3b82f6',
      icon: <FiMapPin size={12} />,
    });
  }
  if (geometryTypes.has('LineString') || geometryTypes.has('MultiLineString')) {
    legendItems.push({
      type: 'Line',
      color: '#22c55e',
      icon: <FiMinus size={12} />,
    });
  }
  if (geometryTypes.has('Polygon') || geometryTypes.has('MultiPolygon')) {
    legendItems.push({
      type: 'Polygon',
      color: '#f97316',
      icon: <FiSquare size={12} />,
    });
  }

  if (legendItems.length === 0) return null;

  return (
    <div className="absolute bottom-4 left-16 z-10 bg-white/95 backdrop-blur-sm rounded-lg shadow-md border border-gray-200 px-3 py-2">
      <div className="text-[10px] text-gray-500 uppercase tracking-wide mb-1 font-medium">
        Legend ({features.length} features)
      </div>
      <div className="flex flex-col gap-1">
        {legendItems.map((item) => (
          <div key={item.type} className="flex items-center gap-1.5">
            <span style={{ color: item.color }}>{item.icon}</span>
            <span className="text-xs text-gray-600">{item.type}</span>
          </div>
        ))}
      </div>
    </div>
  );
}
