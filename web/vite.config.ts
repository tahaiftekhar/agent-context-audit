import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Vite runs this file in Node, where `process` exists. Declaring the one part
// we use avoids installing Node's type definitions for a single line.
declare const process: { env: Record<string, string | undefined> };

// The browser always calls the API at a relative path (/api/...). In
// development this proxy forwards those calls to the API process, so the app
// never needs CORS and never has an API address baked into the build.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": process.env.API_PROXY_TARGET ?? "http://localhost:8000",
    },
  },
});
