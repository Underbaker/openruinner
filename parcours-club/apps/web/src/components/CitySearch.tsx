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
      setStatus("Saisis le nom d'une ville.");
      return;
    }
    void runSearch(city);
  };

  return (
    <div className="relative">
      <form className="flex gap-2" onSubmit={submitSearch}>
        <div className="relative flex-1">
          <span className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 text-slate-400">
            🔍
          </span>
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Rechercher une ville de départ…"
            className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2.5 pl-10 pr-4 text-sm transition-all placeholder:text-slate-400 focus:border-blue-400 focus:bg-white focus:outline-none focus:ring-4 focus:ring-blue-500/10"
          />
        </div>
        <button
          type="submit"
          disabled={isSearching}
          className="rounded-xl bg-slate-900 px-4 py-2.5 text-sm font-medium text-white transition-all hover:bg-slate-700 disabled:opacity-50"
        >
          {isSearching ? (
            <span className="h-4 w-4 animate-spin rounded-full border-2 border-white/30 border-t-white" />
          ) : (
            "OK"
          )}
        </button>
      </form>
      {status ? (
        <p role="status" className="mt-2 text-xs text-slate-500">
          {status}
        </p>
      ) : null}
      {results.length > 0 ? (
        <ul className="absolute z-30 mt-1 w-full overflow-hidden rounded-xl border border-slate-200 bg-white shadow-lg">
          {results.map((result) => (
            <li key={result.id}>
              <button
                type="button"
                className="w-full px-4 py-2.5 text-left text-sm transition-colors hover:bg-blue-50"
                onClick={() => {
                  onSelect(result);
                  setResults([]);
                  setStatus(null);
                  setQuery("");
                }}
              >
                <span className="mr-2">📍</span>
                {result.label}
              </button>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
};
