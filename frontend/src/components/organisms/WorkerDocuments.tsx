import { useEffect, useRef, useState, type ChangeEvent } from 'react';
import { useQueryClient } from '@tanstack/react-query';
import { toast } from 'sonner';
import { Button, Surface } from '../ui/primitives';
import { api } from '../../services/api';
import { tx } from '../../i18n';

interface WorkerDocument {
  id: string;
  filename: string;
  content_type: string;
  doc_kind?: string;
  document_type?: string | null;
  created_at: string;
}

export function WorkerDocuments({
  verificationStatus,
  rejectionReason,
  defaultDocType,
  defaultDocNumber,
}: {
  verificationStatus?: string;
  rejectionReason?: string | null;
  defaultDocType?: string | null;
  defaultDocNumber?: string | null;
}) {
  const queryClient = useQueryClient();
  const [documents, setDocuments] = useState<WorkerDocument[]>([]);
  const [docType, setDocType] = useState(defaultDocType || 'Aadhaar Card');
  const [docNumber, setDocNumber] = useState(defaultDocNumber || '');
  const [busy, setBusy] = useState(false);
  const [resubmitting, setResubmitting] = useState(false);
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

  const upload = async (event: ChangeEvent<HTMLInputElement>, docKind: 'identity' | 'additional' = 'identity') => {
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
      body.append('doc_kind', docKind);
      body.append('document_type', docKind === 'identity' ? docType : 'Additional Verification');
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

  const resubmit = async () => {
    setError('');
    if (!documents.length) {
      setError(tx('Upload at least one valid verification document before resubmitting.'));
      return;
    }
    setResubmitting(true);
    try {
      const body = new FormData();
      if (docType.trim()) body.append('id_document_type', docType.trim());
      if (docNumber.trim()) body.append('id_document_number', docNumber.trim());
      await api('/worker/resubmit', { method: 'POST', body });
      await Promise.all([
        queryClient.invalidateQueries({ queryKey: ['auth-me'] }),
        queryClient.invalidateQueries({ queryKey: ['worker-dashboard'] }),
      ]);
      toast.success(tx('Documents resubmitted for Admin review.'));
    } catch (cause) {
      const message = cause instanceof Error ? cause.message : 'Could not resubmit verification.';
      setError(message);
      toast.error(message);
    } finally {
      setResubmitting(false);
    }
  };

  return <section className="screen-stack">
    <h2>{tx('Verification documents')}</h2>
    <p>{tx('Upload a PDF, JPG, JPEG, or PNG (up to 5 MB). Only you and authorized Admin reviewers can access these files.')}</p>
    {verificationStatus === 'Rejected' && (
      <Surface className="worker-verification-banner is-rejected">
        <b>{tx('Verification Rejected')}</b>
        <p>{rejectionReason || tx('Please upload clearer verification documents and resubmit for Admin approval.')}</p>
      </Surface>
    )}
    <div className="document-meta-fields">
      <label className="field">
        <span>{tx('Identity document type')}</span>
        <select value={docType} onChange={(e) => setDocType(e.target.value)}>
          <option value="Aadhaar Card">{tx('Aadhaar Card')}</option>
          <option value="PAN Card">{tx('PAN Card')}</option>
          <option value="Passport">{tx('Passport')}</option>
          <option value="Driving Licence">{tx('Driving Licence')}</option>
          <option value="Voter ID">{tx('Voter ID')}</option>
        </select>
      </label>
      <label className="field">
        <span>{tx('Identity document number')}</span>
        <input value={docNumber} onChange={(e) => setDocNumber(e.target.value)} placeholder={tx('Enter document ID number')} />
      </label>
    </div>
    <div className="document-upload-grid">
      <label className="document-upload">
        <span>{busy ? tx('Uploading…') : tx('Upload identity document')}</span>
        <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" aria-label="Upload identity document" disabled={busy} onChange={(event) => void upload(event, 'identity')} />
      </label>
      <label className="document-upload">
        <span>{busy ? tx('Uploading…') : tx('Upload additional document (optional)')}</span>
        <input type="file" accept=".pdf,.jpg,.jpeg,.png,application/pdf,image/jpeg,image/png" aria-label="Upload additional verification document" disabled={busy} onChange={(event) => void upload(event, 'additional')} />
      </label>
    </div>
    {error && <p role="alert" className="form-error">{error}</p>}
    {documents.map((document) => <Surface className="document-row" key={document.id}>
      <div>
        <b>{document.filename}</b>
        <small>{document.document_type || document.doc_kind || tx('Identity Document')} · {tx('Uploaded')} {new Date(document.created_at).toLocaleDateString()}</small>
      </div>
      <Button kind="secondary" onClick={() => void remove(document)}>{tx('Delete')}</Button>
    </Surface>)}
    {verificationStatus === 'Rejected' && (
      <Button disabled={resubmitting || !documents.length} onClick={() => void resubmit()}>
        {resubmitting ? tx('Resubmitting…') : tx('Resubmit for Verification')}
      </Button>
    )}
  </section>;
}
