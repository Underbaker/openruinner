import type { RoadSegment } from "@/api/generated";

export type RoadKind = RoadSegment["kind"];

export const ROAD_TYPE_ORDER: RoadKind[] = [
  "cycleway",
  "national",
  "departmental",
  "primary",
  "local",
  "other",
];

export const ROAD_TYPE_LABELS: Record<RoadKind, string> = {
  cycleway: "Piste cyclable",
  national: "Route nationale",
  departmental: "Route départementale",
  primary: "Route principale",
  local: "Route locale",
  other: "Autre infrastructure",
};

export const ROAD_TYPE_COLORS: Record<RoadKind, string> = {
  cycleway: "#16a34a",
  national: "#dc2626",
  departmental: "#ea580c",
  primary: "#2563eb",
  local: "#64748b",
  other: "#9333ea",
};

export const roadSegmentLabel = (segment: RoadSegment): string => {
  const label = ROAD_TYPE_LABELS[segment.kind];
  const names = segment.names?.filter((name) => name.trim() !== "") ?? [];
  return names.length > 0 ? `${label} · ${names.join(", ")}` : label;
};
