import MintrudBatchHistory from "../components/admin/registries/MintrudBatchHistory";
import { useEffect, useRef, useState } from "react";
import { captureAuthSession } from "../api/client";
import FrdoRegistryWorkspace from "./FrdoRegistryWorkspace";
import { MainMintrudRegistriesPage } from "./MainMintrudRegistriesPage";
import { RegistryNavigation } from "../components/admin/registries/RegistryWorkspace";
import SelectedRegistryBatch from "../components/admin/registries/SelectedRegistryBatch";

function locationState() {
  const query = new URLSearchParams(window.location.search);
  return { registry: query.get("registry") === "mintrud" ? "mintrud" : "frdo", view: query.get("registryView") || "overview", batch: query.get("batchId") || "" };
}
function RegistrySession() {
  const [route, setRoute] = useState(locationState);
  const routes = useRef({});
  useEffect(() => {
    const sync = () => { const next = locationState(); routes.current[next.registry] = window.location.href; setRoute(next); };
    window.addEventListener("popstate", sync);
    window.addEventListener("obrportal-registry-navigation", sync);
    return () => { window.removeEventListener("popstate", sync); window.removeEventListener("obrportal-registry-navigation", sync); };
  }, []);
  function navigate(registry, view, batch = "") {
    routes.current[route.registry] = window.location.href;
    const url = new URL(registry !== route.registry && view == null && routes.current[registry] || window.location.href);
    view ??= registry !== route.registry && routes.current[registry] ? url.searchParams.get("registryView") || "work" : "work";
    if (registry !== route.registry && routes.current[registry] && !batch) batch = url.searchParams.get("batchId") || "";
    url.searchParams.set("registry", registry);
    url.searchParams.set("registryView", view);
    url.searchParams.delete("batchId");
    if (batch) url.searchParams.set("batchId", batch);
    window.history.pushState({}, "", url);
    window.dispatchEvent(new Event("obrportal-registry-navigation"));
  }
  return <>
    {/* Kept mounted across registry/view switches: one creation owner and one submission fence. */}
    <div hidden={route.registry !== "frdo"}><FrdoRegistryWorkspace active={route.registry === "frdo"} onMintrud={() => navigate("mintrud")} /></div>
    <section hidden={route.registry !== "mintrud"}>
      <RegistryNavigation registry="mintrud" view={route.view} onNavigate={key => key === "frdo" ? navigate("frdo") : navigate("mintrud", ["overview", "batches"].includes(key) ? key : "work")} />
      {route.registry === "mintrud" && route.view === "batches" ? <>
        <h2 className="text-lg font-bold">Партии и отправки · Минтруд</h2>
        <div role="group" aria-label="Реестр партий"><button onClick={() => navigate("frdo", "batches")}>ФРДО · XLSX</button><button onClick={() => navigate("mintrud", "batches")}>Минтруд · XML v1.0.9</button></div>
        <p>Режим просмотра партии не предоставляет право экспорта. Рабочие действия доступны в разделе Минтруд.</p>
        <MintrudBatchHistory onSelect={id => navigate("mintrud", "batches", id)} />
        {route.batch && <SelectedRegistryBatch key={`mintrud:${route.batch}`} registry="mintrud" id={route.batch} onClose={() => navigate("mintrud", "batches")} />}
      </> : null}
      <div hidden={route.view === "batches"}><MainMintrudRegistriesPage active={route.registry === "mintrud"} onFrdo={() => navigate("frdo")} /></div>
    </section>
  </>;
}
export function AdminRegistriesPage() {
  const [session, setSession] = useState(captureAuthSession);
  useEffect(() => {
    const sync = () => setSession(captureAuthSession());
    window.addEventListener("obrportal-auth-change", sync);
    window.addEventListener("storage", sync);
    return () => { window.removeEventListener("obrportal-auth-change", sync); window.removeEventListener("storage", sync); };
  }, []);
  return <RegistrySession key={session.generation} />;
}
