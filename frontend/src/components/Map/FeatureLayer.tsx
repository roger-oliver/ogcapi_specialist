import { useEffect, useRef } from 'react';
import VectorLayer from 'ol/layer/Vector';
import VectorSource from 'ol/source/Vector';
import GeoJSONFormat from 'ol/format/GeoJSON';
import Feature from 'ol/Feature';
import { useMap } from './MapContainer';
import { getFeatureStyle } from './FeatureStyler';

interface FeatureLayerProps {
  features: GeoJSON.Feature[];
  collectionId?: string;
  onFeatureClick?: (feature: Feature, coordinate: number[]) => void;
}

export function FeatureLayer({ features, collectionId, onFeatureClick }: FeatureLayerProps) {
  const { getMap } = useMap();
  const layerRef = useRef<VectorLayer | null>(null);
  const sourceRef = useRef<VectorSource | null>(null);

  // Initialize vector layer once
  useEffect(() => {
    const map = getMap();
    if (!map) return;

    const source = new VectorSource();
    const layer = new VectorLayer({
      source,
      style: (feature) => {
        const geomType = feature?.getGeometry()?.getType();
        return getFeatureStyle(geomType, collectionId);
      },
    });

    map.addLayer(layer);
    sourceRef.current = source;
    layerRef.current = layer;

    return () => {
      map.removeLayer(layer);
      source.clear();
      sourceRef.current = null;
      layerRef.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [getMap]);

  // Update features
  useEffect(() => {
    const source = sourceRef.current;
    const map = getMap();
    if (!source || !map) return;

    source.clear();

    if (features.length === 0) return;

    const format = new GeoJSONFormat();
    const featureCollection: GeoJSON.FeatureCollection = {
      type: 'FeatureCollection',
      features,
    };

    const olFeatures = format.readFeatures(featureCollection, {
      dataProjection: 'EPSG:4326',
      featureProjection: 'EPSG:4326',
    });

    source.addFeatures(olFeatures);

    // Auto-fit view to features
    const extent = source.getExtent();
    if (extent && extent[0] !== Infinity) {
      map.getView().fit(extent, {
        padding: [50, 50, 50, 50],
        maxZoom: 14,
        duration: 500,
      });
    }
  }, [features, collectionId, getMap]);

  // Click handler
  useEffect(() => {
    const map = getMap();
    if (!map || !onFeatureClick) return;

    const clickHandler = (evt: { pixel: number[]; coordinate: number[] }) => {
      const feature = map.forEachFeatureAtPixel(evt.pixel, (f) => f);
      if (feature && feature instanceof Feature) {
        onFeatureClick(feature, evt.coordinate);
      }
    };

    map.on('singleclick', clickHandler);
    return () => {
      map.un('singleclick', clickHandler);
    };
  }, [getMap, onFeatureClick]);

  return null;
}
