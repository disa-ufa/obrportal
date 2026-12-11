import { useState } from "react";
import { Link, Route, Routes, useLocation } from "react-router-dom";
import { DistantTeacherModule } from "./DistantTeacherModule";
import { createPilot0Session, isPilot0Location } from "../pilot/pilot0Session.mjs";

export default function DistantTeacherPilot0() {
  const [session] = useState(createPilot0Session);
  const location = useLocation();
  if (!isPilot0Location(import.meta.env.DEV, { ...location, hostname: window.location.hostname })) {
    return <main className="p-8"><a href="/distant-teacher">Открыть обычный режим конкурса</a></main>;
  }
  return (
    <main className="min-h-screen bg-slate-100 px-4 py-6 text-slate-900 sm:px-6">
      <div className="mx-auto max-w-7xl space-y-6">
        <header className="rounded-2xl border-2 border-amber-400 bg-amber-100 p-5 text-amber-950">
          <p className="text-lg font-black">ТЕСТОВЫЙ ПИЛОТ.</p>
          <p className="mt-2 font-semibold">Данные не отправляются в OBRPORTAL.</p>
          <p className="mt-1 font-semibold">Юридическое согласие и подача отключены.</p>
          <p className="mt-3 text-sm leading-6">PILOT-0 работает только локально. Все данные — демонстрация в памяти вкладки; после обновления страницы они исчезнут.</p>
        </header>
        <div className="flex flex-wrap items-center justify-between gap-4 rounded-2xl bg-white p-5 ring-1 ring-slate-200">
          <div><p className="text-xs font-bold uppercase tracking-widest text-blue-700">Учитель дистанционного образования · PILOT-0</p>
            <p className="mt-2 text-sm text-slate-600">Анкета → тестовый черновик → согласие → материалы → просмотр</p></div>
          <Link to="/distant-teacher/participant?demo=pilot-0" className="rounded-xl bg-blue-700 px-5 py-3 text-sm font-bold text-white hover:bg-blue-800">Заполнить тестовую анкету</Link>
        </div>
        <Routes><Route path="/distant-teacher/*" element={<DistantTeacherModule user={session.user} isAdmin={false} pilotSession={session} />} /></Routes>
      </div>
    </main>
  );
}
