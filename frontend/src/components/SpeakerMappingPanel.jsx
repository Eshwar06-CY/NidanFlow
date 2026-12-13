import { useMemo, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  ArrowRight,
  CheckCircle2,
  Loader2,
  ShieldCheck,
  UserCheck,
  Users,
} from 'lucide-react';

const ROLE_OPTIONS = [
  { value: 'UNKNOWN', label: 'UNKNOWN (Unassigned)' },
  { value: 'DOCTOR', label: 'DOCTOR (Clinician)' },
  { value: 'PATIENT', label: 'PATIENT (Primary)' },
  { value: 'ATTENDANT', label: 'ATTENDANT (Family / Companion)' },
  { value: 'CAREGIVER', label: 'CAREGIVER (Legacy / Optional)' },
];

const ROLE_BADGE_STYLES = {
  DOCTOR: 'border-teal-200 bg-teal-50 text-[#0F766E]',
  PATIENT: 'border-sky-200 bg-sky-50 text-sky-800',
  ATTENDANT: 'border-indigo-200 bg-indigo-50 text-indigo-800',
  CAREGIVER: 'border-violet-200 bg-violet-50 text-violet-800',
  UNKNOWN: 'border-amber-200 bg-amber-50 text-[#D97706]',
};

function detectOverlappingSegmentIds(segments) {
  const timed = segments
    .map((seg, idx) => ({
      id: seg.segment_id || `seg-${idx + 1}`,
      speakerId: seg.speaker_id ? String(seg.speaker_id).trim() : null,
      start: seg.start_time,
      end: seg.end_time,
    }))
    .filter((item) => typeof item.start === 'number' && typeof item.end === 'number' && item.end > item.start);

  const overlapping = new Set();
  for (let i = 0; i < timed.length; i += 1) {
    for (let j = i + 1; j < timed.length; j += 1) {
      const a = timed[i];
      const b = timed[j];
      if (a.start < b.end && b.start < a.end) {
        if (!a.speakerId || !b.speakerId || a.speakerId !== b.speakerId || a.speakerId.toUpperCase() === 'UNKNOWN') {
          overlapping.add(a.id);
          overlapping.add(b.id);
        }
      }
    }
  }
  return overlapping;
}

