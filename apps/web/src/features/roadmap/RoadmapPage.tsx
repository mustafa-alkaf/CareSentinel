import { Card } from 'primereact/card';
import { Tag } from 'primereact/tag';

type Phase = {
  name: string;
  status: 'done' | 'in progress' | 'planned';
  items: string[];
  /** What "done" leaves out, where it leaves anything out. Said here rather than implied. */
  note?: string;
};

const PHASES: Phase[] = [
  {
    name: '0 · Foundation',
    status: 'done',
    items: [
      'Single sign-on with roles',
      'Audit trail',
      'One-command start',
      'Continuous integration',
      'Tracing',
    ],
  },
  {
    name: '1 · Clinic core',
    status: 'done',
    items: ['Patients', 'Appointments and live queue', 'Visits', 'Prescriptions', 'Labs'],
    note: 'Synthea import and the FHIR read API were deferred: neither changes what the clinic can do, and both add a dependency to keep current.',
  },
  {
    name: '2 · Machine learning rebuild',
    status: 'done',
    items: [
      'Deduplicated training',
      'Calibrated top-3 results',
      'Emergency red-flag rules',
      'Model registry and a vignette benchmark',
    ],
  },
  {
    name: '3 · AI clinical assistant',
    status: 'done',
    items: [
      'Adaptive symptom interview',
      'Triage decision, explained and cited',
      'Pre-visit summary',
      'Clinician copilot',
      'AI scribe',
    ],
    note: 'Everything runs locally or not at all. With no local model installed the assistant says so and falls back to reviewed wording rather than writing anything.',
  },
  {
    name: '4 · Population health',
    status: 'done',
    items: ['Syndromic surveillance', 'Outbreak alerts', 'Forecasting', 'Privacy-protected maps'],
    note: 'A visit becomes a date, an age band, a district and a syndrome. The patient, the visit and the address are not stored here at all, so a count can never be read back as a person — which also means a retracted diagnosis leaves its count behind. The map is a table until there are district boundaries to draw.',
  },
  {
    name: '5 · Hardening and evaluation',
    status: 'in progress',
    items: ['Load and security testing', 'Usability study', 'Accessibility audit'],
    note: 'Who may call what is now read off the API itself rather than kept in a table beside it, so a route cannot be added without either a guard or a written reason for having none. Every screen is audited for accessibility in a browser; the first run failed on all of them, mostly on colours the component library ships. The load test found the forecast endpoint refitting its model twenty times per request and a connection pool that ran out under four times the realistic load; both are fixed, and the API now serves 2.7 times the requests it did. The symptom ranking was then measured against 134,530 held-out patients: answering from a single symptom puts the wrong condition first half the time, which is why it refuses to. The usability study is written and waiting on participants.',
  },
];

const severity = { done: 'success', 'in progress': 'info', planned: 'secondary' } as const;

export default function RoadmapPage() {
  return (
    <>
      <h1>Roadmap</h1>
      <p className="muted">CareSentinel is built in phases; each ends in a working demo.</p>
      <div className="card-grid">
        {PHASES.map((phase) => (
          <Card key={phase.name} title={phase.name}>
            <Tag value={phase.status} severity={severity[phase.status]} />
            <ul>
              {phase.items.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
            {phase.note && <p className="muted small">{phase.note}</p>}
          </Card>
        ))}
      </div>
    </>
  );
}
