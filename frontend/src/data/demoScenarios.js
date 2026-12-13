export const DEMO_SCENARIOS = [
  {
    id: 'kannada-gastric',
    title: 'Kannada Gastric',
    badge: 'Kannada',
    language: 'kn',
    shortDescription: 'Burning sensation in the stomach, discomfort after meals.',
    noiseWarning: null,
    detectedPills: [
      { label: 'Complaint', value: 'Epigastric burning after meals', tone: 'teal' },
      { label: 'BP', value: '130/85 mmHg', tone: 'slate' },
      { label: 'Pulse', value: '82 bpm', tone: 'slate' },
    ],
    transcript: [
      {
        id: 1,
        time: '00:04',
        speaker: 'Patient',
        text: 'ಡಾಕ್ಟರ್, ಊಟ ಆದ್ಮೇಲೆ ಹೊಟ್ಟೆಯಲ್ಲಿ ತುಂಬಾ ಉರಿ ಬರುತ್ತಿದೆ, ಐದು ದಿನದಿಂದ ಹೀಗೆ ಆಗುತ್ತಿದೆ.',
        translation: 'Doctor, I have a strong burning sensation in my stomach after meals for the last five days.',
      },
      {
        id: 2,
        time: '00:14',
        speaker: 'Doctor',
        text: 'ಖಾರ ಅಥವಾ ಎಣ್ಣೆ ಪದಾರ್ಥ ತಿಂದಾಗ ಜಾಸ್ತಿ ಆಗುತ್ತಾ? BP ಚೆಕ್ ಮಾಡೋಣ — 130/85 ಇದೆ, ಪಲ್ಸ್ 82.',
        translation: 'Does it worsen with spicy or oily food? Let us check BP — it is 130/85, pulse 82.',
      },
      {
        id: 3,
        time: '00:24',
        speaker: 'Patient',
        text: 'ಹೌದು ಡಾಕ್ಟರ್, ರಾತ್ರಿ ಮಲಗಿದಾಗಲೂ ಸ್ವಲ್ಪ ಎದೆ ಉರಿ ತರಹ ಅನ್ಸುತ್ತೆ.',
        translation: 'Yes doctor, even when lying down at night it feels slightly burning.',
      },
    ],
    clinicalNote: {
      chiefComplaint: 'Burning sensation in the stomach, discomfort after meals',
      symptomDuration: '5 days',
      vitals: {
        bp: '130/85 mmHg',
        pulse: '82 bpm',
        temperature: '98.4°F',
      },
      assessment: 'Possible gastritis (Simulated Demo)',
      prescription: [
        {
          id: 'rx-kg-1',
          medicine: 'Demo-Antacid Suspension',
          dosage: '10 ml',
          frequency: 'Twice daily after meals',
          duration: '5 days',
          uncertain: false,
        },
        {
          id: 'rx-kg-2',
          medicine: 'Demo-Pantoprazole',
          dosage: '40 mg',
          frequency: 'Once daily before breakfast',
          duration: '7 days',
          uncertain: false,
        },
      ],
    },
    patientSummary: {
      language: 'kn',
      localizedText:
        'ನಿಮಗೆ ಊಟದ ನಂತರ ಹೊಟ್ಟೆ ಉರಿ (ಗ್ಯಾಸ್ಟ್ರೈಟಿಸ್ ಲಕ್ಷಣ) ಇರುವುದರಿಂದ, ಊಟದ ನಂತರ ಸಿರಪ್ ಮತ್ತು ಬೆಳಿಗ್ಗೆ ಉಪಾಹಾರಕ್ಕೆ ಮುಂಚೆ ಮಾತ್ರೆ ತೆಗೆದುಕೊಳ್ಳಿ. ಖಾರ, ಎಣ್ಣೆ ಮತ್ತು ಕಾಫಿಯನ್ನು ಕೆಲವು ದಿನ ಕಡಿಮೆ ಮಾಡಿ. (Simulated Demo)',
      englishText:
        'Because you have stomach burning after meals (possible gastritis), take the demo antacid after meals and the demo tablet before breakfast. Reduce spicy, oily foods and coffee for a few days. (Simulated Demo)',
    },
  },
  {
    id: 'hindi-fever',
    title: 'Hindi Fever',
    badge: 'Hindi',
    language: 'hi',
    shortDescription: 'Fever and body pain for two days.',
    noiseWarning: null,
    detectedPills: [
      { label: 'Complaint', value: 'Fever & body pain (2 days)', tone: 'teal' },
      { label: 'Temp', value: '101°F', tone: 'amber' },
      { label: 'Pulse', value: '92 bpm', tone: 'slate' },
    ],
    transcript: [
      {
        id: 1,
        time: '00:03',
        speaker: 'Patient',
        text: 'डॉक्टर साहब, दो दिन से बुखार है और पूरे शरीर में दर्द हो रहा है।',
        translation: 'Doctor, I have had fever and body pain all over for two days.',
      },
      {
        id: 2,
        time: '00:13',
        speaker: 'Doctor',
        text: 'तापमान 101°F है और पल्स 92 है। खांसी या गले में खराश तो नहीं है?',
        translation: 'Temperature is 101°F and pulse is 92. Any cough or sore throat?',
      },
      {
        id: 3,
        time: '00:22',
        speaker: 'Patient',
        text: 'नहीं, बस कमजोरी और हल्का सिरदर्द लग रहा है।',
        translation: 'No, just weakness and a mild headache.',
      },
    ],
    clinicalNote: {
      chiefComplaint: 'Fever and body pain for two days',
      symptomDuration: '2 days',
      vitals: {
        bp: '118/76 mmHg',
        pulse: '92 bpm',
        temperature: '101°F',
      },
      assessment: 'Acute febrile illness (Simulated Demo)',
      prescription: [
        {
          id: 'rx-hf-1',
          medicine: 'Demo-Paracetamol',
          dosage: '500 mg',
          frequency: 'Every 6-8 hours if fever > 100°F',
          duration: '3 days',
          uncertain: false,
        },
        {
          id: 'rx-hf-2',
          medicine: 'Demo-ORS Hydration',
          dosage: '1 sachet in 1L water',
          frequency: 'Sip throughout the day',
          duration: '2 days',
          uncertain: false,
        },
      ],
    },
    patientSummary: {
      language: 'hi',
      localizedText:
        'आपको दो दिन से बुखार और शरीर में दर्द है। बुखार कम करने की डेमो दवा समय पर लें, खूब पानी और ORS पिएं, और पूरा आराम करें। अगर बुखार तीन दिन से ज्यादा रहे तो दोबारा जांच कराएं। (Simulated Demo)',
      englishText:
        'You have had fever and body pain for two days. Take the demo fever medication as directed, drink plenty of fluids and ORS, and rest well. Return for review if fever persists beyond 3 days. (Simulated Demo)',
    },
  },
  {
    id: 'noisy-opd',
    title: 'Noisy OPD',
    badge: 'Uncertainty Demo',
    language: 'kn',
    shortDescription: 'Background noise warning with incomplete medication duration.',
    noiseWarning:
      'High ambient OPD noise detected during capture. Medication duration could not be confirmed.',
    detectedPills: [
      { label: 'Complaint', value: 'Dry cough & throat irritation', tone: 'teal' },
      { label: 'BP', value: '122/80 mmHg', tone: 'slate' },
      { label: 'Alert', value: 'Duration unclear', tone: 'amber' },
    ],
    transcript: [
      {
        id: 1,
        time: '00:05',
        speaker: 'Patient',
        text: 'ಡಾಕ್ಟರ್, ನಾಲ್ಕು ದಿನದಿಂದ ಒಣ ಕೆಮ್ಮು ಮತ್ತು ಗಂಟಲು ನೋವು ಇದೆ...',
        translation: 'Doctor, I have had a dry cough and throat pain for four days...',
      },
      {
        id: 2,
        time: '00:15',
        speaker: 'System',
        text: '[Background OPD announcement & crowd noise — partial audio masked]',
        translation: '[Background OPD noise obscured part of the dosage duration]',
      },
      {
        id: 3,
        time: '00:25',
        speaker: 'Doctor',
        text: 'ಸರಿ, ಈ ಸಿರಪ್ ತಗೊಳ್ಳಿ... [inaudible duration] ದಿನಗಳ ಕಾಲ.',
        translation: 'Okay, take this demo syrup for... [inaudible duration] days.',
      },
    ],
    clinicalNote: {
      chiefComplaint: 'Dry cough and throat irritation',
      symptomDuration: '4 days',
      vitals: {
        bp: '122/80 mmHg',
        pulse: '78 bpm',
        temperature: '98.8°F',
      },
      assessment: 'Upper respiratory tract irritation (Simulated Demo — verify Rx duration)',
      prescription: [
        {
          id: 'rx-no-1',
          medicine: 'Demo-Cough Linctus',
          dosage: '5 ml',
          frequency: 'Three times daily',
          duration: '',
          uncertain: true,
        },
        {
          id: 'rx-no-2',
          medicine: 'Demo-Warm Saline Gargle',
          dosage: '1 glass',
          frequency: 'Twice daily',
          duration: '5 days',
          uncertain: false,
        },
      ],
    },
    patientSummary: {
      language: 'kn',
      localizedText:
        'ಗಂಟಲು ನೋವು ಮತ್ತು ಒಣ ಕೆಮ್ಮಿಗೆ ಬೆಚ್ಚಗಿನ ಉಪ್ಪು ನೀರಿನ ಗಾರ್ಗಲ್ ಮಾಡಿ ಮತ್ತು ವೈದ್ಯರು ದೃಢೀಕರಿಸಿದ ದಿನಗಳವರೆಗೆ ಸಿರಪ್ ತೆಗೆದುಕೊಳ್ಳಿ. (Simulated Demo)',
      englishText:
        'For throat irritation and dry cough, do warm saline gargles and take the demo cough syrup for the duration confirmed by your doctor. (Simulated Demo)',
    },
  },
];

