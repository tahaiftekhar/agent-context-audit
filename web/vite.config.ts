import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The browser always calls the API at a relative path (/api/...). In
// development this proxy forwards those calls to the API process, so the app
// never needs CORS and never has an API address baked into the build.
export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": "http://localhost:8000",
    },
  },
});
