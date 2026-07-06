import Style from 'ol/style/Style';
import CircleGeom from 'ol/style/Circle';
import Fill from 'ol/style/Fill';
import Stroke from 'ol/style/Stroke';

const GEOMETRY_COLORS: Record<string, { fill: string; stroke: string }> = {
  Point: { fill: '#3b82f6', stroke: '#2563eb' },
  MultiPoint: { fill: '#3b82f6', stroke: '#2563eb' },
  LineString: { fill: '#22c55e', stroke: '#16a34a' },
  MultiLineString: { fill: '#22c55e', stroke: '#16a34a' },
  Polygon: { fill: '#f97316', stroke: '#ea580c' },
  MultiPolygon: { fill: '#f97316', stroke: '#ea580c' },
};

const COLLECTION_PALETTE = [
  { fill: '#3b82f6', stroke: '#2563eb' },
  { fill: '#22c55e', stroke: '#16a34a' },
  { fill: '#f97316', stroke: '#ea580c' },
  { fill: '#a855f7', stroke: '#9333ea' },
  { fill: '#ec4899', stroke: '#db2777' },
  { fill: '#eab308', stroke: '#ca8a04' },
  { fill: '#14b8a6', stroke: '#0d9488' },
  { fill: '#ef4444', stroke: '#dc2626' },
];

let collectionColorIndex = 0;
const collectionColorMap = new Map<string, { fill: string; stroke: string }>();

function getCollectionColor(collectionId?: string): { fill: string; stroke: string } {
  if (collectionId && collectionColorMap.has(collectionId)) {
    return collectionColorMap.get(collectionId)!;
  }
  const color = COLLECTION_PALETTE[collectionColorIndex % COLLECTION_PALETTE.length];
  collectionColorIndex++;
  if (collectionId) {
    collectionColorMap.set(collectionId, color);
  }
  return color;
}

export function getFeatureStyle(
  geometryType: string | undefined,
  collectionId?: string,
): Style {
  const colors = collectionId
    ? getCollectionColor(collectionId)
    : GEOMETRY_COLORS[geometryType || 'Point'] || GEOMETRY_COLORS.Point;

  if (geometryType === 'Point' || geometryType === 'MultiPoint') {
    return new Style({
      image: new CircleGeom({
        radius: 7,
        fill: new Fill({ color: colors.fill }),
        stroke: new Stroke({ color: '#ffffff', width: 2 }),
      }),
    });
  }

  if (geometryType === 'LineString' || geometryType === 'MultiLineString') {
    return new Style({
      stroke: new Stroke({
        color: colors.stroke,
        width: 3,
      }),
    });
  }

  // Polygon / MultiPolygon
  return new Style({
    fill: new Fill({ color: colors.fill + '4d' }), // 30% opacity
    stroke: new Stroke({
      color: colors.stroke,
      width: 2,
    }),
  });
}

export function resetCollectionColors() {
  collectionColorIndex = 0;
  collectionColorMap.clear();
}