export function createLiveConsultationDraft(language) {
  const effectiveLang = language === 'auto' ? 'kn' : language;
  return {
    id: `live-${Date.now()}`,
    title: 'Live Consultation',
    badge: 'Live Mic',
    language: effectiveLang,
    isLive: true,
    extractionStatus: 'NOT_ASSESSED',
    validationStatus: 'NOT_ASSESSED',
    missingFields: [],
    lowConfidenceFields: [],
    clarificationRequired: false,
    noiseWarning: null,
    detectedPills: [
      { label: 'Mode', value: 'Live Microphone Capture', tone: 'teal' },
      { label: 'Language', value: language.toUpperCase(), tone: 'slate' },
    ],
    transcript: [],
    clinicalNote: {
      chiefComplaint: '',
      symptomDuration: '',
      vitals: {
        bp: '',
        pulse: '',
        temperature: '',
      },
      assessment: '',
      prescription: [],
    },
    patientSummary: {
      language: effectiveLang,
      localizedText:
        effectiveLang === 'hi'
          ? 'कृपया डॉक्टर द्वारा अनुमोदित सारांश यहाँ दर्ज करें या संपादित करें।'
          : 'ದಯವಿಟ್ಟು ವೈದ್ಯರು ಅನುಮೋದಿಸಿದ ರೋಗಿ ಸಾರಾಂಶವನ್ನು ಇಲ್ಲಿ ಪರಿಶೀಲಿಸಿ ಅಥವಾ ಸಂಪಾದಿಸಿ.',
      englishText:
        'Clinician-entered patient summary for this live consultation. Live AI transcription is not connected in Milestone 02.',
    },
  };
}
