import { Fragment, useEffect } from "react";
import type { LatLngBoundsExpression } from "leaflet";
import {
  CircleMarker,
  MapContainer,
  Polyline,
  TileLayer,
  Tooltip,
  useMap,
  useMapEvents,
} from "react-leaflet";

import type { ParcoursResponse } from "@/api/generated";

import { ROAD_TYPE_COLORS, roadSegmentLabel } from "./route-types";

import "leaflet/dist/leaflet.css";

const COLORS = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2"];

type Coordinate = [number, number];
type MapRoute = Pick<ParcoursResponse, "id" | "name" | "coordinates"> &
  Partial<Pick<ParcoursResponse, "road_segments">>;

type RouteMapProps = {
  routes: MapRoute[];
  start?: Coordinate | null;
  end?: Coordinate | null;
  focus?: Coordinate | null;
  focusRouteId?: string | null;
  onMapClick?: (point: Coordinate) => void;
};

const MapView = ({
  routes,
  start,
  end,
  focus,
  focusRouteId,
}: Pick<RouteMapProps, "routes" | "start" | "end" | "focus" | "focusRouteId">) => {
  const map = useMap();

  useEffect(() => {
    if (focus) {
      map.setView(focus, 13);
      return;
    }

    if (focusRouteId) {
      const route = routes.find((item) => item.id === focusRouteId);
      if (route && route.coordinates.length > 1) {
        map.fitBounds(route.coordinates as LatLngBoundsExpression, { padding: [30, 30] });
        return;
      }
    }

    const points = [
      ...routes.flatMap((route) => route.coordinates),
      ...(start ? [start] : []),
      ...(end ? [end] : []),
    ];

    const firstPoint = points[0];
    if (firstPoint && points.length === 1) {
      map.setView(firstPoint, 13);
    } else if (points.length > 1) {
      map.fitBounds(points as LatLngBoundsExpression, { padding: [30, 30] });
    }
  }, [map, routes, start, end, focus, focusRouteId]);

  return null;
};

const MapClickHandler = ({ onMapClick }: Pick<RouteMapProps, "onMapClick">) => {
  useMapEvents({
    click(event) {
      onMapClick?.([event.latlng.lat, event.latlng.lng]);
    },
  });

  return null;
};

export const RouteMap = ({ routes, start, end, focus, focusRouteId, onMapClick }: RouteMapProps) => (
  <MapContainer center={[45.8992, 6.1294]} zoom={12} className="h-96 w-full rounded-lg">
    <TileLayer
      attribution="&copy; OpenStreetMap"
      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    />
    <MapView routes={routes} start={start} end={end} focus={focus} focusRouteId={focusRouteId} />
    <MapClickHandler onMapClick={onMapClick} />
    {routes.map((route, index) => {
      const segments = route.road_segments ?? [];
      return (
        <Fragment key={route.id}>
          <Polyline
            positions={route.coordinates}
            pathOptions={{
              color: segments.length > 0 ? "#cbd5e1" : COLORS[index % COLORS.length],
              weight: segments.length > 0 ? 5 : 3,
              opacity: segments.length > 0 ? 0.45 : 1,
            }}
          >
            <Tooltip>{route.name}</Tooltip>
          </Polyline>
          {segments.map((segment, segmentIndex) => {
            const positions = route.coordinates.slice(
              segment.start_index,
              segment.end_index + 1
            );
            if (positions.length < 2) {
              return null;
            }
            return (
              <Polyline
                key={`${route.id}-${segmentIndex}`}
                positions={positions}
                pathOptions={{ color: ROAD_TYPE_COLORS[segment.kind], weight: 4 }}
              >
                <Tooltip>{roadSegmentLabel(segment)}</Tooltip>
              </Polyline>
            );
          })}
        </Fragment>
      );
    })}
    {start ? (
      <CircleMarker
        center={start}
        radius={8}
        pathOptions={{ color: "#16a34a", fillColor: "#16a34a", fillOpacity: 0.9 }}
      >
        <Tooltip>Départ</Tooltip>
      </CircleMarker>
    ) : null}
    {end ? (
      <CircleMarker
        center={end}
        radius={8}
        pathOptions={{ color: "#dc2626", fillColor: "#dc2626", fillOpacity: 0.9 }}
      >
        <Tooltip>Arrivée</Tooltip>
      </CircleMarker>
    ) : null}
  </MapContainer>
);
