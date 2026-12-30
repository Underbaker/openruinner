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

const cardClass = "rounded-xl border border-slate-200 bg-white p-5 shadow-sm";
const sectionTitleClass = "text-lg font-semibold text-slate-900";
const labelClass = "flex flex-col gap-1 text-sm font-medium text-slate-700";
const inputClass =
  "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 shadow-sm focus:border-blue-500 focus:outline-none focus:ring-2 focus:ring-blue-200";
const secondaryButtonClass =
  "rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 shadow-sm hover:bg-slate-50";
const primaryButtonClass =
  "mt-2 w-full rounded-lg bg-blue-600 px-4 py-2 font-medium text-white shadow-sm hover:bg-blue-700 disabled:opacity-50";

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
    <div className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-900">
      <p className="font-medium">Attention, des parcours existants sont proches :</p>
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
  <div className="flex h-96 w-full items-center justify-center rounded-lg bg-slate-100 text-sm text-slate-600">
    Carte disponible après chargement…
  </div>
);

export const ParcoursApp = () => {
  const queryClient = useQueryClient();
  const [form, setForm] = useState<FormState>(initialForm);
  const [importResult, setImportResult] = useState<BatchImportResponse | null>(null);
  const [generateResult, setGenerateResult] = useState<GenerateResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [picker, setPicker] = useState<LocationField | null>(null);
  const [mapFocus, setMapFocus] = useState<Coordinate | null>(null);
  const [focusRouteId, setFocusRouteId] = useState<string | null>(null);
  const directoryInputRef = useRef<HTMLInputElement>(null);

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

  return (
    <main className="mx-auto flex max-w-5xl flex-col gap-8 px-4 py-8 sm:px-6">
      <header className="border-b border-slate-200 pb-6">
        <h1 className="text-3xl font-bold tracking-tight text-slate-900">Parcours club vélo</h1>
        <p className="mt-2 max-w-2xl text-slate-600">
          Importez vos GPX OpenRunner et générez de nouveaux tracés cyclables, avec carte, vent et
          export GPX.
        </p>
      </header>

      {error ? (
        <p role="alert" className="rounded-lg border border-red-200 bg-red-50 p-4 text-sm text-red-800">
          {error}
        </p>
      ) : null}

      <section className="grid gap-6 lg:grid-cols-2">
        <div className={cardClass}>
          <h2 className={sectionTitleClass}>Importer des parcours</h2>
          <p className="mt-1 text-sm text-slate-500">
            Sélectionnez des fichiers GPX ou un dossier exporté depuis OpenRunner.
          </p>
          <input
            type="file"
            accept=".gpx,application/gpx+xml"
            multiple
            className="mt-4 block w-full text-sm text-slate-700"
            onChange={(event) => {
              handleImportFiles(Array.from(event.target.files ?? []));
              event.target.value = "";
            }}
          />
          <label className={`${labelClass} mt-4`}>
            Importer un dossier de GPX
            <input
              ref={directoryInputRef}
              type="file"
              className="mt-1 block w-full text-sm font-normal text-slate-700"
              onChange={(event) => {
                const files = Array.from(event.target.files ?? []).filter((file) =>
                  file.name.toLowerCase().endsWith(".gpx")
                );
                handleImportFiles(files);
                event.target.value = "";
              }}
            />
            <span className="text-xs font-normal text-slate-500">
              Sélectionne le dossier contenant les fichiers .gpx exportés d’OpenRunner.
            </span>
          </label>
          {importMutation.isPending ? <p className="mt-3 text-sm text-slate-500">Import en cours…</p> : null}
          {importResult ? (
            <div className="mt-5 flex flex-col gap-3 rounded-xl bg-slate-50 p-4">
              {importResult.results.map((result) => (
                <div key={result.parcours.id}>
                  <p className="text-sm font-medium text-slate-900">
                    {result.parcours.name} importé ({(result.parcours.distance_m / 1000).toFixed(1)} km).
                  </p>
                  <div className="mt-2">
                    <DuplicateList duplicates={result.duplicates} />
                  </div>
                </div>
              ))}
              {importResult.errors.map((importError) => (
                <p key={importError.filename} className="text-sm text-red-700">
                  {importError.filename} : {importError.error}
                </p>
              ))}
            </div>
          ) : null}
        </div>

        <div className={cardClass}>
          <h2 className={sectionTitleClass}>Générer un parcours</h2>
          <form className="mt-5 flex flex-col gap-4" onSubmit={submitGenerate}>
            <label className={labelClass}>
              Nom
              <input
                required
                value={form.name}
                onChange={(event) => updateForm("name", event.target.value)}
                className={inputClass}
              />
            </label>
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
              <span className="text-xs font-normal text-slate-500">
                Maximum 200 km avec le service de routage public.
              </span>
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
            {form.shape === "boucle" ? (
              <label className={labelClass}>
                Style de la boucle
                <select
                  value={form.loopStyle}
                  onChange={(event) => updateForm("loopStyle", event.target.value)}
                  className={inputClass}
                >
                  <option value="random">Aléatoire</option>
                  <option value="circle">Cercle</option>
                  <option value="square">Carré</option>
                </select>
              </label>
            ) : null}
            <label className={labelClass}>
              Date et heure de départ (optionnel)
              <input
                type="datetime-local"
                value={form.departureAt}
                onChange={(event) => updateForm("departureAt", event.target.value)}
                className={inputClass}
              />
              <span className="text-xs font-normal text-slate-500">
                Permet d’orienter la boucle : vent de face possible sur la première moitié, dans le
                dos sur la deuxième.
              </span>
            </label>
            <label className="flex items-start gap-2 text-sm text-slate-700">
              <input
                type="checkbox"
                checked={form.avoidNationalRoads}
                onChange={(event) =>
                  setForm((current) => ({
                    ...current,
                    avoidNationalRoads: event.target.checked,
                  }))
                }
                className="mt-1 h-4 w-4 rounded border-slate-300 text-blue-600 focus:ring-blue-500"
              />
              <span>
                Éviter les routes nationales / principales (ex. N10)
                <span className="mt-1 block text-xs text-slate-500">
                  Privilégie les pistes cyclables et les routes secondaires.
                </span>
              </span>
            </label>
            <div className="grid grid-cols-2 gap-3">
              <label className={labelClass}>
                Départ latitude
                <input
                  required
                  type="number"
                  step="any"
                  value={form.startLat}
                  onChange={(event) => updateForm("startLat", event.target.value)}
                  className={inputClass}
                />
              </label>
              <label className={labelClass}>
                Départ longitude
                <input
                  required
                  type="number"
                  step="any"
                  value={form.startLon}
                  onChange={(event) => updateForm("startLon", event.target.value)}
                  className={inputClass}
                />
              </label>
            </div>
            <button
              type="button"
              className={secondaryButtonClass}
              onClick={() => setPicker((current) => (current === "start" ? null : "start"))}
            >
              {picker === "start" ? "Clique sur la carte pour choisir le départ" : "Choisir le départ sur la carte"}
            </button>
            {form.shape !== "boucle" ? (
              <>
                <div className="grid grid-cols-2 gap-3">
                  <label className={labelClass}>
                    Arrivée latitude
                    <input
                      required
                      type="number"
                      step="any"
                      value={form.endLat}
                      onChange={(event) => updateForm("endLat", event.target.value)}
                      className={inputClass}
                    />
                  </label>
                  <label className={labelClass}>
                    Arrivée longitude
                    <input
                      required
                      type="number"
                      step="any"
                      value={form.endLon}
                      onChange={(event) => updateForm("endLon", event.target.value)}
                      className={inputClass}
                    />
                  </label>
                </div>
                <button
                  type="button"
                  className={secondaryButtonClass}
                  onClick={() => setPicker((current) => (current === "end" ? null : "end"))}
                >
                  {picker === "end"
                    ? "Clique sur la carte pour choisir l’arrivée"
                    : "Choisir l’arrivée sur la carte"}
                </button>
              </>
            ) : null}
            <button
              type="submit"
              disabled={generateMutation.isPending}
              className={primaryButtonClass}
            >
              {generateMutation.isPending ? "Génération…" : "Générer le tracé"}
            </button>
          </form>
          {generateResult ? (
            <div className="mt-5 flex flex-col gap-3 rounded-xl bg-slate-50 p-4">
              <p className="text-sm font-medium text-slate-900">
                {generateResult.parcours.name} est enregistré ({(generateResult.parcours.distance_m / 1000).toFixed(1)} km · {formatDuration(generateResult.parcours.distance_m)} · {shapeLabels[generateResult.parcours.shape]}).
              </p>
              <p className="text-sm text-slate-600">
                {routingModeLabels[generateResult.routing_mode]}
              </p>
              {generateResult.routing_mode === "brouter" ? (
                <p className="text-xs text-slate-500">
                  Les types de routes sont estimés avec BRouter.
                </p>
              ) : null}
              {generateResult.warning ? (
                <p className="rounded-lg border border-amber-200 bg-amber-50 p-3 text-sm text-amber-800">
                  {generateResult.warning}
                </p>
              ) : null}
              {generateResult.wind ? (
                <p className="rounded-lg bg-sky-50 p-3 text-sm text-sky-800">{generateResult.wind.summary}</p>
              ) : null}
              {generateResult.parcours.cycleway_distance_m ? (
                <p className="rounded-lg bg-green-50 p-3 text-sm text-green-800">
                  Piste cyclable sur {(generateResult.parcours.cycleway_distance_m / 1000).toFixed(1)} km.
                </p>
              ) : null}
              <DuplicateList duplicates={generateResult.duplicates} />
            </div>
          ) : null}
        </div>
      </section>

      <section className={cardClass}>
        <h2 className={sectionTitleClass}>Carte des parcours</h2>
        <div className="mt-4">
          <CitySearch onSelect={handleCitySelect} />
        </div>
        {picker ? (
          <p className="mt-3 rounded-lg border border-blue-200 bg-blue-50 p-3 text-sm text-blue-800">
            Clique sur la carte pour choisir {picker === "start" ? "le départ" : "l’arrivée"}.
          </p>
        ) : null}
        <div className="mt-4 overflow-hidden rounded-lg border border-slate-200">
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
        <div className="mt-3 flex flex-wrap gap-x-4 gap-y-2 text-xs text-slate-500">
          {ROAD_TYPE_ORDER.map((kind) => (
            <span key={kind} className="flex items-center gap-1">
              <span
                className="inline-block h-2 w-4 rounded-full"
                style={{ backgroundColor: ROAD_TYPE_COLORS[kind] }}
              />
              {ROAD_TYPE_LABELS[kind]}
            </span>
          ))}
        </div>
      </section>

      <section>
        <h2 className={sectionTitleClass}>
          Parcours enregistrés
          <span className="ml-2 rounded-full bg-slate-100 px-2 py-0.5 text-xs font-medium text-slate-600">
            {routes.length}
          </span>
        </h2>
        <div className="mt-4">
          {routesQuery.isLoading ? <p className="text-sm text-slate-500">Chargement…</p> : null}
          {routesQuery.isError ? <p role="alert" className="text-sm text-red-700">{errorMessage(routesQuery.error)}</p> : null}
          {!routesQuery.isLoading && routes.length === 0 ? (
            <p className="rounded-xl border border-dashed border-slate-300 p-6 text-center text-sm text-slate-500">
              Aucun parcours enregistré pour le moment.
            </p>
          ) : null}
          <ul className="flex flex-col gap-3">
            {routes.map((route) => (
              <li
                key={route.id}
                className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm"
              >
                <div>
                  <p className="font-semibold text-slate-900">{route.name}</p>
                  <p className="mt-1 text-sm text-slate-500">
                    {(route.distance_m / 1000).toFixed(1)} km · {formatDuration(route.distance_m)} ·{" "}
                    {shapeLabels[route.shape]} · {route.source === "import" ? "Importé" : "Généré"}
                  </p>
                  {route.cycleway_distance_m ? (
                    <p className="mt-1 text-xs text-green-700">
                      Piste cyclable : {(route.cycleway_distance_m / 1000).toFixed(1)} km
                    </p>
                  ) : null}
                </div>
                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 hover:bg-slate-50"
                    onClick={() => void downloadGpx(route)}
                  >
                    Télécharger GPX
                  </button>
                  <button
                    type="button"
                    disabled={deleteMutation.isPending}
                    className="rounded-lg border border-red-200 bg-white px-3 py-1.5 text-sm font-medium text-red-700 hover:bg-red-50 disabled:opacity-50"
                    onClick={() => deleteRoute(route)}
                  >
                    {deleteMutation.isPending ? "Suppression…" : "Supprimer"}
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      </section>
    </main>
  );
};
