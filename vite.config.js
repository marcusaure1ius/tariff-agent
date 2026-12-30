import { copyFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

// Swagger loads no scripts, typefaces or validators from outside the radar.
export default {
  server: {
    proxy: { "/api": "http://127.0.0.1:8731", "/v1": "http://127.0.0.1:8731" },
  },
  plugins: [
    {
      name: "local-swagger",
      apply: "build",
      writeBundle({ dir }) {
        const target = join(dir, "swagger");
        mkdirSync(target, { recursive: true });
        for (const name of [
          "swagger-ui-bundle.js",
          "swagger-ui.css",
          "swagger-ui-bundle.js.LICENSE.txt",
          "LICENSE",
          "NOTICE",
        ]) {
          copyFileSync(
            join("node_modules", "swagger-ui-dist", name),
            join(target, name),
          );
        }
      },
    },
  ],
};
