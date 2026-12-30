import { useState } from "react";
import type { FormEvent } from "react";

import { searchCities } from "./city-search";
import type { CityResult } from "./city-search";

type CitySearchProps = {
  onSelect: (city: CityResult) => void;
};

export const CitySearch = ({ onSelect }: CitySearchProps) => {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<CityResult[]>([]);
  const [status, setStatus] = useState<string | null>(null);
  const [isSearching, setIsSearching] = useState(false);

  const runSearch = async (city: string) => {
    setIsSearching(true);
    setStatus(null);
    setResults([]);
    try {
      const matches = await searchCities(city);
      setResults(matches);
      if (matches.length === 0) {
        setStatus("Aucune ville trouvée.");
      }
    } catch (cause) {
      setStatus(cause instanceof Error ? cause.message : "La recherche de ville a échoué.");
    } finally {
      setIsSearching(false);
    }
  };

  const submitSearch = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const city = query.trim();
    if (!city) {
      setStatus("Saisis le nom d’une ville.");
      return;
    }
    void runSearch(city);
  };

  return (
    <div className="mb-3 rounded-md border p-3">
      <form className="flex flex-col gap-2 sm:flex-row sm:items-end" onSubmit={submitSearch}>
        <label className="flex flex-1 flex-col gap-1 text-sm">
          Ville de départ
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Ex. Chartres"
            className="rounded-md border px-3 py-2"
          />
        </label>
        <button
          type="submit"
          disabled={isSearching}
          className="rounded-md border px-3 py-2 text-sm disabled:opacity-50"
        >
          {isSearching ? "Recherche…" : "Rechercher"}
        </button>
      </form>
      {status ? (
        <p role="status" className="mt-2 text-sm text-slate-600">
          {status}
        </p>
      ) : null}
      {results.length > 0 ? (
        <ul className="mt-2 flex flex-col gap-1">
          {results.map((result) => (
            <li key={result.id}>
              <button
                type="button"
                className="w-full rounded-md px-3 py-2 text-left text-sm hover:bg-slate-100"
                onClick={() => {
                  onSelect(result);
                  setResults([]);
                  setStatus(null);
                }}
              >
                {result.label}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
};
