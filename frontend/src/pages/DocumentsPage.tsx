import { FileText } from "lucide-react";

export function DocumentsPage() {
  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Documents & Knowledge Base</h1>
        <p className="text-sm text-slate-500">
          Organizational and store operational documents (PDF and DOCX).
        </p>
      </div>

      <div className="rounded-xl border border-dashed border-slate-300 bg-white p-10 text-center">
        <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
          <FileText className="h-6 w-6" />
        </div>
        <h2 className="mt-4 text-base font-semibold text-slate-900">Coming Soon — Feature 008</h2>
        <p className="mx-auto mt-2 max-w-lg text-sm text-slate-600">
          Document upload, PDF/DOCX text extraction, indexing, and scope-filtered RAG retrieval will
          be enabled in Feature 008 (RAG & Document Knowledge).
        </p>
      </div>
    </div>
  );
}

