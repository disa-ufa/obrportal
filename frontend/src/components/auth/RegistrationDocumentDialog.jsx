import { useEffect, useRef } from "react";
import { createPortal } from "react-dom";

export function RegistrationDocumentDialog({ revision, onClose }) {
  const dialogRef = useRef(null);
  const identity = revision?.identity || "";

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!identity || !dialog) return;
    const previousFocus = document.activeElement;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    dialog.showModal();
    return () => {
      if (dialog.open) dialog.close();
      document.body.style.overflow = previousOverflow;
      if (previousFocus?.isConnected) previousFocus.focus();
    };
  }, [identity]);

  if (!revision) return null;
  return createPortal(
    <dialog
      ref={dialogRef}
      aria-labelledby="registration-document-title"
      onCancel={event => { event.preventDefault(); onClose(); }}
      className="fixed inset-0 m-auto max-h-[90dvh] w-[calc(100%_-_2rem)] max-w-3xl overflow-hidden rounded-2xl border-0 p-0 text-slate-900 shadow-xl backdrop:bg-slate-950/50"
    >
      <div className="flex max-h-[90dvh] flex-col">
        <header className="flex shrink-0 items-start justify-between gap-4 border-b border-slate-200 p-4 sm:p-6">
          <div className="min-w-0">
            <h2 id="registration-document-title" className="break-words text-base font-bold sm:text-lg">{revision.title}</h2>
            {revision.testOnly && <p className="mt-2 text-sm font-semibold text-amber-800">Рабочая тестовая редакция. Не утверждена.</p>}
            {revision.sourceFiles?.length > 0 && <div className="mt-2 flex flex-wrap gap-3">{revision.sourceFiles.map(([file, label]) => <a key={file} download href={`/registration-documents/reg3c/${file}`} className="text-xs text-blue-700 underline">{label}</a>)}</div>}
            {revision.version && <p className="mt-1 text-sm text-slate-600">Версия: {revision.version}</p>}
          </div>
          <button type="button" autoFocus onClick={onClose} aria-label="Закрыть документ" className="shrink-0 rounded-lg border border-slate-300 px-3 py-2 text-sm font-medium hover:bg-slate-50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-blue-600">Закрыть</button>
        </header>
        <div tabIndex={0} aria-label="Полный текст документа" className="min-h-0 overflow-y-auto overscroll-contain whitespace-pre-wrap p-4 text-sm leading-7 [overflow-wrap:anywhere] sm:p-6">{revision.text}</div>
      </div>
    </dialog>,
    document.body,
  );
}
