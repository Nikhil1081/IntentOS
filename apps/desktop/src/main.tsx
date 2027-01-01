import "@fontsource-variable/familjen-grotesk";
import "@fontsource/atkinson-hyperlegible-next/400.css";
import "@fontsource/atkinson-hyperlegible-next/700.css";
import "./styles.css";
import { QueryClientProvider } from "@tanstack/react-query";
import { MotionConfig } from "motion/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { App } from "./App";
import { connect } from "./lib/api";
import { client, StoreProvider } from "./lib/store";

const root = createRoot(document.getElementById("root") as HTMLElement);
connect().then(
  () => root.render(
    <StrictMode>
      <QueryClientProvider client={client}>
        <MotionConfig reducedMotion="user"><StoreProvider><App /></StoreProvider></MotionConfig>
      </QueryClientProvider>
    </StrictMode>),
  (e) => root.render(
    <main className="mx-auto max-w-xl p-10">
      <h1 className="font-display text-2xl">The IntentOS engine did not start</h1>
      <p className="mt-2 text-muted">{String(e)}</p>
      <p className="mt-2 text-muted">Close IntentOS and open it again. If this keeps happening, check that security software has not blocked intentos-backend.</p>
    </main>),
);
