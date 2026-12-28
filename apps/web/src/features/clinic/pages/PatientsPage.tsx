import { useState } from 'react';
import { keepPreviousData, useMutation, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Column } from 'primereact/column';
import { DataTable } from 'primereact/datatable';
import { Dialog } from 'primereact/dialog';
import { IconField } from 'primereact/iconfield';
import { InputIcon } from 'primereact/inputicon';
import { InputText } from 'primereact/inputtext';
import { Message } from 'primereact/message';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { registerPatient, searchPatients } from '../api';
import { PatientForm } from '../components/PatientForm';
import { age } from '../time';
import type { PatientSummary } from '../types';

const PAGE_SIZE = 20;

export default function PatientsPage() {
  const navigate = useNavigate();
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  const [registering, setRegistering] = useState(false);
  const patients = useQuery({
    queryKey: ['patients', search, offset],
    queryFn: () => searchPatients(search, offset, PAGE_SIZE),
    placeholderData: keepPreviousData,
  });
  const registration = useMutation({
    mutationFn: registerPatient,
    onSuccess: (patient) => navigate(`/clinic/patients/${patient.id}`),
  });

  return (
    <>
      <div className="page-heading">
        <h1>Patients</h1>
        <Button
          label="Register patient"
          icon="pi pi-user-plus"
          onClick={() => setRegistering(true)}
        />
      </div>
      <label htmlFor="patient-search">Search by name, record number, email or phone</label>
      <IconField iconPosition="left">
        <InputIcon className="pi pi-search" />
        <InputText
          id="patient-search"
          value={search}
          placeholder="e.g. Rahman or CS-DEMO"
          onChange={(e) => {
            setSearch(e.target.value);
            setOffset(0);
          }}
        />
      </IconField>
      {patients.isError ? (
        <QueryError message={errorMessage(patients.error)} retry={() => patients.refetch()} />
      ) : (
        <DataTable
          value={patients.data?.items ?? []}
          loading={patients.isFetching}
          lazy
          paginator
          rows={PAGE_SIZE}
          first={offset}
          totalRecords={patients.data?.total ?? 0}
          onPage={(e) => setOffset(e.first)}
          dataKey="id"
          selectionMode="single"
          onRowSelect={(e) => navigate(`/clinic/patients/${(e.data as PatientSummary).id}`)}
          emptyMessage="No patients match your search."
          size="small"
        >
          <Column field="medical_record_number" header="Record no." />
          <Column header="Name" body={(p: PatientSummary) => `${p.family_name}, ${p.given_name}`} />
          <Column
            header="Age"
            body={(p: PatientSummary) => age(p.date_of_birth) ?? '—'}
            style={{ width: '6rem' }}
          />
          <Column field="phone" header="Phone" />
          <Column field="email" header="Email" />
        </DataTable>
      )}
      <Dialog
        header="Register a patient"
        visible={registering}
        onHide={() => setRegistering(false)}
        style={{ width: 'min(48rem, 95vw)' }}
      >
        {registration.isError && (
          <Message severity="error" text={errorMessage(registration.error)} />
        )}
        <PatientForm
          submitLabel="Register"
          submitting={registration.isPending}
          onSubmit={(input) => registration.mutate(input)}
        />
      </Dialog>
    </>
  );
}
