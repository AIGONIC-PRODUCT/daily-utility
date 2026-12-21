import { useState, type ChangeEvent } from 'react';
import { useNavigate } from 'react-router-dom';
import { ArrowRight, Camera, Sparkles, Upload } from 'lucide-react';
import { toast } from 'sonner';
import { API_URL, getAccessToken } from '../../services/api';
import { Button, Input } from '../ui/primitives';
import { tx } from '../../i18n';
import type { DiscoveredWorker, Service } from '../../features/types';

interface DetectionResult {
  suggested_category: string;
  suggested_subcategory: string;
  observation: string;
  confirmation_prompt: string;
  disclaimer: string;
  ai_used: boolean;
  matching_services: Service[];
  available_workers: DiscoveredWorker[];
}

export function AiImageDetector({ onSelectDone }: { onSelectDone?: () => void }) {
  const navigate = useNavigate();
  const [hint, setHint] = useState('');
  const [previewUrl, setPreviewUrl] = useState('');
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState<DetectionResult | null>(null);
  const [error, setError] = useState('');

  const handleFile = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (!file) return;
    if (file.size > 5 * 1024 * 1024) {
      setError('Upload an image smaller than 5 MB.');
      return;
    }
    setPreviewUrl(URL.createObjectURL(file));
    setBusy(true);
    setError('');
    setResult(null);
    try {
      const form = new FormData();
      form.append('file', file);
      form.append('hint', hint);
      const token = getAccessToken();
      const response = await fetch(`${API_URL}/ai/detect-service`, {
        method: 'POST',
        headers: token ? { Authorization: `Bearer ${token}` } : undefined,
        body: form,
      });
      if (!response.ok) {
        const errBody = await response.json().catch(() => ({}));
        throw new Error(errBody.detail || 'Could not analyze this image.');
      }
      setResult((await response.json()) as DetectionResult);
      toast.success('Preliminary service suggestion ready.');
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : 'Could not analyze this image.');
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="ai-image-detector">
      <p className="detector-intro">
        {tx('Upload a photo of a leak, switchboard, AC unit, or cleaning area. Our AI will suggest the closest service category for your confirmation.')}
      </p>
      <Input
        label="Optional note about the issue"
        placeholder="e.g., Water dripping under kitchen sink"
        value={hint}
        onChange={(e) => setHint(e.target.value)}
      />
      <label className="document-upload detector-dropzone">
        <span><Camera size={18} /> {busy ? tx('Analyzing photo…') : tx('Choose household issue photo (JPG, PNG, WebP)')}</span>
        <input type="file" accept=".jpg,.jpeg,.png,.webp,image/jpeg,image/png,image/webp" disabled={busy} onChange={(e) => void handleFile(e)} />
      </label>

      {previewUrl && (
        <div className="detector-preview">
          <img src={previewUrl} alt="Uploaded household issue preview" />
        </div>
      )}
      {error && <p role="alert" className="form-error">{error}</p>}

      {result && (
        <div className="detector-result surface">
          <div className="detector-badge">
            <Sparkles size={15} />
            <span>{tx(result.suggested_category)} · {tx(result.suggested_subcategory)}</span>
          </div>
          <p><b>{result.observation}</b></p>
          <p>{result.confirmation_prompt}</p>
          <small className="detector-disclaimer">{result.disclaimer}</small>
          <div className="detector-actions">
            <Button
              onClick={() => {
                onSelectDone?.();
                navigate(`/services?category=${encodeURIComponent(result.suggested_category)}&subcategory=${encodeURIComponent(result.suggested_subcategory)}`);
              }}
            >
              {tx('Confirm & view professionals')} <ArrowRight size={15} />
            </Button>
          </div>
          {result.available_workers.length > 0 && (
            <div className="detector-workers">
              <small>{result.available_workers.length} {tx('verified professionals available in this category')}</small>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
