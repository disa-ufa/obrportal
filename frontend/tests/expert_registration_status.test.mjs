import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { MemoryRouter } from "react-router-dom";
import { createServer } from "vite";
import { fileURLToPath } from "node:url";

// Render actual component with a synthetic server-state value, no real HTTP.
test("expert status card distinguishes pending, rejected, revoked and unknown", async () => {
  const server = await createServer({
    root: fileURLToPath(new URL("../", import.meta.url)),
    configFile: false, appType: "custom", cacheDir: process.env.OBR_EXPERT_TEST_CACHE,
    server: { middlewareMode: true, hmr: false, watch: null },
    optimizeDeps: { noDiscovery: true, include: [] },
  });
  try {
    const { ExpertRegistrationStatus } = await server.ssrLoadModule("/src/pages/ExpertRegistrationStatus.jsx");
    const { registrationMembershipMessage } = await server.ssrLoadModule("/src/utils/competitionRegistrationFlow.js");
    const cases = [
      ["pending", "На рассмотрении", "Заявка отправлена в оргкомитет"],
      ["rejected", "Отклонена", "Заявка не одобрена"],
      ["revoked", "Полномочия отозваны", "Доступ эксперта отозван"],
      ["approved", "Одобрена", "Доступ пока не подтверждён"],
      [undefined, "Статус уточняется", "Состояние регистрации"],
    ];
    for (const [state, label, title] of cases) {
      const html = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(ExpertRegistrationStatus, {
        state, user: { full_name: "Тест Эксперт" }, messageForState: registrationMembershipMessage, reload: () => {},
      })));
      for (const value of [label, title, "Тест Эксперт", registrationMembershipMessage(state), "Обновить статус", "Этапы регистрации", 'href="/distant-teacher"']) assert.ok(html.includes(value), value);
      assert.ok(!html.includes("Состояние регистрационной заявки"));
      assert.ok(!html.includes("На сайт конкурса"));
      assert.ok(!html.includes('href="/distant-teacher/register"'));
      assert.equal((html.match(/<button\b/g) || []).length, 1);
      assert.equal((html.match(/href="\/distant-teacher"/g) || []).length, 1);
      assert.equal(html.includes('aria-current="step"'), state === "pending");
      assert.equal(html.includes("Сейчас ничего дополнительно отправлять не нужно"), state === "pending");
      assert.ok(!html.includes('href="/distant-teacher/expert"'));
      if (state === "rejected" || state === "revoked") assert.ok(html.includes("обратитесь в оргкомитет"));
    }
  } finally { await server.close(); }
});
