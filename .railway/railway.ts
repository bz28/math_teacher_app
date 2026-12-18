// Railway deploy settings for the API service (Infrastructure as Code,
// replacing the deprecated railway.toml).
//
// Railway does NOT read this file on deploy. It is applied to the service's
// settings by the CLI, and those settings are what every deploy uses:
//   cd .railway && npm ci
//   npx railway config plan     # preview, changes nothing
//   npx railway config apply    # write the settings
// Edit here, plan, apply, then merge, so the file and Railway stay in sync.
//
// A named partial: this file owns only the math_teacher_app service. The
// Postgres database, its volume, and the photo bucket are not declared here
// and are left alone by plan/apply. Don't remove the partial export: without
// it, plan/apply would delete every resource this file doesn't declare,
// starting with the Postgres database and its volume.
//
// Dashboard edits to the settings below are reverted by the next apply, and a
// setting deleted from this file is cleared on Railway: change them here.
import { defineRailway, github, project, service } from "railway/iac";

export const partial = "math_teacher_app";

export default defineRailway(() => {
  const api = service("math_teacher_app", {
    // checkSuites: Railway waits for GitHub CI to pass before deploying.
    source: github("bz28/math_teacher_app", { checkSuites: true }),
    build: { builder: "RAILPACK", buildEnvironment: "V3" },
    deploy: {
      // `exec` so uvicorn replaces the shell and receives Railway's SIGTERM
      // itself (graceful shutdown runs).
      startCommand:
        'pip install -e "." && python -m alembic upgrade head && exec python -m uvicorn api.main:app --host 0.0.0.0 --port $PORT',

      // Railway sends traffic to a new deployment only once this answers 200,
      // and keeps the old one serving until then. Without it, traffic moved
      // while the new container was still installing and migrating, and every
      // deploy was a stretch of 502s. /v1/health also runs `SELECT 1`, so a
      // deployment that can't reach the database never takes traffic. The
      // timeout covers the install + migrations in the start command.
      // The old deployment keeps serving while the new one migrates, so a
      // migration must work with the code before it (expand, then contract).
      healthcheckPath: "/v1/health",
      healthcheckTimeout: 300,

      // Time between SIGTERM and SIGKILL for the old deployment, so uvicorn can
      // finish in-flight requests and run lifespan shutdown (which waits up to
      // 30s for streamed integrity turns, #994). Detached asyncio tasks that are
      // still running when shutdown completes are cancelled, as before.
      drainingSeconds: 45,

      restartPolicyType: "ON_FAILURE",
      restartPolicyMaxRetries: 10,
    },
    replicas: { "us-east4-eqdc4a": 1 },
    networking: { privateNetworkEndpoint: "mathteacherapp" },
  });
  return project("intelligent-inspiration", {
    resources: [api],
    // Variables stay dashboard-only, as they were with railway.toml: plan and
    // apply never read, write, or delete them. Needs Railway CLI 5.90+ (older
    // CLIs ignore this and plan to delete every variable), so run the CLI
    // pinned in .railway/package.json: `npx railway ...` from .railway/.
    variables: { managed: false },
  });
});
