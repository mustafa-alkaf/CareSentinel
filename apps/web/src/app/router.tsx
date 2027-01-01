import { lazy, Suspense } from 'react';
import { Navigate, Route, Routes } from 'react-router-dom';
import { ProgressSpinner } from 'primereact/progressspinner';
import { AppShell } from '../components/layout/AppShell';
import { RequireAuth } from '../auth/RequireAuth';
import { CALLBACK_PATH } from '../auth/config';

const Dashboard = lazy(() => import('../pages/DashboardPage'));
const Assessment = lazy(() => import('../features/assessments/pages/AssessmentPage'));
const Result = lazy(() => import('../features/assessments/pages/ResultPage'));
const Interview = lazy(() => import('../features/assistant/pages/InterviewPage'));
const Symptoms = lazy(() =>
  import('../pages/CatalogPages').then((m) => ({ default: m.SymptomsPage })),
);
const Conditions = lazy(() =>
  import('../pages/CatalogPages').then((m) => ({ default: m.ConditionsPage })),
);
const Condition = lazy(() =>
  import('../pages/CatalogPages').then((m) => ({ default: m.ConditionPage })),
);
const Status = lazy(() => import('../pages/OtherPages').then((m) => ({ default: m.StatusPage })));
const NotFound = lazy(() =>
  import('../pages/OtherPages').then((m) => ({ default: m.NotFoundPage })),
);
const Account = lazy(() => import('../features/account/AccountPage'));
const AuditLog = lazy(() => import('../features/admin/AuditLogPage'));
const Roadmap = lazy(() => import('../features/roadmap/RoadmapPage'));
const Surveillance = lazy(() => import('../features/surveillance/pages/SurveillancePage'));
const Patients = lazy(() => import('../features/clinic/pages/PatientsPage'));
const PatientDetail = lazy(() => import('../features/clinic/pages/PatientDetailPage'));
const Queue = lazy(() => import('../features/clinic/pages/QueuePage'));
const MyAppointments = lazy(() => import('../features/clinic/pages/MyAppointmentsPage'));
const MyProfile = lazy(() => import('../features/clinic/pages/MyProfilePage'));
const Encounter = lazy(() => import('../features/record/pages/EncounterPage'));
const MyHealth = lazy(() => import('../features/record/pages/MyHealthPage'));
const EmergencyAccess = lazy(() => import('../features/record/pages/EmergencyAccessPage'));
const LabWorklist = lazy(() => import('../features/record/pages/LabWorklistPage'));
const AuthCallback = lazy(() => import('../auth/AuthCallbackPage'));

const STAFF = ['doctor', 'nurse', 'receptionist', 'clinic_admin'] as const;
const CLINICIANS = ['doctor', 'nurse'] as const;

export function AppRouter() {
  return (
    <Suspense fallback={<ProgressSpinner aria-label="Loading page" />}>
      <Routes>
        <Route element={<AppShell />}>
          <Route index element={<Navigate to="/dashboard" replace />} />
          <Route path={CALLBACK_PATH.slice(1)} element={<AuthCallback />} />
          <Route path="dashboard" element={<Dashboard />} />
          <Route path="symptom-assessment" element={<Assessment />} />
          <Route path="symptom-assessment/results/:assessmentId" element={<Result />} />
          <Route
            path="symptom-interview"
            element={
              <RequireAuth roles={['patient', 'doctor', 'nurse']}>
                <Interview />
              </RequireAuth>
            }
          />
          <Route path="clinical-knowledge/symptoms" element={<Symptoms />} />
          <Route path="clinical-knowledge/conditions" element={<Conditions />} />
          <Route path="clinical-knowledge/conditions/:conditionId" element={<Condition />} />
          <Route path="system/status" element={<Status />} />
          <Route path="roadmap" element={<Roadmap />} />
          <Route
            path="account"
            element={
              <RequireAuth>
                <Account />
              </RequireAuth>
            }
          />
          <Route
            path="surveillance"
            element={
              <RequireAuth roles={['public_health_analyst', 'clinic_admin']}>
                <Surveillance />
              </RequireAuth>
            }
          />
          <Route
            path="admin/audit-log"
            element={
              <RequireAuth roles={['clinic_admin']}>
                <AuditLog />
              </RequireAuth>
            }
          />
          <Route
            path="admin/emergency-access"
            element={
              <RequireAuth roles={['clinic_admin']}>
                <EmergencyAccess />
              </RequireAuth>
            }
          />
          <Route
            path="clinic/results"
            element={
              <RequireAuth roles={['doctor']}>
                <LabWorklist />
              </RequireAuth>
            }
          />
          <Route
            path="clinic/visits/:encounterId"
            element={
              <RequireAuth roles={CLINICIANS}>
                <Encounter />
              </RequireAuth>
            }
          />
          <Route
            path="clinic/queue"
            element={
              <RequireAuth roles={STAFF}>
                <Queue />
              </RequireAuth>
            }
          />
          <Route
            path="clinic/patients"
            element={
              <RequireAuth roles={STAFF}>
                <Patients />
              </RequireAuth>
            }
          />
          <Route
            path="clinic/patients/:patientId"
            element={
              <RequireAuth roles={STAFF}>
                <PatientDetail />
              </RequireAuth>
            }
          />
          <Route
            path="my/appointments"
            element={
              <RequireAuth roles={['patient']}>
                <MyAppointments />
              </RequireAuth>
            }
          />
          <Route
            path="my/health"
            element={
              <RequireAuth roles={['patient']}>
                <MyHealth />
              </RequireAuth>
            }
          />
          <Route
            path="my/profile"
            element={
              <RequireAuth roles={['patient']}>
                <MyProfile />
              </RequireAuth>
            }
          />
          <Route path="*" element={<NotFound />} />
        </Route>
      </Routes>
    </Suspense>
  );
}
