import test from "node:test";
import assert from "node:assert/strict";
import { fileURLToPath } from "node:url";
import { createServer } from "vite";

test("competition auth intent is navigation only and rejects open redirects", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false, appType: "custom",
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  try {
    const api = await server.ssrLoadModule("/src/utils/competitionAuthIntent.js");
    const { userHasRole } = await server.ssrLoadModule("/src/utils/adminState.js");
    const valid = api.competitionAuthQuery();
    assert.equal(api.isCompetitionAuthIntent(valid), true);
    for (const value of [
      "", "?source=distant-teacher", "?source=other&returnTo=/distant-teacher/participant",
      "?source=distant-teacher&returnTo=https://synthetic.invalid",
      "?source=distant-teacher&returnTo=//synthetic.invalid",
      valid + "&source=distant-teacher", valid + "&returnTo=/distant-teacher/participant",
    ]) {
      assert.equal(api.isCompetitionAuthIntent(value), false, value);
      assert.equal(api.authPathWithContext("login", value), "/login");
      assert.equal(api.contestDestinationAfterLogin({}, value), null);
    }
    assert.equal(api.authPathWithContext("register", valid), "/register" + valid);
    assert.throws(() => api.authPathWithContext("admin", valid), /Unsupported auth page/);
    const userWithRole = code => ({ roles: [{ code, name: code, organization_id: null }] });
    for (const role of ["admin", "competition_expert", "org_rep", "ministry_admin"]) {
      const user = userWithRole(role);
      assert.equal(userHasRole(user, role), true, "fixture must represent a real role");
      assert.equal(api.contestDestinationAfterLogin(user, valid),
        role === "competition_expert" ? "/distant-teacher/expert" : null);
    }
    const learner = userWithRole("learner");
    assert.equal(userHasRole(learner, "learner"), true, "fixture must represent a learner");
    assert.equal(userHasRole(learner, "admin"), false);
    assert.equal(api.contestDestinationAfterLogin(learner, valid),
      "/distant-teacher/participant");
    const items = new Map();
    const storage = {
      setItem: (k, v) => items.set(k, v),
      getItem: k => items.get(k),
      removeItem: k => items.delete(k),
    };
    api.rememberCompetitionSignupIntent("?source=other", storage);
    assert.equal(items.size, 0);
    api.rememberCompetitionSignupIntent(valid, storage);
    assert.equal(items.size, 1);
    const [key, value] = [...items][0];
    const saved = JSON.parse(value);
    assert.deepEqual(Object.keys(saved).sort(), ["expiresAt", "source"]);
    assert.equal(api.pendingCompetitionSignupQuery(storage), valid);
    storage.setItem(key, JSON.stringify({...saved, expiresAt: Date.now()-1}));
    assert.equal(api.pendingCompetitionSignupQuery(storage), "");
    storage.setItem(key, "{invalid");
    assert.equal(api.pendingCompetitionSignupQuery(storage), "");
    api.clearCompetitionSignupIntent(storage);
    assert.equal(items.size, 0);
  } finally {
    await server.close();
  }
});
