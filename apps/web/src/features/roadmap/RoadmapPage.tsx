import { Card } from 'primereact/card';
import { Tag } from 'primereact/tag';

type Phase = { name: string; status: 'done' | 'in progress' | 'planned'; items: string[] };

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
    status: 'planned',
    items: [
      'Patients',
      'Appointments and live queue',
      'Visits',
      'Prescriptions',
      'Labs',
      'FHIR API',
    ],
  },
  {
    name: '2 · Machine learning rebuild',
    status: 'planned',
    items: ['Deduplicated training', 'Calibrated top-3 results', 'Emergency red-flag rules'],
  },
  {
    name: '3 · AI clinical assistant',
    status: 'planned',
    items: ['Adaptive symptom interview', 'Pre-visit summary', 'Clinician copilot', 'AI scribe'],
  },
  {
    name: '4 · Population health',
    status: 'planned',
    items: ['Syndromic surveillance', 'Outbreak alerts', 'Forecasting', 'Privacy-protected maps'],
  },
  {
    name: '5 · Hardening and evaluation',
    status: 'planned',
    items: ['Load and security testing', 'Usability study', 'Accessibility audit'],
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
          </Card>
        ))}
      </div>
    </>
  );
}
