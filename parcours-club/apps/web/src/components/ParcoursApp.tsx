import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ClientOnly } from "@tanstack/react-router";
import { lazy, Suspense, useEffect, useMemo, useRef, useState } from "react";
import type { FormEvent } from "react";

import { CitySearch } from "@/components/CitySearch";
import type { CityResult } from "@/components/city-search";
import { ROAD_TYPE_COLORS, ROAD_TYPE_LABELS, ROAD_TYPE_ORDER } from "./route-types";
import {
  parcoursDeleteRoute,
  parcoursGenerateRoute,
  parcoursImportRoutes,
  parcoursListRoutes,
} from "@/api/generated";
import type {
  BatchImportResponse,
  DuplicateWarning,
  GenerateRequest,
  GenerateResponse,
  ParcoursResponse,
} from "@/api/generated";
import { unwrap } from "@/api/unwrap";
import { env } from "@/env";

const RouteMap = lazy(() =>
  import("@/components/RouteMap").then((module) => ({ default: module.RouteMap }))
);

const shapeLabels: Record<ParcoursResponse["shape"], string> = {
  boucle: "Boucle",
  aller_retour: "Aller-retour",
  ligne: "Ligne",
  inconnu: "Inconnu",
};

const routingModeLabels: Record<GenerateResponse["routing_mode"], string> = {
  valhalla: "Itinéraire calculé avec Valhalla.",
  brouter: "Itinéraire calculé avec BRouter (service de secours).",
  demo: "Tracé généré en mode démo.",
};

const EMPTY_ROUTES: ParcoursResponse[] = [];

type Coordinate = [number, number];

type FormState = {
  name: string;
  distanceKm: string;
  shape: GenerateRequest["shape"];
  loopStyle: GenerateRequest["loop_style"];
  startLat: string;
  startLon: string;
  endLat: string;
  endLon: string;
  avoidNationalRoads: boolean;
  departureAt: string;
};

const initialForm: FormState = {
  name: "",
  distanceKm: "10",
  shape: "boucle",
  loopStyle: "random",
  startLat: "",
  startLon: "",
  endLat: "",
  endLon: "",
  avoidNationalRoads: false,
  departureAt: "",
};

type LocationField = "start" | "end";
type TabId = "generate" | "import" | "library";

const TABS: { id: TabId; label: string; icon: string }[] = [
  { id: "generate", label: "Générer", icon: "✦" },
  { id: "import", label: "Importer GPX", icon: "⬇" },
  { id: "library", label: "Mes parcours", icon: "🗺" },
];

const toPoint = (lat: string, lon: string): Coordinate | null => {
  if (lat === "" || lon === "") {
    return null;
  }
  const parsedLat = Number(lat);
  const parsedLon = Number(lon);
  if (!Number.isFinite(parsedLat) || !Number.isFinite(parsedLon)) {
    return null;
  }
  return [parsedLat, parsedLon];
};

const errorMessage = (error: unknown): string =>
  error instanceof Error ? error.message : "Une erreur est survenue.";

const formatDuration = (distanceM: number): string => {
  const minutes = Math.round((distanceM / 1000 / 15) * 60);
  if (minutes >= 60) {
    const hours = Math.floor(minutes / 60);
    const rest = minutes % 60;
    return rest ? `${hours} h ${rest} min` : `${hours} h`;
  }
  return `${minutes} min`;
};

const DuplicateList = ({ duplicates }: { duplicates: DuplicateWarning[] }) => {
  if (duplicates.length === 0) {
    return null;
  }
  return (
    <div className="rounded-xl border border-amber-200/60 bg-amber-50/80 p-3 text-sm text-amber-900 backdrop-blur">
      <p className="font-medium">⚠ Des parcours existants sont proches :</p>
      <ul className="mt-1 list-disc pl-5">
        {duplicates.map((duplicate) => (
          <li key={duplicate.id}>
            {duplicate.level === "exact" ? "Doublon exact" : "Tracé proche"} : {duplicate.name}
          </li>
        ))}
      </ul>
    </div>
  );
};

