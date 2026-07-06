import OlMap from 'ol/Map';
import View from 'ol/View';
import TileLayer from 'ol/layer/Tile';
import XYZ from 'ol/source/XYZ';
import { useEffect, useRef, createContext, useContext, type ReactNode } from 'react';
import { useSettings } from '../../contexts/SettingsContext';

interface MapContextValue {
  getMap: () => OlMap | null;
}

const MapContext = createContext<MapContextValue | null>(null);

export function useMap() {
  const ctx = useContext(MapContext);
  if (!ctx) {
    throw new Error('useMap must be used within MapContainer');
  }
  return ctx;
}

export function MapContainer({
  children,
  onMapReady,
}: {
  children: ReactNode;
  onMapReady?: (map: OlMap) => void;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const mapRef = useRef<OlMap | null>(null);
  const { settings } = useSettings();

  useEffect(() => {
    if (!containerRef.current || mapRef.current) return;

    const osmLayer = new TileLayer({
      source: new XYZ({
        url: 'https://{a-c}.tile.openstreetmap.org/{z}/{x}/{y}.png',
        attributions: '&copy; OpenStreetMap contributors',
        maxZoom: 19,
      }),
    });

    const map = new OlMap({
      target: containerRef.current,
      layers: [osmLayer],
      view: new View({
        center: settings.mapCenter,
        zoom: settings.mapZoom,
        projection: 'EPSG:4326',
      }),
    });

    mapRef.current = map;
    onMapReady?.(map);

    return () => {
      map.setTarget(undefined);
      mapRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const getMap = () => mapRef.current;

  return (
    <MapContext.Provider value={{ getMap }}>
      <div ref={containerRef} className="absolute inset-0" />
      {children}
    </MapContext.Provider>
  );
}
