import { useEffect } from "react";
import type { LatLngBoundsExpression } from "leaflet";
import { MapContainer, Polyline, TileLayer, Tooltip, useMap } from "react-leaflet";

import type { ParcoursResponse } from "@/api/generated";

import "leaflet/dist/leaflet.css";

const COLORS = ["#2563eb", "#dc2626", "#16a34a", "#9333ea", "#ea580c", "#0891b2"];

type MapRoute = Pick<ParcoursResponse, "id" | "name" | "coordinates">;

const FitBounds = ({ routes }: { routes: MapRoute[] }) => {
  const map = useMap();

  useEffect(() => {
    const points = routes.flatMap((route) => route.coordinates);
    if (points.length > 0) {
      map.fitBounds(points as LatLngBoundsExpression, { padding: [30, 30] });
    }
  }, [map, routes]);

  return null;
};

export const RouteMap = ({ routes }: { routes: MapRoute[] }) => (
  <MapContainer center={[45.8992, 6.1294]} zoom={12} className="h-96 w-full rounded-lg">
    <TileLayer
      attribution="&copy; OpenStreetMap"
      url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
    />
    <FitBounds routes={routes} />
    {routes.map((route, index) => (
      <Polyline
        key={route.id}
        positions={route.coordinates}
        pathOptions={{ color: COLORS[index % COLORS.length], weight: 3 }}
      >
        <Tooltip>{route.name}</Tooltip>
      </Polyline>
    ))}
  </MapContainer>
);