function formatTimeRange(start, end) {
  const fmt = (val) => {
    if (typeof val !== 'number' || Number.isNaN(val)) return '--:--';
    const s = Math.max(0, Math.floor(val));
    return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`;
  };
  return `${fmt(start)} - ${fmt(end)}`;
}

export function SpeakerMappingPanel({
  consultationTitle,
  segments = [],
  diarizationAvailable = false,
  initialMappings = [],
  isSubmitting = false,
  errorMessage = '',
  onConfirm,
  onBackToDashboard,
}) {
  const speakerGroups = useMemo(() => {
    const map = new Map();
    segments.forEach((seg) => {
      if (!seg.speaker_id) return;
      if (!map.has(seg.speaker_id)) {
        map.set(seg.speaker_id, []);
      }
      map.get(seg.speaker_id).push(seg);
    });
    return Array.from(map.entries()).map(([speakerId, spkSegments]) => ({
      speakerId,
      segments: spkSegments,
      samples: spkSegments.slice(0, 3),
    }));
  }, [segments]);

  const [roleBySpeaker, setRoleBySpeaker] = useState(() => {
    const initial = {};
    initialMappings.forEach((m) => {
      if (m.speaker_id) initial[m.speaker_id] = m.assigned_role || 'UNKNOWN';
    });
    speakerGroups.forEach((g) => {
      if (!initial[g.speakerId]) {
        initial[g.speakerId] = 'UNKNOWN';
      }
    });
    return initial;
  });
  const [segmentOverrides, setSegmentOverrides] = useState({});
  const [showSegmentOverrides, setShowSegmentOverrides] = useState(() => speakerGroups.length === 1);

  const validationError = useMemo(() => {
    const roles = Object.values(roleBySpeaker);
    const doctorCount = roles.filter((r) => r === 'DOCTOR').length;
    const patientCount = roles.filter((r) => r === 'PATIENT').length;
    if (doctorCount > 1) {
      return 'Only one speaker can be assigned the DOCTOR role.';
    }
    if (patientCount > 1) {
      return 'Only one speaker can be assigned the primary PATIENT role.';
    }
    return '';
  }, [roleBySpeaker]);

  const handleRoleChange = (speakerId, role) => {
    setRoleBySpeaker((prev) => ({
      ...prev,
      [speakerId]: role,
    }));
  };

  const handleSegmentOverrideChange = (segmentId, role) => {
    setSegmentOverrides((prev) => {
      const next = { ...prev };
      if (!role || role === 'INHERIT') {
        delete next[segmentId];
      } else {
        next[segmentId] = role;
      }
      return next;
    });
  };

  const handleSubmit = () => {
    if (validationError || isSubmitting) return;
    const mappings = speakerGroups.map((g) => ({
      speaker_id: g.speakerId,
      assigned_role: roleBySpeaker[g.speakerId] || 'UNKNOWN',
    }));
    const overridesList = Object.entries(segmentOverrides).map(([segment_id, assigned_role]) => ({
      segment_id,
      assigned_role,
    }));
    onConfirm(mappings, overridesList);
  };

  const overlappingIds = useMemo(() => {
    const detected = detectOverlappingSegmentIds(segments);
    segments.forEach((seg) => {
      if (seg.overlapping_speech && seg.segment_id) {
        detected.add(seg.segment_id);
      }
    });
    return detected;
  }, [segments]);

  const hasSpeakers = diarizationAvailable && speakerGroups.length > 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <Users className="h-5 w-5 text-[#0F766E]" aria-hidden="true" />
            <h2 className="text-xl font-semibold text-slate-900">
              Speaker Role Verification: {consultationTitle}
            </h2>
          </div>
          <p className="mt-0.5 text-sm text-slate-500">
            Confirm which speaker is Doctor, Patient, or Caregiver before clinical extraction.
            Unconfirmed speakers remain UNKNOWN.
          </p>
        </div>

        <button
          type="button"
          disabled={isSubmitting}
          onClick={onBackToDashboard}
          className="inline-flex cursor-pointer items-center gap-2 rounded-xl border border-slate-200 bg-white px-4 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50 disabled:opacity-50"
        >
          <ArrowLeft className="h-4 w-4" aria-hidden="true" />
          <span>Return to Dashboard</span>
        </button>
      </div>

      <div className="flex items-start gap-2.5 rounded-xl border border-teal-200 bg-teal-50/70 px-4 py-3 text-xs text-[#0F766E]">
        <ShieldCheck className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
        <span>
          <strong>Clinician-Confirmed Attribution:</strong> NidanFlow never guesses speaker roles
          from speaker order, voice pitch, or speaking frequency. Patient or caregiver statements
          will never be converted into active prescriptions.
        </span>
      </div>

      {errorMessage && (
        <div
          role="alert"
          className="rounded-xl border border-amber-200 bg-amber-50 p-3.5 text-sm text-[#D97706]"
        >
          {errorMessage}
        </div>
      )}

      {validationError && (
        <div
          role="alert"
          className="flex items-center gap-2 rounded-xl border border-red-200 bg-red-50 p-3.5 text-sm text-red-700"
        >
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{validationError}</span>
        </div>
      )}

      {hasSpeakers && speakerGroups.length === 1 && (
        <div className="rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-[#D97706]">
          <strong>Single Acoustic Speaker Detected ({speakerGroups[0].speakerId}):</strong> Only one
          speaker was identified in this recording. If one person spoke both roles or the provider
          merged two voices, select the primary role above and override individual segments below
          before extraction.
        </div>
      )}

      {!hasSpeakers ? (
        <div className="rounded-2xl border border-amber-200 bg-amber-50 p-5 text-sm text-[#D97706]">
          <p className="font-semibold">Speaker Diarization Unavailable</p>
          <p className="mt-1">
            The speech provider did not return speaker labels for this recording. NidanFlow will not
            fabricate speaker identities; proceed to clinical extraction and review all fields
            manually.
          </p>
        </div>
      ) : (
        <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
          {speakerGroups.map((group) => {
            const currentRole = roleBySpeaker[group.speakerId] || 'UNKNOWN';
            return (
              <section
                key={group.speakerId}
                className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs"
              >
                <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                  <div className="flex items-center gap-2">
                    <UserCheck className="h-4 w-4 text-[#0F766E]" aria-hidden="true" />
                    <h3 className="text-base font-semibold text-slate-900">{group.speakerId}</h3>
                    <span className="rounded-full border border-slate-200 bg-slate-50 px-2 py-0.5 text-xs text-slate-600">
                      {group.segments.length}{' '}
                      {group.segments.length === 1 ? 'segment' : 'segments'}
                    </span>
                  </div>

                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-xs font-semibold ${
                      ROLE_BADGE_STYLES[currentRole] || ROLE_BADGE_STYLES.UNKNOWN
                    }`}
                  >
                    {currentRole}
                  </span>
                </div>

                <div className="mt-3">
                  <label
                    htmlFor={`role-select-${group.speakerId}`}
                    className="block text-xs font-semibold uppercase tracking-wider text-slate-500"
                  >
                    Assign Clinical Role
                  </label>
                  <select
                    id={`role-select-${group.speakerId}`}
                    value={currentRole}
                    onChange={(e) => handleRoleChange(group.speakerId, e.target.value)}
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm font-medium text-slate-900 focus:border-[#0F766E] focus:bg-white focus:outline-none"
                  >
                    {ROLE_OPTIONS.map((opt) => (
                      <option key={opt.value} value={opt.value}>
                        {opt.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="mt-4 space-y-2">
                  <span className="block text-xs font-semibold uppercase tracking-wider text-slate-500">
                    Representative Utterances
                  </span>
                  {group.samples.map((seg) => (
                    <div
                      key={seg.segment_id}
                      className="rounded-xl border border-slate-100 bg-slate-50 p-2.5 text-xs text-slate-700"
                    >
                      <span className="mr-1.5 font-mono text-[11px] text-slate-400">
                        [{formatTimeRange(seg.start_time, seg.end_time)}]
                      </span>
                      {seg.text}
                    </div>
                  ))}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {overlappingIds.size > 0 && (
        <div
          role="alert"
          className="flex items-start gap-2.5 rounded-xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900"
        >
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-[#D97706]" aria-hidden="true" />
          <span>
            <strong>Overlapping Speech Detected:</strong> {overlappingIds.size} transcript{' '}
            {overlappingIds.size === 1 ? 'segment overlaps' : 'segments overlap'} with another
            speaker&apos;s timestamp range. Review attribution carefully or apply segment overrides.
          </span>
        </div>
      )}

      {segments.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs">
          <div className="mb-3 flex flex-wrap items-center justify-between gap-2">
            <h3 className="text-sm font-semibold text-slate-900">
              Role-Attributed Transcript Preview
            </h3>
            <button
              type="button"
              onClick={() => setShowSegmentOverrides((prev) => !prev)}
              className="cursor-pointer rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 hover:border-[#0F766E] hover:text-[#0F766E]"
            >
              {showSegmentOverrides ? 'Hide Segment Overrides' : 'Override Individual Segments'}
            </button>
          </div>
          <div className="max-h-72 space-y-2 overflow-y-auto pr-1 text-sm">
            {segments.map((seg) => {
              const speakerRole = seg.speaker_id
                ? roleBySpeaker[seg.speaker_id] || 'UNKNOWN'
                : 'UNKNOWN';
              const overrideRole = segmentOverrides[seg.segment_id];
              const role = overrideRole || speakerRole;
              const isOverlapping = overlappingIds.has(seg.segment_id) || Boolean(seg.overlapping_speech);
              const isAmbiguous =
                role === 'UNKNOWN' ||
                !seg.speaker_id ||
                String(seg.speaker_id).toUpperCase() === 'UNKNOWN' ||
                isOverlapping ||
                Boolean(seg.ambiguous_attribution);
              return (
                <div
                  key={seg.segment_id}
                  className={`flex flex-wrap items-center justify-between gap-2 rounded-xl border px-3 py-2 ${
                    isOverlapping
                      ? 'border-amber-200 bg-amber-50/50'
                      : 'border-slate-100 bg-slate-50'
                  }`}
                >
                  <div className="flex flex-wrap items-baseline gap-2">
                    <span className="font-mono text-xs text-slate-400">
                      [{formatTimeRange(seg.start_time, seg.end_time)}]
                    </span>
                    <span
                      className={`rounded-full border px-2 py-0.5 text-[11px] font-semibold ${
                        ROLE_BADGE_STYLES[role] || ROLE_BADGE_STYLES.UNKNOWN
                      }`}
                    >
                      {role}
                      {seg.speaker_id ? ` (${seg.speaker_id})` : ''}
                      {overrideRole ? ' • Override' : ''}
                    </span>
                    {isOverlapping && (
                      <span className="rounded-full border border-amber-300 bg-amber-100 px-2 py-0.5 text-[10px] font-semibold text-amber-900">
                        Overlap
                      </span>
                    )}
                    {isAmbiguous && !isOverlapping && (
                      <span className="rounded-full border border-amber-200 bg-amber-50 px-2 py-0.5 text-[10px] font-medium text-[#D97706]">
                        Ambiguous
                      </span>
                    )}
                    {typeof seg.attribution_confidence === 'number' && (
                      <span className="font-mono text-[10px] text-slate-400">
                        conf {Math.round(seg.attribution_confidence * 100)}%
                      </span>
                    )}
                    <span className="text-slate-800">{seg.text}</span>
                  </div>

                  {showSegmentOverrides && (
                    <select
                      aria-label={`Override role for ${seg.segment_id}`}
                      value={overrideRole || 'INHERIT'}
                      onChange={(e) => handleSegmentOverrideChange(seg.segment_id, e.target.value)}
                      className="rounded-lg border border-slate-200 bg-white px-2 py-1 text-xs font-medium text-slate-700 focus:border-[#0F766E] focus:outline-none"
                    >
                      <option value="INHERIT">Inherit ({speakerRole})</option>
                      {ROLE_OPTIONS.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.value}
                        </option>
                      ))}
                    </select>
                  )}
                </div>
              );
            })}
          </div>
        </section>
      )}

      <div className="flex justify-end">
        <button
          type="button"
          disabled={Boolean(validationError) || isSubmitting}
          onClick={handleSubmit}
          className="inline-flex cursor-pointer items-center gap-2 rounded-xl bg-[#0F766E] px-6 py-3 text-sm font-semibold text-white shadow-xs transition hover:bg-teal-800 disabled:cursor-not-allowed disabled:opacity-60"
        >
          {isSubmitting ? (
            <>
              <Loader2 className="h-4 w-4 animate-spin" aria-hidden="true" />
              <span>Running Speaker-Aware Extraction...</span>
            </>
          ) : (
            <>
              <CheckCircle2 className="h-4 w-4" aria-hidden="true" />
              <span>Confirm Speaker Roles &amp; Extract Clinical Note</span>
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </>
          )}
        </button>
      </div>
    </div>
  );
}
