import { useQuery } from '@tanstack/react-query';
import { useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Column } from 'primereact/column';
import { DataTable, type DataTablePageEvent } from 'primereact/datatable';
import { InputText } from 'primereact/inputtext';
import { Message } from 'primereact/message';
import { TabPanel, TabView } from 'primereact/tabview';
import { Tag } from 'primereact/tag';
import { QueryError } from '../components/feedback/QueryState';
import { errorMessage } from '../services/api';
import { getCondition, getConditions, getSymptoms } from '../services/queries';
function usePage() {
  const [search, setSearch] = useState('');
  const [offset, setOffset] = useState(0);
  return { search, setSearch, offset, setOffset };
}
export function SymptomsPage() {
  const c = usePage();
  const q = useQuery({
    queryKey: ['symptoms', c.search, c.offset],
    queryFn: () => getSymptoms(c.search, c.offset),
  });
  if (q.isError) return <QueryError message={errorMessage(q.error)} retry={() => q.refetch()} />;
  return (
    <>
      <h1>Symptom catalogue</h1>
      <label htmlFor="symptom-search">Search symptoms</label>
      <InputText
        id="symptom-search"
        value={c.search}
        onChange={(e) => {
          c.setSearch(e.target.value);
          c.setOffset(0);
        }}
      />
      <DataTable
        value={q.data?.items ?? []}
        loading={q.isLoading}
        lazy
        paginator
        rows={10}
        first={c.offset}
        totalRecords={q.data?.total ?? 0}
        onPage={(e: DataTablePageEvent) => c.setOffset(e.first)}
        emptyMessage="No symptoms found"
      >
        <Column field="name" header="Name" />
        <Column field="code" header="Code" />
        <Column field="description" header="Description" />
        <Column header="Aliases" body={(r) => r.aliases.join(', ')} />
        <Column header="Status" body={(r) => <Tag value={r.is_active ? 'Active' : 'Inactive'} />} />
      </DataTable>
    </>
  );
}
export function ConditionsPage() {
  const c = usePage();
  const nav = useNavigate();
  const q = useQuery({
    queryKey: ['conditions', c.search, c.offset],
    queryFn: () => getConditions(c.search, c.offset),
  });
  if (q.isError) return <QueryError message={errorMessage(q.error)} retry={() => q.refetch()} />;
  return (
    <>
      <h1>Condition catalogue</h1>
      <label htmlFor="condition-search">Search conditions</label>
      <InputText
        id="condition-search"
        value={c.search}
        onChange={(e) => {
          c.setSearch(e.target.value);
          c.setOffset(0);
        }}
      />
      <DataTable
        value={q.data?.items ?? []}
        loading={q.isLoading}
        lazy
        paginator
        rows={10}
        first={c.offset}
        totalRecords={q.data?.total ?? 0}
        onPage={(e: DataTablePageEvent) => c.setOffset(e.first)}
      >
        <Column field="name" header="Condition" />
        <Column field="code" header="Code" />
        <Column field="description" header="Summary" />
        <Column field="review_status" header="Review status" />
        <Column
          header="Actions"
          body={(r) => (
            <Button label="View" onClick={() => nav(`/clinical-knowledge/conditions/${r.id}`)} />
          )}
        />
      </DataTable>
    </>
  );
}
export function ConditionPage() {
  const { conditionId = '' } = useParams();
  const q = useQuery({
    queryKey: ['condition', conditionId],
    queryFn: () => getCondition(conditionId),
  });
  if (q.isError) return <QueryError message={errorMessage(q.error)} retry={() => q.refetch()} />;
  if (!q.data) return <p>Loading condition…</p>;
  const d = q.data;
  return (
    <>
      <h1>{d.name}</h1>
      <Tag value={d.review_status} />
      <TabView>
        <TabPanel header="Overview">
          <Card>
            <p>{d.description}</p>
            <p>Aliases: {d.aliases.join(', ') || 'None'}</p>
          </Card>
        </TabPanel>
        <TabPanel header="Symptoms">
          <ul>
            {d.symptoms.map((x) => (
              <li key={x.id}>{x.name}</li>
            ))}
          </ul>
        </TabPanel>
        <TabPanel header="Precautions">
          <ol>
            {d.precautions.map((x) => (
              <li key={x.position}>{x.text}</li>
            ))}
          </ol>
        </TabPanel>
        <TabPanel header="Medication information">
          <Message severity="info" text="Educational information only—not a prescription." />
          <ul>
            {d.medications.map((x) => (
              <li key={x.name}>{x.name}</li>
            ))}
          </ul>
        </TabPanel>
        <TabPanel header="Diet & activity">
          <ol>
            {d.diets.map((x) => (
              <li key={x.position}>{x.text}</li>
            ))}
          </ol>
          <ol>
            {d.workouts.map((x) => (
              <li key={x.position}>{x.text}</li>
            ))}
          </ol>
        </TabPanel>
      </TabView>
    </>
  );
}