const MapFallback = () => (
  <div className="flex h-96 w-full items-center justify-center rounded-2xl bg-slate-100 text-sm text-slate-500">
    <span className="animate-pulse">Carte en chargement…</span>
  </div>
);

const inputClass =
  "w-full rounded-xl border border-slate-200 bg-white px-4 py-2.5 text-sm text-slate-900 shadow-sm transition-all placeholder:text-slate-400 focus:border-blue-400 focus:outline-none focus:ring-4 focus:ring-blue-500/10";
const labelClass = "flex flex-col gap-1.5 text-sm font-medium text-slate-700";
const hintClass = "text-xs font-normal text-slate-400";

export const ParcoursApp = () => {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<TabId>("generate");
  const [form, setForm] = useState<FormState>(initialForm);
  const [importResult, setImportResult] = useState<BatchImportResponse | null>(null);
  const [generateResult, setGenerateResult] = useState<GenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picker, setPicker] = useState<LocationField | null>(null);
  const [mapFocus, setMapFocus] = useState<Coordinate | null>(null);
  const [focusRouteId, setFocusRouteId] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);
  const directoryInputRef = useRef<HTMLInputElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    directoryInputRef.current?.setAttribute("webkitdirectory", "");
    directoryInputRef.current?.setAttribute("directory", "");
  }, []);

  const routesQuery = useQuery({
    queryKey: ["parcours"],
    queryFn: () => unwrap(parcoursListRoutes({ throwOnError: true })),
  });
  const routes = routesQuery.data ?? EMPTY_ROUTES;
  const startPoint = useMemo(
    () => toPoint(form.startLat, form.startLon),
    [form.startLat, form.startLon]
  );
  const endPoint = useMemo(
    () => (form.shape === "boucle" ? null : toPoint(form.endLat, form.endLon)),
    [form.shape, form.endLat, form.endLon]
  );

  const handleMapClick = (point: Coordinate) => {
    if (picker === "start") {
      setForm((current) => ({
        ...current,
        startLat: point[0].toFixed(6),
        startLon: point[1].toFixed(6),
      }));
    } else if (picker === "end") {
      setForm((current) => ({
        ...current,
        endLat: point[0].toFixed(6),
        endLon: point[1].toFixed(6),
      }));
    }
    setMapFocus(point);
    setPicker(null);
  };

  const handleCitySelect = (city: CityResult) => {
    const point = city.point;
    setForm((current) => ({
      ...current,
      startLat: point[0].toFixed(6),
      startLon: point[1].toFixed(6),
    }));
    setMapFocus(point);
    setPicker(null);
    setTab("generate");
  };

  const importMutation = useMutation({
    mutationFn: (files: File[]) =>
      unwrap(parcoursImportRoutes({ body: { files }, throwOnError: true })),
    onSuccess: (data) => {
      setImportResult(data);
      setGenerateResult(null);
      setError(null);
      setMapFocus(null);
      setFocusRouteId(data.results[0]?.parcours.id ?? null);
      void queryClient.invalidateQueries({ queryKey: ["parcours"] });
    },
    onError: (cause) => setError(errorMessage(cause)),
  });

  const handleImportFiles = (files: File[]) => {
    if (files.length > 0) {
      importMutation.mutate(files);
    }
  };

  const generateMutation = useMutation({
    mutationFn: (payload: GenerateRequest) =>
      unwrap(parcoursGenerateRoute({ body: payload, throwOnError: true })),
    onSuccess: (data) => {
      setGenerateResult(data);
      setImportResult(null);
      setError(null);
      setMapFocus(null);
      setFocusRouteId(data.parcours.id);
      void queryClient.invalidateQueries({ queryKey: ["parcours"] });
    },
    onError: (cause) => setError(errorMessage(cause)),
  });

  const deleteMutation = useMutation({
    mutationFn: (route: ParcoursResponse) =>
      unwrap(
        parcoursDeleteRoute({
          path: { parcours_id: route.id },
          throwOnError: true,
        })
      ),
    onSuccess: (_data, route) => {
      setError(null);
      if (generateResult?.parcours.id === route.id) {
        setGenerateResult(null);
      }
      if (importResult?.results.some((result) => result.parcours.id === route.id)) {
        setImportResult(null);
      }
      if (focusRouteId === route.id) {
        setFocusRouteId(null);
      }
      void queryClient.invalidateQueries({ queryKey: ["parcours"] });
    },
    onError: (cause) => setError(errorMessage(cause)),
  });

  const updateForm = (field: keyof FormState, value: string) => {
    if (field === "startLat" || field === "startLon" || field === "endLat" || field === "endLon") {
      setMapFocus(null);
    }
    setForm((current) => ({ ...current, [field]: value }));
  };

  const submitGenerate = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const start: [number, number] = [Number(form.startLat), Number(form.startLon)];
    const end: [number, number] | null =
      form.shape === "boucle" ? null : [Number(form.endLat), Number(form.endLon)];
    const payload: GenerateRequest = {
      name: form.name,
      distance_km: Number(form.distanceKm),
      shape: form.shape,
      start,
      avoid_national_roads: form.avoidNationalRoads,
      ...(end ? { end } : {}),
      ...(form.shape === "boucle" ? { loop_style: form.loopStyle } : {}),
      ...(form.departureAt ? { departure_at: new Date(form.departureAt).toISOString() } : {}),
    };
    generateMutation.mutate(payload);
  };

  const deleteRoute = (route: ParcoursResponse) => {
    if (window.confirm(`Supprimer le parcours « ${route.name} » ?`)) {
      deleteMutation.mutate(route);
    }
  };

  const downloadGpx = async (route: ParcoursResponse) => {
    setError(null);
    try {
      const baseUrl = env.VITE_API_URL.replace(/\/+$/u, "");
      const response = await fetch(`${baseUrl}/api/parcours/${route.id}/gpx`);
      if (!response.ok) {
        throw new Error(`Téléchargement impossible (${response.status}).`);
      }
      const blob = await response.blob();
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = `${route.name.replace(/[^a-z0-9]+/gi, "-").toLowerCase() || "parcours"}.gpx`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
    } catch (cause) {
      setError(errorMessage(cause));
    }
  };

  const focusRoute = (route: ParcoursResponse) => {
    setFocusRouteId(route.id);
    setMapFocus(null);
    setTab("generate");
  };

  return (
    <div className="min-h-screen bg-gradient-to-br from-slate-50 via-blue-50/30 to-slate-50">
      {/* Header */}
      <header className="border-b border-slate-200/60 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto max-w-6xl px-4 py-5 sm:px-6">
          <div className="flex items-center gap-3">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-blue-500 to-blue-600 text-xl shadow-lg shadow-blue-500/25">
              🚴
            </div>
            <div>
              <h1 className="text-xl font-bold tracking-tight text-slate-900">
                Parcours Club Vélo
              </h1>
              <p className="text-xs text-slate-500">
                Générateur de tracés cyclables intelligents
              </p>
            </div>
          </div>
        </div>
      </header>

      {/* Tabs */}
      <nav className="sticky top-0 z-20 border-b border-slate-200/60 bg-white/80 backdrop-blur-xl">
        <div className="mx-auto flex max-w-6xl gap-1 px-4 sm:px-6">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              onClick={() => setTab(t.id)}
              className={`relative flex items-center gap-2 px-4 py-3 text-sm font-medium transition-colors ${
                tab === t.id ? "text-blue-600" : "text-slate-500 hover:text-slate-700"
              }`}
            >
              <span>{t.icon}</span>
              {t.label}
              {t.id === "library" && routes.length > 0 ? (
                <span className="rounded-full bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold text-slate-600">
                  {routes.length}
                </span>
              ) : null}
              {tab === t.id ? (
                <span className="absolute inset-x-2 bottom-0 h-0.5 rounded-full bg-blue-500" />
              ) : null}
            </button>
          ))}
        </div>
      </nav>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {error ? (
          <div
            role="alert"
            className="mb-4 flex items-start gap-3 rounded-xl border border-red-200 bg-red-50 p-4 text-sm text-red-800"
          >
            <span>⚠</span>
            <span>{error}</span>
            <button
              type="button"
              onClick={() => setError(null)}
              className="ml-auto text-red-400 hover:text-red-600"
            >
              ✕
            </button>
          </div>
        ) : null}

        {/* Onglet Générer */}
        {tab === "generate" ? (
          <div className="grid gap-6 lg:grid-cols-5">
            {/* Formulaire */}
            <div className="lg:col-span-2">
              <div className="rounded-2xl border border-slate-200/60 bg-white p-5 shadow-sm">
                <h2 className="mb-4 text-base font-semibold text-slate-900">
                  Nouveaux paramètres
                </h2>
                <form className="flex flex-col gap-4" onSubmit={submitGenerate}>
                  <label className={labelClass}>
                    Nom du parcours
                    <input
                      required
                      value={form.name}
                      onChange={(event) => updateForm("name", event.target.value)}
                      className={inputClass}
                      placeholder="Ex. Boucle du lundi"
                    />
                  </label>

                  <div className="grid grid-cols-2 gap-3">
                    <label className={labelClass}>
                      Distance (km)
                      <input
                        required
                        type="number"
                        min="0.1"
                        max="200"
                        step="0.1"
                        value={form.distanceKm}
                        onChange={(event) => updateForm("distanceKm", event.target.value)}
                        className={inputClass}
                      />
                    </label>
                    <label className={labelClass}>
                      Forme
                      <select
                        value={form.shape}
                        onChange={(event) => updateForm("shape", event.target.value)}
                        className={inputClass}
                      >
                        <option value="boucle">Boucle</option>
                        <option value="aller_retour">Aller-retour</option>
                        <option value="ligne">Ligne</option>
                      </select>
                    </label>
                  </div>

                  {form.shape === "boucle" ? (
                    <label className={labelClass}>
                      Style de la boucle
                      <select
                        value={form.loopStyle}
                        onChange={(event) => updateForm("loopStyle", event.target.value)}
                        className={inputClass}
                      >
                        <option value="random">🎲 Aléatoire</option>
                        <option value="circle">⭕ Cercle</option>
                        <option value="square">⬜ Carré</option>
                      </select>
                    </label>
                  ) : null}

                  <label className={labelClass}>
                    Date de départ <span className="font-normal text-slate-400">(optionnel)</span>
                    <input
                      type="datetime-local"
                      value={form.departureAt}
                      onChange={(event) => updateForm("departureAt", event.target.value)}
                      className={inputClass}
                    />
                    <span className={hintClass}>
                      Orientation optimale par rapport au vent
                    </span>
                  </label>

                  <label className="flex cursor-pointer items-start gap-3 rounded-xl bg-slate-50 p-3 transition-colors hover:bg-slate-100">
                    <input
                      type="checkbox"
                      checked={form.avoidNationalRoads}
                      onChange={(event) =>
                        setForm((current) => ({
                          ...current,
                          avoidNationalRoads: event.target.checked,
                        }))
                      }
                      className="mt-0.5 h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
                    />
                    <span className="text-sm text-slate-700">
                      Éviter les routes nationales
                      <span className="mt-0.5 block text-xs text-slate-400">
                        Privilégie pistes cyclables et routes secondaires
                      </span>
                    </span>
                  </label>

                  {/* Coordonnées */}
                  <div className="rounded-xl border border-slate-200 p-3">
                    <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                      Point de départ
                    </p>
                    <div className="grid grid-cols-2 gap-2">
                      <input
                        required
                        type="number"
                        step="any"
                        value={form.startLat}
                        onChange={(event) => updateForm("startLat", event.target.value)}
                        className={inputClass}
                        placeholder="Latitude"
                      />
                      <input
                        required
                        type="number"
                        step="any"
                        value={form.startLon}
                        onChange={(event) => updateForm("startLon", event.target.value)}
                        className={inputClass}
                        placeholder="Longitude"
                      />
                    </div>
                    <button
                      type="button"
                      onClick={() => setPicker((c) => (c === "start" ? null : "start"))}
                      className={`mt-2 w-full rounded-lg px-3 py-2 text-xs font-medium transition-all ${
                        picker === "start"
                          ? "bg-blue-600 text-white"
                          : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                      }`}
                    >
                      {picker === "start" ? "📍 Clique sur la carte…" : "📍 Choisir sur la carte"}
                    </button>
                  </div>

                  {form.shape !== "boucle" ? (
                    <div className="rounded-xl border border-slate-200 p-3">
                      <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-slate-500">
                        Point d'arrivée
                      </p>
                      <div className="grid grid-cols-2 gap-2">
                        <input
                          required
                          type="number"
                          step="any"
                          value={form.endLat}
                          onChange={(event) => updateForm("endLat", event.target.value)}
                          className={inputClass}
                          placeholder="Latitude"
                        />
                        <input
                          required
                          type="number"
                          step="any"
                          value={form.endLon}
                          onChange={(event) => updateForm("endLon", event.target.value)}
                          className={inputClass}
                          placeholder="Longitude"
                        />
                      </div>
                      <button
                        type="button"
                        onClick={() => setPicker((c) => (c === "end" ? null : "end"))}
                        className={`mt-2 w-full rounded-lg px-3 py-2 text-xs font-medium transition-all ${
                          picker === "end"
                            ? "bg-blue-600 text-white"
                            : "bg-slate-100 text-slate-600 hover:bg-slate-200"
                        }`}
                      >
                        {picker === "end" ? "📍 Clique sur la carte…" : "📍 Choisir sur la carte"}
                      </button>
                    </div>
                  ) : null}

                  <button
                    type="submit"
                    disabled={generateMutation.isPending}
                    className="mt-2 w-full rounded-xl bg-gradient-to-r from-blue-600 to-blue-500 px-4 py-3 font-semibold text-white shadow-lg shadow-blue-500/25 transition-all hover:shadow-xl hover:shadow-blue-500/30 hover:brightness-110 disabled:opacity-50 disabled:hover:shadow-lg"
                  >
                    {generateMutation.isPending ? (
                      <span className="flex items-center justify-center gap-2">
                        <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
                        Génération en cours…
                      </span>
                    ) : (
                      "✦ Générer le tracé"
                    )}
                  </button>
                </form>
              </div>

              {/* Résultat génération */}
              {generateResult ? (
                <div className="mt-4 flex flex-col gap-3 rounded-2xl border border-slate-200/60 bg-white p-5 shadow-sm">
                  <div className="flex items-start justify-between">
                    <div>
                      <p className="font-semibold text-slate-900">
                        {generateResult.parcours.name}
                      </p>
                      <p className="mt-1 text-sm text-slate-500">
                        {(generateResult.parcours.distance_m / 1000).toFixed(1)} km ·{" "}
                        {formatDuration(generateResult.parcours.distance_m)} ·{" "}
                        {shapeLabels[generateResult.parcours.shape]}
                      </p>
                    </div>
                    <span className="rounded-full bg-green-100 px-2.5 py-1 text-xs font-medium text-green-700">
                      Enregistré ✓
                    </span>
                  </div>
                  <p className="text-xs text-slate-400">
                    {routingModeLabels[generateResult.routing_mode]}
                  </p>
                  {generateResult.warning ? (
                    <p className="rounded-xl border border-amber-200/60 bg-amber-50 p-3 text-sm text-amber-800">
                      {generateResult.warning}
                    </p>
                  ) : null}
                  {generateResult.wind ? (
                    <p className="rounded-xl bg-sky-50 p-3 text-sm text-sky-800">
                      🌬 {generateResult.wind.summary}
                    </p>
                  ) : null}
                  {generateResult.parcours.cycleway_distance_m ? (
                    <p className="rounded-xl bg-green-50 p-3 text-sm text-green-800">
                      🚲 Piste cyclable sur{" "}
                      {(generateResult.parcours.cycleway_distance_m / 1000).toFixed(1)} km
                    </p>
                  ) : null}
                  <DuplicateList duplicates={generateResult.duplicates} />
                </div>
              ) : null}
            </div>

            {/* Carte */}
            <div className="lg:col-span-3">
              <div className="sticky top-20 overflow-hidden rounded-2xl border border-slate-200/60 bg-white shadow-sm">
                <div className="border-b border-slate-100 p-4">
                  <CitySearch onSelect={handleCitySelect} />
                </div>
                {picker ? (
                  <p className="mx-4 mt-3 rounded-xl border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
                    📍 Clique sur la carte pour choisir {picker === "start" ? "le départ" : "l'arrivée"}.
                  </p>
                ) : null}
                <div className="p-4">
                  <ClientOnly fallback={<MapFallback />}>
                    <Suspense fallback={<MapFallback />}>
                      <RouteMap
                        routes={routes}
                        start={startPoint}
                        end={endPoint}
                        focus={mapFocus}
                        focusRouteId={focusRouteId}
                        onMapClick={picker ? handleMapClick : undefined}
                      />
                    </Suspense>
                  </ClientOnly>
                </div>
                <div className="flex flex-wrap gap-x-4 gap-y-2 border-t border-slate-100 px-4 py-3 text-xs text-slate-500">
                  {ROAD_TYPE_ORDER.map((kind) => (
                    <span key={kind} className="flex items-center gap-1.5">
                      <span
                        className="inline-block h-2 w-4 rounded-full"
                        style={{ backgroundColor: ROAD_TYPE_COLORS[kind] }}
                      />
                      {ROAD_TYPE_LABELS[kind]}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : null}

        {/* Onglet Importer */}
        {tab === "import" ? (
          <div className="mx-auto max-w-2xl">
            <div
              className={`rounded-2xl border-2 border-dashed p-8 text-center transition-all ${
                isDragging
                  ? "border-blue-400 bg-blue-50"
                  : "border-slate-300 bg-white hover:border-slate-400"
              }`}
              onDragOver={(e) => {
                e.preventDefault();
                setIsDragging(true);
              }}
              onDragLeave={() => setIsDragging(false)}
              onDrop={(e) => {
                e.preventDefault();
                setIsDragging(false);
                handleImportFiles(Array.from(e.dataTransfer.files));
              }}
            >
              <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-100 text-2xl">
                📁
              </div>
              <h2 className="text-lg font-semibold text-slate-900">Importer des fichiers GPX</h2>
              <p className="mt-1 text-sm text-slate-500">
                Glisse-dépose tes fichiers ici ou clique pour parcourir
              </p>
              <div className="mt-5 flex flex-col items-center gap-3">
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="rounded-xl bg-blue-600 px-5 py-2.5 text-sm font-medium text-white shadow-sm transition-all hover:bg-blue-700"
                >
                  Sélectionner des fichiers
                </button>
                <button
                  type="button"
                  onClick={() => directoryInputRef.current?.click()}
                  className="text-sm text-slate-500 underline-offset-2 hover:text-slate-700 hover:underline"
                >
                  ou importer un dossier entier
                </button>
              </div>
              <input
                ref={fileInputRef}
                type="file"
                accept=".gpx,application/gpx+xml"
                multiple
                className="hidden"
                onChange={(event) => {
                  handleImportFiles(Array.from(event.target.files ?? []));
                  event.target.value = "";
                }}
              />
              <input
                ref={directoryInputRef}
                type="file"
                className="hidden"
                onChange={(event) => {
                  const files = Array.from(event.target.files ?? []).filter((file) =>
                    file.name.toLowerCase().endsWith(".gpx")
                  );
                  handleImportFiles(files);
                  event.target.value = "";
                }}
              />
              {importMutation.isPending ? (
                <p className="mt-4 flex items-center justify-center gap-2 text-sm text-slate-500">
                  <span className="h-4 w-4 animate-spin rounded-full border-2 border-slate-300 border-t-blue-600" />
                  Import en cours…
                </p>
              ) : null}
            </div>

            {importResult ? (
              <div className="mt-4 flex flex-col gap-3 rounded-2xl border border-slate-200/60 bg-white p-5 shadow-sm">
                <h3 className="font-semibold text-slate-900">Résultat de l'import</h3>
                {importResult.results.map((result) => (
                  <div
                    key={result.parcours.id}
                    className="rounded-xl bg-slate-50 p-4"
                  >
                    <div className="flex items-center justify-between">
                      <p className="text-sm font-medium text-slate-900">
                        ✓ {result.parcours.name}
                      </p>
                      <span className="text-xs text-slate-500">
                        {(result.parcours.distance_m / 1000).toFixed(1)} km
                      </span>
                    </div>
                    <div className="mt-2">
                      <DuplicateList duplicates={result.duplicates} />
                    </div>
                  </div>
                ))}
                {importResult.errors.map((importError) => (
                  <p
                    key={importError.filename}
                    className="rounded-xl bg-red-50 p-3 text-sm text-red-700"
                  >
                    ✕ {importError.filename} : {importError.error}
                  </p>
                ))}
                <button
                  type="button"
                  onClick={() => setTab("library")}
                  className="mt-2 text-sm font-medium text-blue-600 hover:text-blue-700"
                >
                  Voir mes parcours →
                </button>
              </div>
            ) : null}
          </div>
        ) : null}

        {/* Onglet Bibliothèque */}
        {tab === "library" ? (
          <div>
            <div className="mb-4 flex items-center justify-between">
              <h2 className="text-lg font-semibold text-slate-900">
                Mes parcours
                <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">
                  {routes.length}
                </span>
              </h2>
            </div>
            {routesQuery.isLoading ? (
              <p className="text-sm text-slate-500">Chargement…</p>
            ) : null}
            {routesQuery.isError ? (
              <p role="alert" className="text-sm text-red-700">
                {errorMessage(routesQuery.error)}
              </p>
            ) : null}
            {!routesQuery.isLoading && routes.length === 0 ? (
              <div className="rounded-2xl border border-dashed border-slate-300 bg-white p-12 text-center">
                <div className="mx-auto mb-4 flex h-14 w-14 items-center justify-center rounded-2xl bg-slate-100 text-2xl">
                  🗺
                </div>
                <p className="text-slate-500">Aucun parcours enregistré pour le moment.</p>
                <button
                  type="button"
                  onClick={() => setTab("generate")}
                  className="mt-4 text-sm font-medium text-blue-600 hover:text-blue-700"
                >
                  Générer mon premier tracé →
                </button>
              </div>
            ) : null}
            <ul className="grid gap-3 sm:grid-cols-2">
              {routes.map((route) => (
                <li
                  key={route.id}
                  className="group rounded-2xl border border-slate-200/60 bg-white p-4 shadow-sm transition-all hover:shadow-md"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="truncate font-semibold text-slate-900">{route.name}</p>
                      <p className="mt-1 text-sm text-slate-500">
                        {(route.distance_m / 1000).toFixed(1)} km ·{" "}
                        {formatDuration(route.distance_m)}
                      </p>
                      <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
                        <span className="rounded-full bg-slate-100 px-2 py-0.5 text-slate-600">
                          {shapeLabels[route.shape]}
                        </span>
                        <span
                          className={`rounded-full px-2 py-0.5 ${
                            route.source === "import"
                              ? "bg-purple-100 text-purple-700"
                              : "bg-blue-100 text-blue-700"
                          }`}
                        >
                          {route.source === "import" ? "Importé" : "Généré"}
                        </span>
                        {route.cycleway_distance_m ? (
                          <span className="rounded-full bg-green-100 px-2 py-0.5 text-green-700">
                            🚲 {(route.cycleway_distance_m / 1000).toFixed(1)} km piste
                          </span>
                        ) : null}
                      </div>
                    </div>
                  </div>
                  <div className="mt-3 flex gap-2 border-t border-slate-100 pt-3">
                    <button
                      type="button"
                      onClick={() => focusRoute(route)}
                      className="flex-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-200"
                    >
                      📍 Voir sur la carte
                    </button>
                    <button
                      type="button"
                      onClick={() => void downloadGpx(route)}
                      className="flex-1 rounded-lg bg-slate-100 px-3 py-1.5 text-xs font-medium text-slate-600 transition-colors hover:bg-slate-200"
                    >
                      ⬇ GPX
                    </button>
                    <button
                      type="button"
                      disabled={deleteMutation.isPending}
                      onClick={() => deleteRoute(route)}
                      className="rounded-lg bg-red-50 px-3 py-1.5 text-xs font-medium text-red-600 transition-colors hover:bg-red-100 disabled:opacity-50"
                    >
                      ✕
                    </button>
                  </div>
                </li>
              ))}
            </ul>
          </div>
        ) : null}
      </main>
    </div>
  );
};
