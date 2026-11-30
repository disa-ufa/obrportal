import test from "node:test";
import assert from "node:assert/strict";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { createServer } from "vite";
import react from "@vitejs/plugin-react";

const server = await createServer({
  configFile: false,
  plugins: [react()],
  server: { middlewareMode: true, hmr: false },
  appType: "custom",
  optimizeDeps: { noDiscovery: true },
});

test.after(() => server.close());

const { KnowledgeProtocolOverview } = await server.ssrLoadModule(
  "/src/components/admin/KnowledgeProtocolOverview.jsx"
);

const base = {
  id: "synthetic-protocol",
  protocol_number: "TEST-001",
  protocol_date: "2026-11-19",
  participant_count: 1,
  participants: [
    {
      enrollment_id: "synthetic-enrollment",
      knowledge_check_date: "2026-11-19",
      knowledge_check_result: "satisfactory",
    },
  ],
};

function render(protocol) {
  return renderToStaticMarkup(
    createElement(KnowledgeProtocolOverview, {
      protocol,
      canWrite: true,
      onStep: () => {},
    })
  );
}

test("signed protocol shows next steps and existing navigation", () => {
  const html = render({ ...base, status: "recorded", is_signed: true });

  assert.match(html, /m4r6-mintrud-next-steps/);
  assert.match(html, /Продолжить оформление в Минтруде/);
  assert.match(html, /Проверить перенос из протокола/);
  assert.match(html, /Проверить рассчитанную применимость/);
  assert.match(html, /отдельно/);
  assert.match(html, /href="\/admin\/registries"/);
});

test("recorded unsigned protocol does not show the next-step block", () => {
  const html = render({ ...base, status: "recorded", is_signed: false });

  assert.doesNotMatch(html, /m4r6-mintrud-next-steps/);
  assert.match(html, /Ожидает подписания/);
});

test("draft cannot impersonate a signed protocol", () => {
  const html = render({ ...base, status: "draft", is_signed: true });

  assert.doesNotMatch(html, /m4r6-mintrud-next-steps/);
});

test("unknown protocol state remains fail-closed", () => {
  const html = render({ ...base, status: "unknown", is_signed: true });

  assert.doesNotMatch(html, /m4r6-mintrud-next-steps/);
  assert.match(html, /Состояние требует проверки/);
});

test("next-step block contains no signing or export form", () => {
  const html = render({ ...base, status: "recorded", is_signed: true });

  assert.match(html, /не создаёт XML/);
  assert.doesNotMatch(html, /<form|type="submit"|type="checkbox"/);
  assert.doesNotMatch(html, /Подтвердить бумажный оригинал/);
});