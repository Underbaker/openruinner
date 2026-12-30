import { createFileRoute } from "@tanstack/react-router";

import { ParcoursApp } from "@/components/ParcoursApp";

export const Route = createFileRoute("/")({
  component: ParcoursApp,
});
