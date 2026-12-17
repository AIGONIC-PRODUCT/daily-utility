import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { toast } from 'sonner';
import { Button, Surface } from '../ui/primitives';
import { api } from '../../services/api';

interface WorkerDocument {
  id: string;
  filename: string;
  content_type: string;
  created_at: string;
}

export function WorkerDocuments() {
  const [documents, setDocuments] = useState<WorkerDocument[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const mutatedRef = useRef(false);

  useEffect(() => {
    let active = true;
    api<WorkerDocument[]>('/worker/documents')
      .then((rows) => {
        if (active && !mutatedRef.current) setDocuments(rows);
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : 'Could not load documents.');
      });
    return () => { active = false; };
  }, []);

  const upload = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setError('Choose a document smaller than 5 MB.');
      event.target.value = '';
      return;
    }
    setBusy(true);
    setError('');
    try {
      const body = new FormData();
      body.append('file', file);
      const created = await api<WorkerDocument>('/worker/document', { method: 'POST', body });
      mutatedRef.current = true;
      if (created?.id) {
        setDocuments((current) => [created, ...current.filter((item) => item.id !== created.id)]);
      } else {
        setDocuments(await api<WorkerDocument[]>('/worker/documents'));
      }
      toast.success('Document uploaded for private agency review.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not upload this document.';
      setError(message);
      toast.error(message);
    } finally {
      setBusy(false);
      event.target.value = '';
    }
  };

  const remove = async (document: WorkerDocument) => {
    setError('');
    try {
      await api(`/worker/documents/${document.id}`, { method: 'DELETE' });
      mutatedRef.current = true;
      setDocuments((current) => current.filter((item) => item.id !== document.id));
      toast.success('Document deleted.');
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not delete this document.';
      setError(message);
      toast.error(message);
    }
  };

  return <section className="screen-stack">
    <h2>Verification documents</h2>
    <p>Upload a PDF, JPG, or PNG (up to 5 MB). Only you and authorized agency reviewers can access these files. You can delete an upload at any time.</p>
    <label className="document-upload">
      <span>{busy ? 'Uploading…' : 'Choose identity document'}</span>
      <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" aria-label="Upload identity document" disabled={busy} onChange={(event) => void upload(event)} />
    </label>
    {error && <p role="alert" className="form-error">{error}</p>}
    {documents.map((document) => <Surface className="document-row" key={document.id}>
      <div><b>{document.filename}</b><small>Uploaded {new Date(document.created_at).toLocaleDateString()}</small></div>
      <Button kind="secondary" onClick={() => void remove(document)}>Delete</Button>
    </Surface>)}
  </section>;
}
