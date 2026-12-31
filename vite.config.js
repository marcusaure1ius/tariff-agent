import { copyFileSync, mkdirSync } from "node:fs";
import { join } from "node:path";

// Swagger loads no scripts, typefaces or validators from outside the radar.
export default {
  build: {
    rolldownOptions: {
      output: {
        codeSplitting: {
          groups: [
            {
              name: "react",
              test: /node_modules[\\/](?:react|react-dom|scheduler)[\\/]/,
              priority: 10,
            },
            {
              name: "controls",
              test: /node_modules[\\/](?:@alfalab[\\/]core-components-select|downshift|react-virtuoso|lucide-react)[\\/]/,
            },
          ],
        },
      },
    },
  },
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
