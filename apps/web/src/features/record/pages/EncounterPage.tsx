import { useState } from 'react';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { QueryError } from '../../../components/feedback/QueryState';
import { hasAnyRole } from '../../../auth/roles';
import { useSession } from '../../../auth/useSession';
import { emergencyAccessAvailable, errorMessage } from '../../../services/api';
import { getMe } from '../../../services/queries';
import { getMyPractitioner, runAppointmentAction } from '../../clinic/api';
import { CopilotPanel } from '../../assistant/components/CopilotPanel';
import { PreVisitPanel } from '../../assistant/components/PreVisitPanel';
import { ScribeDialog } from '../../assistant/components/ScribeDialog';
import { age, formatDateTime, formatTime, useClinicTimezone } from '../../clinic/time';
import { getEncounter } from '../api';
import { AllergyBanner } from '../components/AllergyPanel';
import { DiagnosesSection } from '../components/DiagnosesSection';
import { LabOrderDialog } from '../components/LabOrderDialog';
import { LabOrderList } from '../components/LabOrderList';
import { MedicationList } from '../components/MedicationList';
import { News2Badge } from '../components/News2Badge';
import { NotesSection } from '../components/NotesSection';
import { PrescribeDialog } from '../components/PrescribeDialog';
import { RedFlagPanel } from '../components/RedFlagPanel';
import { VitalsDialog } from '../components/VitalsDialog';
import { vitalsSummary } from '../labels';
import type { NoteInput } from '../types';

