import { AlertTriangle, CheckCircle2, Clock, Plus, ShieldAlert, Trash2 } from 'lucide-react';

export function PrescriptionTable({
  rows,
  onChange,
  prescriptionIntent,
  hasUnassignedStatements = false,
  isApproved = false,
}) {
  const handleCellChange = (rowId, field, value) => {
    const updated = rows.map((row) => {
      if (row.id !== rowId) return row;
      const nextRow = {
        ...row,
        [field]: value,
        entrySource:
          row.entrySource === 'CLINICIAN_ENTERED' ? 'CLINICIAN_ENTERED' : 'CLINICIAN_EDITED',
      };
      const allFilled =
        nextRow.medicine.trim() &&
        nextRow.dosage.trim() &&
        nextRow.frequency.trim() &&
        nextRow.duration.trim();
      if (allFilled) {
        nextRow.uncertain = false;
      }
      return nextRow;
    });
    onChange(updated);
  };

  const handleAddRow = () => {
    onChange([
      ...rows,
      {
        id: `rx-${Date.now()}`,
        medicine: '',
        dosage: '',
        frequency: '',
        duration: '',
        uncertain: false,
        entrySource: 'CLINICIAN_ENTERED',
        provenance: null,
      },
    ]);
  };

  const handleRemoveRow = (rowId) => {
    onChange(rows.filter((row) => row.id !== rowId));
  };

  const getStatusPill = () => {
    if (rows.length > 0) {
      if (isApproved) {
        return (
          <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
            <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
            Approved Prescription
          </span>
        );
      }
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2.5 py-0.5 text-[11px] font-semibold text-[#0F766E]">
          <Clock className="h-3 w-3" aria-hidden="true" />
          Doctor-Confirmed • Awaiting Review
        </span>
      );
    }
    if (hasUnassignedStatements) {
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-semibold text-[#D97706]">
          <ShieldAlert className="h-3 w-3" aria-hidden="true" />
          Awaiting Speaker Verification
        </span>
      );
    }
    if (prescriptionIntent === 'NO_MEDICATION_PRESCRIBED') {
      return (
        <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700">
          <CheckCircle2 className="h-3 w-3" aria-hidden="true" />
          Explicit No-Medication Decision
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full border border-slate-200 bg-slate-100 px-2.5 py-0.5 text-[11px] font-semibold text-slate-600">
        <Clock className="h-3 w-3" aria-hidden="true" />
        No Decision Documented
      </span>
    );
  };

  return (
    <div>
      <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs font-semibold uppercase tracking-wider text-slate-500">
            Prescription
          </span>
          {getStatusPill()}
        </div>
        <button
          type="button"
          onClick={handleAddRow}
          className="inline-flex cursor-pointer items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-[#0F766E] transition hover:bg-teal-50"
        >
          <Plus className="h-3.5 w-3.5" aria-hidden="true" />
          <span>Add Medicine</span>
        </button>
      </div>

      {rows.length === 0 ? (
        hasUnassignedStatements ? (
          <div className="rounded-xl border border-amber-300 bg-amber-50/70 px-4 py-4 text-left text-sm">
            <p className="font-semibold text-[#D97706]">
              Prescription awaiting speaker verification
            </p>
            <p className="mt-1 text-xs text-slate-700">
              Possible medication or treatment instructions were detected from an UNKNOWN speaker.
              Reassign speaker roles or review the unassigned clinical statements below before
              adding active prescriptions.
            </p>
          </div>
        ) : prescriptionIntent === 'NO_MEDICATION_PRESCRIBED' ? (
          <div className="rounded-xl border border-emerald-200 bg-emerald-50/60 px-4 py-4 text-center text-sm text-emerald-800">
            No medication prescribed (explicit clinician decision)
          </div>
        ) : (
          <div className="rounded-xl border border-dashed border-slate-200 bg-slate-50 px-4 py-5 text-center text-sm text-slate-500">
            No prescription decision documented yet
          </div>
        )
      ) : (
        <div className="overflow-x-auto rounded-xl border border-slate-200">
        <table className="w-full min-w-[540px] border-collapse text-left text-sm">
          <thead className="border-b border-slate-200 bg-slate-50 text-xs font-semibold text-slate-600">
            <tr>
              <th className="px-3 py-2.5">Medicine</th>
              <th className="px-3 py-2.5">Dosage</th>
              <th className="px-3 py-2.5">Frequency</th>
              <th className="px-3 py-2.5">Duration</th>
              <th className="w-10 px-2 py-2.5 text-center">
                <span className="sr-only">Actions</span>
              </th>
            </tr>
          </thead>
          <tbody className="divide-y divide-slate-100 bg-white">
            {rows.map((row) => {
              const missingDuration = !row.duration.trim();
              const isRowUncertain = row.uncertain || missingDuration;
              return (
                <tr
                  key={row.id}
                  className={isRowUncertain ? 'bg-amber-50/50' : ''}
                >
                  <td className="px-2 py-2">
                    <input
                      type="text"
                      aria-label="Medicine name"
                      value={row.medicine}
                      onChange={(e) => handleCellChange(row.id, 'medicine', e.target.value)}
                      placeholder="Medicine name"
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-[#0F766E] focus:outline-none"
                    />
                    {row.entrySource === 'CLINICIAN_ENTERED' ? (
                      <span className="mt-1 inline-flex items-center gap-1 rounded-full border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-[10px] font-medium text-indigo-700">
                        Clinician-Entered
                      </span>
                    ) : row.entrySource === 'CLINICIAN_EDITED' ? (
                      <span className="mt-1 inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-[10px] font-medium text-[#0F766E]">
                        Clinician-Edited
                        {row.provenance?.source_role ? ` • ${row.provenance.source_role}` : ''}
                      </span>
                    ) : (
                      row.provenance?.source_role && (
                        <span className="mt-1 inline-flex items-center gap-1 rounded-full border border-teal-200 bg-teal-50 px-2 py-0.5 text-[10px] font-medium text-[#0F766E]">
                          AI-Extracted • {row.provenance.source_role}
                          {row.provenance.source_segment_ids?.length > 0
                            ? ` • ${row.provenance.source_segment_ids.join(', ')}`
                            : ''}
                        </span>
                      )
                    )}
                  </td>
                  <td className="px-2 py-2">
                    <input
                      type="text"
                      aria-label="Dosage"
                      value={row.dosage}
                      onChange={(e) => handleCellChange(row.id, 'dosage', e.target.value)}
                      placeholder="e.g. 500 mg"
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-[#0F766E] focus:outline-none"
                    />
                  </td>
                  <td className="px-2 py-2">
                    <input
                      type="text"
                      aria-label="Frequency"
                      value={row.frequency}
                      onChange={(e) => handleCellChange(row.id, 'frequency', e.target.value)}
                      placeholder="e.g. Twice daily"
                      className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-sm text-slate-900 focus:border-[#0F766E] focus:outline-none"
                    />
                  </td>
                  <td className="px-2 py-2">
                    <div className="relative">
                      <input
                        type="text"
                        aria-label="Duration"
                        value={row.duration}
                        onChange={(e) => handleCellChange(row.id, 'duration', e.target.value)}
                        placeholder="Required (e.g. 5 days)"
                        className={`w-full rounded-lg border px-2.5 py-1.5 text-sm focus:outline-none ${
                          missingDuration || row.uncertain
                            ? 'border-amber-400 bg-amber-50 text-slate-900 placeholder:text-amber-700 focus:border-[#D97706]'
                            : 'border-slate-200 bg-white text-slate-900 focus:border-[#0F766E]'
                        }`}
                      />
                      {(missingDuration || row.uncertain) && (
                        <span className="mt-1 inline-flex items-center gap-1 text-[11px] font-medium text-[#D97706]">
                          <AlertTriangle className="h-3 w-3" aria-hidden="true" />
                          Verify duration
                        </span>
                      )}
                    </div>
                  </td>
                  <td className="px-2 py-2 text-center">
                    <button
                      type="button"
                      onClick={() => handleRemoveRow(row.id)}
                      title="Remove medicine row"
                      className="cursor-pointer rounded-lg p-1.5 text-slate-400 transition hover:bg-slate-100 hover:text-red-600"
                    >
                      <Trash2 className="h-4 w-4" aria-hidden="true" />
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      )}
    </div>
  );
}
