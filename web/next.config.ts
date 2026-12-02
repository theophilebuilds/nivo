import fs from "node:fs";
import path from "node:path";
import type { NextConfig } from "next";

// Turbopack only compiles files under its root. In a git worktree whose node_modules is a symlink to another
// checkout's, the root must contain both; in a normal checkout this is the project folder itself (no change).
function turbopackRoot(): string {
  const here = process.cwd();
  let real = here;
  try {
    real = path.dirname(fs.realpathSync(path.join(here, "node_modules")));
  } catch {
    return here;
  }
  let a = here;
  while (!(real + path.sep).startsWith(a + path.sep) && path.dirname(a) !== a) a = path.dirname(a);
  return a;
}

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  devIndicators: false,
  turbopack: {
    root: turbopackRoot(),
    rules: {
      "*.css": {
        loaders: ["@tailwindcss/turbopack"],
        as: "*.css",
      },
    },
  },
};

export default nextConfig;