export default function EncounterPage() {
  const { encounterId = '' } = useParams();
  const session = useSession();
  const timeZone = useClinicTimezone();
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const [vitalsOpen, setVitalsOpen] = useState(false);
  const [prescribing, setPrescribing] = useState(false);
  const [requestingTests, setRequestingTests] = useState(false);
  const [scribing, setScribing] = useState(false);
  // A token that changes with each hand-over, so the note editor remounts and picks the
  // sections up instead of keeping the state it already had.
  const [fromScribe, setFromScribe] = useState<{ values: NoteInput; token: number } | null>(null);
  const isDoctor = hasAnyRole(session.roles, ['doctor']);

  const encounter = useQuery({
    queryKey: ['encounter', encounterId],
    queryFn: () => getEncounter(encounterId),
    retry: false,
  });
  const me = useQuery({ queryKey: ['me'], queryFn: getMe });
  const practitioner = useQuery({
    queryKey: ['my-practitioner'],
    queryFn: getMyPractitioner,
    enabled: isDoctor,
    retry: false,
  });
  const refresh = () => {
    queryClient.invalidateQueries({ queryKey: ['encounter', encounterId] });
    queryClient.invalidateQueries({ queryKey: ['prescription-check', encounterId] });
  };
  const complete = useMutation({
    mutationFn: () => runAppointmentAction(encounter.data!.appointment_id!, 'complete'),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ['queue'] });
      navigate('/clinic/queue');
    },
  });

  if (encounter.isLoading) return <ProgressSpinner aria-label="Loading visit" />;
  if (encounter.isError) {
    // Clinicians outside the care team request emergency access from the patient's record.
    if (emergencyAccessAvailable(encounter.error)) {
      return (
        <Message
          severity="warn"
          text="You are not caring for this patient. Find them under Patients and request emergency access to open their record."
        />
      );
    }
    return <QueryError message={errorMessage(encounter.error)} retry={() => encounter.refetch()} />;
  }
  const visit = encounter.data!;
  const open = visit.status === 'in_progress';
  const assigned = practitioner.data?.id === visit.practitioner_id;
  const years = age(visit.patient.date_of_birth);
  const latest = visit.vitals.at(-1);

  return (
    <>
      <div className="page-heading">
        <h1>{visit.patient.name}</h1>
        <Tag value={visit.patient.medical_record_number} severity="secondary" />
        <Tag
          value={open ? 'Visit in progress' : 'Visit finished'}
          severity={open ? 'warning' : 'success'}
        />
        <Link to={`/clinic/patients/${visit.patient.id}`}>Full record</Link>
      </div>
      <p className="muted">
        {[years !== null ? `${years} years` : null, visit.patient.sex_at_birth]
          .filter(Boolean)
          .join(' · ')}{' '}
        · {visit.practitioner_name} · started {formatDateTime(visit.started_at, timeZone)}
        {visit.finished_at && ` · finished ${formatTime(visit.finished_at, timeZone)}`}
      </p>
      <AllergyBanner list={visit.allergies} />
      <RedFlagPanel flags={visit.red_flags} />
      {visit.chief_complaint && (
        <p>
          <strong>Presenting complaint:</strong> {visit.chief_complaint}
        </p>
      )}
      <div className="encounter-grid">
        <div className="stack">
          <Card title="Notes">
            {open && isDoctor && assigned && (
              <div className="row-actions">
                <Button
                  label="Draft from my notes"
                  icon="pi pi-sparkles"
                  size="small"
                  outlined
                  onClick={() => setScribing(true)}
                />
              </div>
            )}
            <NotesSection
              encounterId={visit.id}
              notes={visit.notes}
              currentUserId={me.data?.user_id ?? ''}
              open={open}
              timeZone={timeZone}
              onChange={refresh}
              prefill={fromScribe}
            />
          </Card>
          <Card title="Ask about this patient">
            <CopilotPanel patientId={visit.patient.id} />
          </Card>
        </div>
        <div className="stack">
          <Card title="Before you start">
            <PreVisitPanel patientId={visit.patient.id} />
          </Card>
          <Card title="Vital signs">
            {latest ? (
              <div className="stack">
                <News2Badge
                  score={latest.news2_score}
                  risk={latest.news2_risk}
                  note={latest.news2_note}
                />
                <span>{vitalsSummary(latest)}</span>
                <span className="muted small">
                  {formatTime(latest.recorded_at, timeZone)}
                  {latest.recorded_by && ` · ${latest.recorded_by}`}
                </span>
              </div>
            ) : (
              <p className="muted">No observations yet.</p>
            )}
            {open && (
              <Button
                label="Record vitals"
                icon="pi pi-heart"
                size="small"
                outlined
                onClick={() => setVitalsOpen(true)}
              />
            )}
          </Card>
          <Card title="Diagnoses">
            <DiagnosesSection
              encounterId={visit.id}
              diagnoses={visit.diagnoses}
              canEdit={open && isDoctor}
              onChange={refresh}
            />
          </Card>
          <Card title={open ? 'Current medicines' : 'Prescribed in this visit'}>
            <MedicationList
              patientId={visit.patient.id}
              medications={open ? visit.medications : visit.prescriptions}
              editable={open && isDoctor}
              encounterId={visit.id}
              emptyText={open ? 'No current medicines.' : 'Nothing was prescribed.'}
              onChange={refresh}
            />
            {open && isDoctor && (
              <Button
                label="Prescribe"
                icon="pi pi-plus"
                size="small"
                outlined
                onClick={() => setPrescribing(true)}
              />
            )}
          </Card>
          <Card title="Laboratory tests">
            <LabOrderList
              orders={visit.lab_orders}
              timeZone={timeZone}
              canReview={isDoctor}
              canRecord={open}
              emptyText="No tests requested in this visit."
              onChange={refresh}
            />
            {open && isDoctor && (
              <Button
                label="Request tests"
                icon="pi pi-plus"
                size="small"
                outlined
                onClick={() => setRequestingTests(true)}
              />
            )}
          </Card>
        </div>
      </div>
      {open && assigned && visit.appointment_id && (
        <div className="form-actions">
          {complete.isError && <Message severity="error" text={errorMessage(complete.error)} />}
          <Button
            label="Complete visit"
            icon="pi pi-check"
            severity="success"
            loading={complete.isPending}
            onClick={() => complete.mutate()}
          />
        </div>
      )}
      <ScribeDialog
        encounterId={visit.id}
        visible={scribing}
        onHide={() => setScribing(false)}
        onUse={(values) => setFromScribe({ values, token: Date.now() })}
      />
      <LabOrderDialog
        encounterId={visit.id}
        patientName={visit.patient.name}
        visible={requestingTests}
        onHide={() => setRequestingTests(false)}
        onSaved={() => {
          setRequestingTests(false);
          refresh();
        }}
      />
      <PrescribeDialog
        encounterId={visit.id}
        patientName={visit.patient.name}
        visible={prescribing}
        onHide={() => setPrescribing(false)}
        onSaved={() => {
          setPrescribing(false);
          refresh();
        }}
      />
      <VitalsDialog
        patientId={visit.patient.id}
        patientName={visit.patient.name}
        encounterId={visit.id}
        visible={vitalsOpen}
        onHide={() => setVitalsOpen(false)}
        onSaved={() => {
          setVitalsOpen(false);
          refresh();
        }}
      />
    </>
  );
}
