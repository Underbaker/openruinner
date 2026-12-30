import { describe, expect, test } from "bun:test";

import { parseCityResponse } from "./city-search";

describe("city search results", () => {
  test("converts Photon coordinates to latitude and longitude", () => {
    const results = parseCityResponse({
      features: [
        {
          properties: {
            osm_type: "R",
            osm_id: 276905,
            name: "Chartres",
            county: "Eure-et-Loir",
            country: "France",
          },
          geometry: { coordinates: [1.4881434, 48.4438601] },
        },
      ],
    });

    expect(results).toEqual([
      {
        id: "R/276905",
        label: "Chartres, Eure-et-Loir, France",
        point: [48.4438601, 1.4881434],
      },
    ]);
  });

  test("uses the city name when Photon has no place name", () => {
    const results = parseCityResponse({
      features: [
        {
          properties: { osm_type: "N", osm_id: 42, city: "Chartres" },
          geometry: { coordinates: [1.49, 48.44] },
        },
      ],
    });

    expect(results[0]?.label).toBe("Chartres");
  });

  test("ignores results without a usable name or coordinates", () => {
    expect(
      parseCityResponse({
        features: [
          {
            properties: { osm_type: "N", osm_id: 42 },
            geometry: { coordinates: [1.49, 48.44] },
          },
          {
            properties: { osm_type: "N", osm_id: 43, name: "Invalid" },
            geometry: { coordinates: [200, 48.44] },
          },
        ],
      })
    ).toEqual([]);
  });
});
