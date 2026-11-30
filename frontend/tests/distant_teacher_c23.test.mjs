import test from "node:test";
import assert from "node:assert/strict";
import { readFileSync } from "node:fs";

const read = (path) =>
  readFileSync(new URL(path, import.meta.url), "utf8");

const moduleSource = read("../src/pages/DistantTeacherModule.jsx");
const routesSource = read("../src/routes/PublicRoutes.jsx");
const mapSource = read("../src/utils/publicRoutes.js");
const landingSource = read("../src/pages/DistantTeacherPage.jsx");

test("all competition navigation entries exist", () => {
  for (const path of [
    "/distant-teacher",
    "/distant-teacher/rules",
    "/distant-teacher/participant",
    "/distant-teacher/expert",
    "/distant-teacher/committee",
  ]) {
    assert.ok(moduleSource.includes(path), path);
  }
});

test("public router includes competition module", () => {
  assert.ok(routesSource.includes('path="/distant-teacher/*"'));
  assert.match(routesSource, /<DistantTeacherModule\s+user=\{user\}/);
  assert.match(routesSource, /initializingAuth=\{initializingAuth\}/);
  assert.doesNotMatch(routesSource, /pilotSession=|COMPETITION_CABINET_ENABLED\s*=\s*true/);
});

test("competition routes retain active navigation", () => {
  assert.ok(
    mapSource.includes('pathname.startsWith("/distant-teacher/")')
  );
  assert.ok(mapSource.includes('"distant-teacher": "/distant-teacher"'));
  assert.ok(mapSource.includes('return "distant-teacher"'));
  assert.ok(mapSource.includes('pathname: "/distant-teacher/participant", expectedPage: "distant-teacher"'));
});

test("landing brand illustration remains connected", () => {
  assert.match(landingSource, /function HeroIllustration\(/);
  assert.match(landingSource, /data-brand-mark="true"/);
  assert.match(landingSource, /<HeroIllustration\s*\/>/);
  assert.match(landingSource, /<svg[^>]+role="img"[^>]+aria-label=/);
});

test("participant authorization condition is present", () => {
  assert.ok(moduleSource.includes("if (!user)"));
  const link = moduleSource.match(/to="(\/login\?[^"]+)"/);
  assert.ok(link);
  const url = new URL(link[1], "https://synthetic.invalid");
  assert.equal(url.pathname, "/login");
  assert.equal(url.searchParams.get("source"), "distant-teacher");
  assert.equal(url.searchParams.get("returnTo"), "/distant-teacher/participant");
});

test("expert role restriction is present", () => {
  assert.ok(
    moduleSource.includes('userHasRole(user, "competition_expert")')
  );
});

test("committee preview uses administrator condition", () => {
  assert.ok(moduleSource.includes("isAdmin ?"));
});

test("previous learner integration is retained", () => {
  assert.ok(
    routesSource.includes("<LearnerCoursePage accountUser={user} />")
  );
});
