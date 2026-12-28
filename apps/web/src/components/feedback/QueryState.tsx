import { Button } from 'primereact/button';
import { Message } from 'primereact/message';
export function QueryError({ message, retry }: { message: string; retry: () => void }) {
  return (
    <div className="query-state">
      <Message severity="error" text={message} />
      <Button label="Retry" icon="pi pi-refresh" onClick={retry} />
    </div>
  );
}
