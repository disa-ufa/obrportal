import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

const root = fileURLToPath(new URL("../", import.meta.url));
test("contest login destination is consistent and does not confer permissions", async () => {
  const server = await createServer({
    root, configFile: false, appType: "custom",
    cacheDir: process.env.OBR_LOGIN_TEST_CACHE,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  try {
    const api = await server.ssrLoadModule("/src/utils/competitionAuthIntent.js");
    const user = (...roles) => ({ roles: roles.map(code => ({ code })) });
    const cases = [
      [user(), "/distant-teacher/participant"],
      [user("learner"), "/distant-teacher/participant"],
      [user("competition_participant"), "/distant-teacher/participant"],
      [user("competition_expert"), "/distant-teacher/expert"],
      [user("competition_committee"), "/distant-teacher/committee"],
      [user("admin"), "/distant-teacher"],
      [user("admin", "competition_committee"), "/distant-teacher/committee"],
      [user("competition_expert", "competition_participant"), "/distant-teacher/expert"],
      [user("org_rep"), "/distant-teacher/participant"],
    ];
    for (const [account, expected] of cases) assert.equal(api.competitionCabinetAfterLogin(account), expected);
    // Existing legacy query helper is not broadened to accept arbitrary targets.
    assert.equal(api.contestDestinationAfterLogin(user("learner"), "?source=distant-teacher&returnTo=https://invalid.example"), null);
    const hook = readFileSync(new URL("../src/hooks/useAuthFlow.js", import.meta.url), "utf8");
    const routes = readFileSync(new URL("../src/routes/PublicRoutes.jsx", import.meta.url), "utf8");
    assert.equal(hook.split("navigate(competitionCabinetAfterLogin(currentUser), { replace: true });").length - 1, 2);
    assert.ok(routes.includes("<Navigate to={competitionCabinetAfterLogin(user)} replace />"));
    assert.ok(hook.includes("navigate(getPostAuthPublicPath(currentUser), { replace: true });"));
    assert.ok(hook.includes("navigate(adminPostLoginDestination(location.state?.from), { replace: true });"));
  } finally { await server.close(); }
});
