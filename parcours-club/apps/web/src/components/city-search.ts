import { z } from "zod";

export type CityResult = {
  id: string;
  label: string;
  point: [number, number];
};

const cityResponseSchema = z.object({
  features: z.array(
    z.object({
      properties: z.object({
        osm_type: z.string(),
        osm_id: z.number(),
        name: z.string().nullish(),
        city: z.string().nullish(),
        county: z.string().nullish(),
        state: z.string().nullish(),
        country: z.string().nullish(),
      }),
      geometry: z.object({
        coordinates: z.tuple([z.number(), z.number()]),
      }),
    })
  ),
});

export const parseCityResponse = (input: unknown): CityResult[] => {
  const { features } = cityResponseSchema.parse(input);

  return features.flatMap((feature) => {
    const [longitude, latitude] = feature.geometry.coordinates;
    const name = feature.properties.name ?? feature.properties.city;
    if (!name || latitude < -90 || latitude > 90 || longitude < -180 || longitude > 180) {
      return [];
    }

    const details = [
      feature.properties.county,
      feature.properties.state,
      feature.properties.country,
    ].filter((value): value is string => Boolean(value));

    return [
      {
        id: `${feature.properties.osm_type}/${feature.properties.osm_id}`,
        label: [name, ...details].join(", "),
        point: [latitude, longitude] as [number, number],
      },
    ];
  });
};

export const searchCities = async (query: string, signal?: AbortSignal): Promise<CityResult[]> => {
  const url = new URL("https://photon.komoot.io/api/");
  url.searchParams.set("q", query);
  url.searchParams.set("limit", "5");
  url.searchParams.set("lang", "fr");

  const response = await fetch(url, {
    signal,
    headers: { Accept: "application/json" },
  });
  if (!response.ok) {
    throw new Error(`La recherche de ville a échoué (${response.status}).`);
  }

  const body: unknown = await response.json();
  return parseCityResponse(body);
};
