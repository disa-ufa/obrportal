import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { runInNewContext } from "node:vm";

// Exercise the actual synchronous logout handler with stubbed auth state setters
// and Router navigation. This is not a browser or server integration test.
const source = readFileSync(new URL("../src/hooks/useAuthFlow.js", import.meta.url), "utf8");
const match = source.match(/  function handleLogout\(\) \{[\s\S]*?^  \}/m);
assert.ok(match, "logout handler missing");
const resets = ["clearToken", "setUser", "setRbac", "setAdminData", "setAdminDataLoadedAt", "setCurrentPage", "setError", "setAuthLoading", "setAdminLoading", "setInitializingAuth", "clearAllSelections"];
for (const [pathname, expected] of [
  ["/distant-teacher/participant", true],
  ["/distant-teacher/expert", true],
  ["/distant-teacher/committee", true],
  ["/distant-teacher/settings", true],
  ["/distant-teacher", true],
  ["/distant-teacher/", true],
  ["/account", false],
  ["/admin/dashboard", false],
  ["/organization", false],
  ["/distant-teacher-other", false],
]) {
  test(`logout from ${pathname}`, () => {
    const calls = [];
    const empty = {};
    const context = {location:{pathname,search:"?returnTo=https://invalid.example",hash:"#test"}, EMPTY_ADMIN_DATA:empty};
    for (const name of [...resets, "navigate"]) context[name] = (...args) => calls.push([name, ...args]);
    runInNewContext(match[0]+"\nhandleLogout();", context, {timeout:1000});
    assert.deepEqual(calls.map(c=>c[0]), expected ? [...resets,"navigate"] : resets);
    assert.equal(calls.find(c=>c[0]==="setUser")[1], null);
    assert.equal(calls.find(c=>c[0]==="setRbac")[1], null);
    assert.equal(calls.find(c=>c[0]==="setAdminData")[1], empty);
    assert.equal(calls.find(c=>c[0]==="setCurrentPage")[1], expected ? "distant-teacher" : "dashboard");
    if (expected) {
      assert.equal(calls.at(-1)[1], "/distant-teacher");
      assert.equal(calls.at(-1)[2].replace,true);
    }
  });
}
