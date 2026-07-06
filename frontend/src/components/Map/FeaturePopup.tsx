import { useEffect, useRef, useState } from 'react';
import Overlay from 'ol/Overlay';
import Feature from 'ol/Feature';
import { useMap } from './MapContainer';
import { FiX } from 'react-icons/fi';

interface FeaturePopupProps {
  feature: Feature | null;
  coordinate: number[] | null;
  onClose: () => void;
}

export function FeaturePopup({ feature, coordinate, onClose }: FeaturePopupProps) {
  const { getMap } = useMap();
  const overlayRef = useRef<Overlay | null>(null);
  const popupRef = useRef<HTMLDivElement>(null);
  const [properties, setProperties] = useState<Record<string, unknown>>({});
  const [geometryType, setGeometryType] = useState<string>('');
  const [featureId, setFeatureId] = useState<string>('');

  // Create overlay
  useEffect(() => {
    const map = getMap();
    if (!map || !popupRef.current) return;

    const overlay = new Overlay({
      element: popupRef.current,
      autoPan: { animation: { duration: 200 } },
    });

    map.addOverlay(overlay);
    overlayRef.current = overlay;

    return () => {
      map.removeOverlay(overlay);
      overlayRef.current = null;
    };
  }, [getMap]);

  // Update overlay position and content
  useEffect(() => {
    if (!feature || !coordinate) {
      overlayRef.current?.setPosition(undefined);
      return;
    }

    const props = feature.getProperties();
    const geom = feature.getGeometry();

    setProperties(props);
    setGeometryType(geom?.getType() || 'Unknown');
    setFeatureId(String(feature.getId() || 'N/A'));

    overlayRef.current?.setPosition(coordinate as [number, number]);
  }, [feature, coordinate]);

  // Close on Escape
  useEffect(() => {
    const handler = (e: KeyboardEvent) => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('keydown', handler);
    return () => document.removeEventListener('keydown', handler);
  }, [onClose]);

  if (!feature) return null;

  const displayProps = { ...properties };
  delete displayProps.geometry;

  return (
    <div
      ref={popupRef}
      className="bg-white rounded-lg shadow-xl border border-gray-200 max-w-xs max-h-64 overflow-auto pointer-events-auto"
      style={{ padding: 0 }}
    >
      {/* Header */}
      <div className="flex items-center justify-between px-3 py-2 bg-gray-50 border-b border-gray-200 rounded-t-lg">
        <div className="flex items-center gap-2">
          <span className="text-xs font-medium px-1.5 py-0.5 rounded bg-blue-100 text-blue-700">
            {geometryType}
          </span>
          <span className="text-xs text-gray-500 font-mono">#{featureId}</span>
        </div>
        <button
          onClick={onClose}
          className="p-0.5 rounded hover:bg-gray-200 text-gray-500 hover:text-gray-700 transition-colors"
        >
          <FiX size={14} />
        </button>
      </div>

      {/* Properties */}
      <div className="p-3">
        <table className="w-full text-xs">
          <tbody>
            {Object.entries(displayProps).map(([key, value]) => (
              <tr key={key} className="border-b border-gray-100 last:border-0">
                <td className="py-1 pr-2 font-medium text-gray-600 align-top whitespace-nowrap">
                  {key}
                </td>
                <td className="py-1 text-gray-800 break-all">
                  {typeof value === 'object'
                    ? JSON.stringify(value, null, 0)
                    : String(value ?? 'N/A')}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
