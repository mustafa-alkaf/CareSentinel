import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { isAxiosError } from 'axios';
import { useNavigate } from 'react-router-dom';
import { Card } from 'primereact/card';
import { Message } from 'primereact/message';
import { ProgressSpinner } from 'primereact/progressspinner';
import { Tag } from 'primereact/tag';
import { errorMessage } from '../../../services/api';
import { createMyProfile, getMyProfile, updateMyProfile } from '../api';
import { PatientForm } from '../components/PatientForm';
import type { PatientInput } from '../types';

export default function MyProfilePage() {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const profile = useQuery({ queryKey: ['my-profile'], queryFn: getMyProfile, retry: false });
  const missing = isAxiosError(profile.error) && profile.error.response?.status === 404;
  const save = useMutation({
    mutationFn: (input: PatientInput) =>
      missing ? createMyProfile(input) : updateMyProfile(input),
    onSuccess: (patient) => {
      queryClient.setQueryData(['my-profile'], patient);
      if (missing) navigate('/my/appointments');
    },
  });

  if (profile.isLoading) return <ProgressSpinner aria-label="Loading profile" />;
  if (profile.isError && !missing)
    return <Message severity="error" text={errorMessage(profile.error)} />;
  return (
    <>
      <div className="page-heading">
        <h1>{missing ? 'Complete your profile' : 'My profile'}</h1>
        {profile.data && <Tag value={profile.data.medical_record_number} severity="secondary" />}
      </div>
      <Card>
        {missing && (
          <p>
            We use these details to identify you at the clinic. Your email address comes from your
            login.
          </p>
        )}
        {save.isSuccess && !missing && <Message severity="success" text="Profile saved." />}
        {save.isError && <Message severity="error" text={errorMessage(save.error)} />}
        <PatientForm
          key={profile.data?.id ?? 'new'}
          initial={profile.data}
          showEmail={false}
          submitLabel={missing ? 'Save and continue' : 'Save changes'}
          submitting={save.isPending}
          onSubmit={(input) => save.mutate(input)}
        />
      </Card>
    </>
  );
}
