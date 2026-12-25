import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { Recover, reloadOnNewRelease } from "./components/Recover";
import "./index.css";

reloadOnNewRelease();
const queries = new QueryClient({ defaultOptions: { queries: { retry: 1, staleTime: 10_000, refetchOnWindowFocus: false } } });
createRoot(document.getElementById("root")!).render(
  <StrictMode><QueryClientProvider client={queries}><Recover><App /></Recover></QueryClientProvider></StrictMode>);
