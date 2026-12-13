import { useState } from 'react';
import { Check, ClipboardList, Quote, Save } from 'lucide-react';
import { VitalsPanel } from './VitalsPanel';
import { PrescriptionTable } from './PrescriptionTable';

export function ClinicalNoteCard({
  clinicalNote,
  sourceEvidence = [],
  clinicalContext = {},
  onUpdateClinicalNote,
}) {
  const [savedNotice, setSavedNotice] = useState(false);

  const handleFieldChange = (field, value) => {
    setSavedNotice(false);
    onUpdateClinicalNote({
      ...clinicalNote,
      [field]: value,
    });
  };

  const handleSave = () => {
    setSavedNotice(true);
    window.setTimeout(() => setSavedNotice(false), 2500);
  };

  return (
    <section
      aria-labelledby="soap-card-heading"
      className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-4">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-teal-50 text-[#0F766E]">
            <ClipboardList className="h-5 w-5" aria-hidden="true" />
          </div>
          <div>
            <h2 id="soap-card-heading" className="text-lg font-semibold text-slate-900">
              Clinician SOAP Note
            </h2>
            <p className="text-xs text-slate-500">
              Review and edit clinical fields before patient approval
            </p>
          </div>
        </div>

        <button
          type="button"
          onClick={handleSave}
          className={`inline-flex cursor-pointer items-center gap-1.5 rounded-xl border px-3.5 py-2 text-xs font-semibold transition ${
            savedNotice
              ? 'border-emerald-200 bg-emerald-50 text-emerald-700'
              : 'border-slate-200 bg-slate-50 text-slate-700 hover:border-[#0F766E] hover:text-[#0F766E]'
          }`}
        >
          {savedNotice ? (
            <>
              <Check className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Changes Saved</span>
            </>
          ) : (
            <>
              <Save className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Save Note</span>
            </>
          )}
        </button>
      </div>

      <div className="mt-5 space-y-5">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
          <div className="sm:col-span-2">
            <div className="flex items-center justify-between gap-2">
              <label htmlFor="chief-complaint" className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
                Chief Complaint
              </label>
              {clinicalContext.fieldProvenance?.chief_complaint?.source_role && (
                <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                  {clinicalContext.fieldProvenance.chief_complaint.source_role}
                </span>
              )}
            </div>
            <input
              id="chief-complaint"
              type="text"
              value={clinicalNote.chiefComplaint}
              onChange={(e) => handleFieldChange('chiefComplaint', e.target.value)}
              placeholder="Enter chief complaint"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="symptom-duration" className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
              Symptom Duration
            </label>
            <input
              id="symptom-duration"
              type="text"
              value={clinicalNote.symptomDuration}
              onChange={(e) => handleFieldChange('symptomDuration', e.target.value)}
              placeholder="e.g. 2 days"
              className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
            />
          </div>
        </div>

        <VitalsPanel
          vitals={clinicalNote.vitals}
          onChange={(updatedVitals) => handleFieldChange('vitals', updatedVitals)}
        />

        <div>
          <div className="flex items-center justify-between gap-2">
            <label htmlFor="clinical-assessment" className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
              Clinical Assessment
            </label>
            {clinicalContext.fieldProvenance?.clinical_assessment?.source_role && (
              <span className="rounded-full border border-slate-200 bg-slate-100 px-2 py-0.5 text-[10px] font-medium text-slate-600">
                {clinicalContext.fieldProvenance.clinical_assessment.source_role}
              </span>
            )}
          </div>
          <textarea
            id="clinical-assessment"
            rows={2}
            value={clinicalNote.assessment}
            onChange={(e) => handleFieldChange('assessment', e.target.value)}
            placeholder="Provisional clinical assessment"
            className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2.5 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
          />
        </div>

        <PrescriptionTable
          rows={clinicalNote.prescription}
          onChange={(updatedRows) => handleFieldChange('prescription', updatedRows)}
          prescriptionIntent={clinicalContext.prescriptionIntent}
          hasUnassignedStatements={Boolean(clinicalContext.unassignedClinicalFlags?.length)}
          isApproved={Boolean(clinicalContext.isApproved)}
        />

        {(clinicalNote.followUpInstructions !== undefined ||
          clinicalNote.dietLifestyleInstructions !== undefined) && (
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="follow-up-instructions"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
              >
                Follow-Up Instructions
              </label>
              <textarea
                id="follow-up-instructions"
                rows={2}
                value={clinicalNote.followUpInstructions || ''}
                onChange={(e) => handleFieldChange('followUpInstructions', e.target.value)}
                placeholder="Clinician follow-up plan"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
            <div>
              <label
                htmlFor="diet-lifestyle-instructions"
                className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
              >
                Diet &amp; Lifestyle Instructions
              </label>
              <textarea
                id="diet-lifestyle-instructions"
                rows={2}
                value={clinicalNote.dietLifestyleInstructions || ''}
                onChange={(e) =>
                  handleFieldChange('dietLifestyleInstructions', e.target.value)
                }
                placeholder="Diet and lifestyle guidance"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3.5 py-2 text-sm text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
              />
            </div>
          </div>
        )}

        {(clinicalContext.historicalMedications?.length > 0 ||
          clinicalContext.allergies?.length > 0 ||
          clinicalContext.medicalHistory?.length > 0 ||
          clinicalContext.caregiverContext?.length > 0 ||
          clinicalContext.unassignedClinicalFlags?.length > 0) && (
          <div className="space-y-2.5 rounded-xl border border-slate-200 bg-slate-50 p-3.5 text-xs">
            {clinicalContext.allergies?.length > 0 && (
              <div>
                <span className="font-semibold uppercase tracking-wider text-rose-700">
                  Reported Allergies
                </span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {clinicalContext.allergies.map((a, idx) => (
                    <li key={idx}>{a}</li>
                  ))}
                </ul>
              </div>
            )}
            {clinicalContext.medicalHistory?.length > 0 && (
              <div>
                <span className="font-semibold uppercase tracking-wider text-slate-700">
                  Patient-Reported Medical History
                </span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {clinicalContext.medicalHistory.map((h, idx) => (
                    <li key={idx}>{h}</li>
                  ))}
                </ul>
              </div>
            )}
            {clinicalContext.historicalMedications?.length > 0 && (
              <div>
                <span className="font-semibold uppercase tracking-wider text-sky-800">
                  Patient-Mentioned / Historical Medications (Not Active Rx)
                </span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {clinicalContext.historicalMedications.map((m, idx) => (
                    <li key={idx}>{m}</li>
                  ))}
                </ul>
              </div>
            )}
            {clinicalContext.caregiverContext?.length > 0 && (
              <div>
                <span className="font-semibold uppercase tracking-wider text-violet-800">
                  Caregiver-Reported Context
                </span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-slate-700">
                  {clinicalContext.caregiverContext.map((c, idx) => (
                    <li key={idx}>{c}</li>
                  ))}
                </ul>
              </div>
            )}
            {clinicalContext.unassignedClinicalFlags?.length > 0 && (
              <div>
                <span className="font-semibold uppercase tracking-wider text-[#D97706]">
                  Unassigned (UNKNOWN) Clinical Statements — Review Required
                </span>
                <ul className="mt-1 list-disc space-y-0.5 pl-4 text-[#D97706]">
                  {clinicalContext.unassignedClinicalFlags.map((u, idx) => (
                    <li key={idx}>{u}</li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        )}

        {sourceEvidence.length > 0 && (
          <div className="rounded-xl border border-slate-200 bg-slate-50 p-3.5">
            <div className="mb-1.5 flex items-center gap-1.5 text-xs font-semibold uppercase tracking-wider text-slate-500">
              <Quote className="h-3.5 w-3.5 text-[#0F766E]" aria-hidden="true" />
              <span>Extraction Provenance</span>
            </div>
            <ul className="list-disc space-y-1 pl-4 text-xs text-slate-600">
              {sourceEvidence.map((item, idx) => (
                <li key={idx}>{item}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
    </section>
  );
}
