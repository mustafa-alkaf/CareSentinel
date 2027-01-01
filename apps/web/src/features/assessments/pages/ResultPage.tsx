import { useQuery } from '@tanstack/react-query';
import { Accordion, AccordionTab } from 'primereact/accordion';
import { Button } from 'primereact/button';
import { Card } from 'primereact/card';
import { Message } from 'primereact/message';
import { Tag } from 'primereact/tag';
import { Link, useParams } from 'react-router-dom';
import { QueryError } from '../../../components/feedback/QueryState';
import { errorMessage } from '../../../services/api';
import { getAssessmentResult } from '../api/assessments';
import { Differential } from '../components/Differential';
import { NotEnoughInformation } from '../components/NotEnoughInformation';
export default function ResultPage() {
  const { assessmentId = '' } = useParams();
  const q = useQuery({
    queryKey: ['assessment-result', assessmentId],
    queryFn: () => getAssessmentResult(assessmentId),
  });
  if (q.isError) return <QueryError message={errorMessage(q.error)} retry={() => q.refetch()} />;
  if (!q.data) return <p>Loading assessment result…</p>;
  const r = q.data,
    d = r.condition_details;
  return (
    <>
      <h1>Assessment result</h1>
      <Message
        severity="warn"
        text="Not a diagnosis. Seek urgent medical help for severe, rapidly worsening, or life-threatening symptoms."
      />
      {r.enough_information ? (
        <Card title="Most likely of the conditions considered">
          <Tag value="Not a diagnosis" severity="warning" />
          <h2>{r.canonical_condition ?? r.raw_model_label}</h2>
          <time>{new Date(r.generated_at).toLocaleString()}</time>
        </Card>
      ) : (
        <NotEnoughInformation
          notice={r.ranking_notice}
          questions={r.ask_about}
          symptoms={r.recognized_symptoms}
        />
      )}
      {r.result_status === 'partial_match' && (
        <Message
          severity="warn"
          text={`Ignored unsupported symptoms: ${r.unknown_symptoms.join(', ')}`}
        />
      )}
      {/*
        The knowledge base ranks ninety conditions; the educational guidance was written for the
        forty-one in the catalogue. When the leader is one of the other forty-nine there is a
        ranking and no guidance, and saying so is better than an empty Overview tab.
      */}
      {r.enough_information && !r.condition_details && (
        <Message
          severity="info"
          text={`This knowledge base can rank ${r.predicted_condition ?? 'this condition'}, but no educational guidance has been written for it. The ranking and its reasons are below.`}
        />
      )}
      {r.differential.length > 0 && (
        <section className="differential-section">
          <h2>{r.enough_information ? 'Differential' : 'What it is weighing so far'}</h2>
          <Differential items={r.differential} />
        </section>
      )}
      <Accordion multiple>
        {/*
          The guidance below is written about one named condition, so it is only offered when the
          findings supported naming one. Showing precautions and medications for a condition the
          ranking explicitly declined to commit to is the original bug wearing a different hat.
        */}
        {d && (
          <AccordionTab header="Overview">
            <p>{d.description}</p>
          </AccordionTab>
        )}
        {d && (
          <AccordionTab header="Precautions">
            <ol>
              {d.precautions.map((x) => (
                <li key={x.position}>{x.text}</li>
              ))}
            </ol>
          </AccordionTab>
        )}
        {d && (
          <AccordionTab header="Medication information">
            <Message
              severity="info"
              text="Educational information only—not a prescription. No dosage guidance is provided. Consider allergies and interactions with a clinician."
            />
            <ul>
              {d.medications.map((x) => (
                <li key={x.name}>{x.name}</li>
              ))}
            </ul>
          </AccordionTab>
        )}
        {d && (
          <AccordionTab header="Diet and activity">
            <ul>
              {d.diets.map((x) => (
                <li key={x.position}>{x.text}</li>
              ))}
              {d.workouts.map((x) => (
                <li key={`w${x.position}`}>{x.text}</li>
              ))}
            </ul>
          </AccordionTab>
        )}
        <AccordionTab header="Technical details">
          <dl>
            <dt>Raw label</dt>
            <dd>{r.raw_model_label}</dd>
            <dt>Alias</dt>
            <dd>{r.resolved_alias ?? 'None'}</dd>
            <dt>Model</dt>
            <dd>{r.model.version}</dd>
            <dt>Dataset</dt>
            <dd>{r.dataset.version}</dd>
            <dt>Features</dt>
            <dd>{r.input_feature_count}</dd>
            <dt>Status</dt>
            <dd>{r.result_status}</dd>
            <dt>Findings that supported a ranking</dt>
            <dd>{r.enough_information ? 'Enough to rank' : 'Not enough to rank'}</dd>
          </dl>
        </AccordionTab>
      </Accordion>
      <div className="actions">
        <Link to="/symptom-assessment">
          <Button label="Start another assessment" />
        </Link>
        {r.canonical_condition_id && r.enough_information && (
          <Link to={`/clinical-knowledge/conditions/${r.canonical_condition_id}`}>
            <Button label="Condition details" outlined />
          </Link>
        )}
      </div>
    </>
  );
}
