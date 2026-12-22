import { useEffect, useState, type FormEvent } from 'react';
import { Building2, Download, Megaphone, Percent, ShieldAlert, Trash2 } from 'lucide-react';
import { Bar, BarChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts';
import { toast } from 'sonner';
import { api } from '../../services/api';
import { Button, Input, Status, Surface } from '../ui/primitives';

interface Branch { id: string; name: string; city: string; address: string; phone: string; manager_name: string }
interface Campaign { id: string; title: string; subtitle: string; badge: string; discount_text: string; target_category?: string | null }
interface ComplaintItem { id: string; booking_id?: string | null; reporter: string; kind: string; category: string; severity: string; description: string; ai_classification: string; status: string; resolution_note?: string | null }
interface PayoutItem { id: string; worker_name: string; gross_amount: number; commission_amount: number; net_amount: number; status: string; reference_note: string }
interface ExpiringDoc { id: string; worker_name: string; filename: string; expiry_date: string }

const money = (v: number) => `₹${v.toLocaleString('en-IN')}`;

export function AgencyAdminExtras({ analytics }: { analytics: {
  customers_total?: number;
  workers_total?: number;
  agencies_total?: number;
  bookings_total: number;
  pending_total?: number;
  completed_total: number;
  cancelled_total?: number;
  active_workers: number;
  daily_revenue?: number;
  monthly_revenue?: number;
  yearly_revenue?: number;
  paid_revenue: number;
  platform_commission?: number;
  commission_rate?: number;
  refunds_total_inr?: number;
  refunds_count?: number;
  bookings_by_day: Array<{ day: string; bookings: number }>;
  location_demand?: Array<{ location: string; bookings: number }>;
  top_rated_workers?: Array<{ id: string; name: string; category: string; rating: number; reviews: number }>;
} }) {
  const [branches, setBranches] = useState<Branch[]>([]);
  const [campaigns, setCampaigns] = useState<Campaign[]>([]);
  const [complaints, setComplaints] = useState<ComplaintItem[]>([]);
  const [payouts, setPayouts] = useState<PayoutItem[]>([]);
  const [expiringDocs, setExpiringDocs] = useState<ExpiringDoc[]>([]);
  const [commissionRate, setCommissionRate] = useState('10');
  const [gstRate, setGstRate] = useState('0');

  const [bName, setBName] = useState('');
  const [bCity, setBCity] = useState('');
  const [bAddr, setBAddr] = useState('');

  const [cTitle, setCTitle] = useState('');
  const [cSub, setCSub] = useState('');
  const [cBadge, setCBadge] = useState('OFFER');
  const [cDiscount, setCDiscount] = useState('Save ₹100');

  const refresh = async () => {
    const [br, camp, comp, pay, docs, cfg] = await Promise.all([
      api<Branch[]>('/agency/branches').catch(() => []),
      api<Campaign[]>('/agency/campaigns').catch(() => []),
      api<ComplaintItem[]>('/agency/complaints').catch(() => []),
      api<PayoutItem[]>('/agency/payouts').catch(() => []),
      api<ExpiringDoc[]>('/agency/expiring-documents').catch(() => []),
      api<{ commission_percent: number; gst_percent: number }>('/agency/settings').catch(() => ({ commission_percent: 10, gst_percent: 0 })),
    ]);
    setBranches(br);
    setCampaigns(camp);
    setComplaints(comp);
    setPayouts(pay);
    setExpiringDocs(docs);
    setCommissionRate(String(cfg.commission_percent));
    setGstRate(String(cfg.gst_percent));
  };

  useEffect(() => {
    void refresh();
  }, []);

  const exportCsv = () => {
    const rows = [
      ['Metric', 'Value'],
      ['Customers', String(analytics.customers_total ?? 0)],
      ['Workers', String(analytics.workers_total ?? 0)],
      ['Active Workers', String(analytics.active_workers)],
      ['Total Bookings', String(analytics.bookings_total)],
      ['Completed Bookings', String(analytics.completed_total)],
      ['Cancelled Bookings', String(analytics.cancelled_total ?? 0)],
      ['Paid Revenue INR', String(analytics.paid_revenue)],
      ['Platform Commission INR', String(analytics.platform_commission ?? 0)],
      ['Refunds INR', String(analytics.refunds_total_inr ?? 0)],
    ];
    const blob = new Blob([rows.map((r) => r.join(',')).join('\r\n')], { type: 'text/csv;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `daily-utility-admin-report-${new Date().toISOString().slice(0, 10)}.csv`;
    a.click();
    window.setTimeout(() => URL.revokeObjectURL(url), 1000);
  };

  const addBranch = async (e: FormEvent) => {
    e.preventDefault();
    await api('/agency/branches', { method: 'POST', body: { name: bName, city: bCity, address: bAddr } });
    setBName(''); setBCity(''); setBAddr('');
    await refresh();
    toast.success('Branch added.');
  };

  const addCampaign = async (e: FormEvent) => {
    e.preventDefault();
    await api('/agency/campaigns', { method: 'POST', body: { title: cTitle, subtitle: cSub, badge: cBadge, discount_text: cDiscount } });
    setCTitle(''); setCSub('');
    await refresh();
    toast.success('Promotional campaign published.');
  };

  const saveSettings = async (e: FormEvent) => {
    e.preventDefault();
    await api('/agency/settings', { method: 'PATCH', body: { commission_percent: Number(commissionRate), gst_percent: Number(gstRate) } });
    toast.success('Commission & GST settings saved.');
  };

  return (
    <div className="admin-extras-stack">
      <Surface className="analytics-chart-card">
        <div className="section-header">
          <div>
            <span className="eyebrow">MARKETPLACE ANALYTICS</span>
            <h2>Bookings, Revenue & Commission</h2>
          </div>
          <Button kind="secondary" onClick={exportCsv}><Download size={15} /> Export CSV</Button>
        </div>

        <div className="earnings-mini-grid">
          <div><small>Customers</small><b>{analytics.customers_total ?? 0}</b></div>
          <div><small>Total Workers</small><b>{analytics.workers_total ?? 0}</b></div>
          <div><small>Cancelled</small><b>{analytics.cancelled_total ?? 0}</b></div>
          <div><small>Daily Revenue</small><b>{money(analytics.daily_revenue ?? 0)}</b></div>
          <div><small>Monthly Revenue</small><b>{money(analytics.monthly_revenue ?? 0)}</b></div>
          <div><small>Platform Commission ({analytics.commission_rate ?? 10}%)</small><b>{money(analytics.platform_commission ?? 0)}</b></div>
          <div><small>Refunds ({analytics.refunds_count ?? 0})</small><b>{money(analytics.refunds_total_inr ?? 0)}</b></div>
          <div><small>Yearly Revenue</small><b>{money(analytics.yearly_revenue ?? analytics.paid_revenue)}</b></div>
        </div>

        {analytics.bookings_by_day.length > 0 && (
          <div style={{ width: '100%', height: 220, marginTop: 18 }}>
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={analytics.bookings_by_day}>
                <XAxis dataKey="day" stroke="currentColor" fontSize={11} />
                <YAxis stroke="currentColor" fontSize={11} allowDecimals={false} />
                <Tooltip />
                <Bar dataKey="bookings" fill="var(--color-primary)" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        )}

        {Boolean(analytics.location_demand?.length) && (
          <div className="demand-pills-row">
            {analytics.location_demand?.map((loc) => (
              <span className="sample-label" key={loc.location}>{loc.location}: {loc.bookings}</span>
            ))}
          </div>
        )}
      </Surface>

      <div className="two-column">
        <Surface>
          <span className="eyebrow">PLATFORM RATES</span>
          <h2><Percent size={17} /> Commission & GST Configuration</h2>
          <form className="sheet-form" onSubmit={(e) => void saveSettings(e)}>
            <Input label="Platform commission (%)" type="number" min="0" max="50" step="0.5" value={commissionRate} onChange={(e) => setCommissionRate(e.target.value)} />
            <Input label="GST (%)" type="number" min="0" max="28" step="0.5" value={gstRate} onChange={(e) => setGstRate(e.target.value)} />
            <Button type="submit">Save platform rates</Button>
          </form>
        </Surface>

        <Surface>
          <span className="eyebrow">WORKER BANK PAYOUTS</span>
          <h2>Payout Approvals</h2>
          {payouts.length === 0 ? <small>No pending worker payout requests.</small> : (
            <ul className="refund-history">
              {payouts.map((p) => (
                <li key={p.id}>
                  <span><b>{p.worker_name} · {money(p.net_amount)}</b><small>Gross {money(p.gross_amount)} · Fee {money(p.commission_amount)}</small></span>
                  <div className="review-actions">
                    <Status value={p.status} />
                    {p.status === 'requested' && (
                      <Button kind="secondary" onClick={() => void api(`/agency/payouts/${p.id}`, { method: 'PATCH', body: { status: 'paid', reference_note: 'Bank transfer settled' } }).then(refresh)}>Mark paid</Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Surface>
      </div>

      <div className="two-column">
        <Surface>
          <span className="eyebrow">DISPUTES & SUPPORT</span>
          <h2><ShieldAlert size={17} /> Complaints & Disputes</h2>
          {complaints.length === 0 ? <small>No complaints or disputes reported.</small> : (
            <ul className="refund-history">
              {complaints.map((c) => (
                <li key={c.id}>
                  <span>
                    <b>{c.reporter} · {c.ai_classification}</b>
                    <small>{c.description}</small>
                  </span>
                  <div className="review-actions">
                    <Status value={c.status} />
                    {c.status !== 'resolved' && (
                      <Button kind="secondary" onClick={() => void api(`/agency/complaints/${c.id}`, { method: 'PATCH', body: { status: 'resolved', resolution_note: 'Resolved by agency admin' } }).then(refresh)}>Resolve</Button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </Surface>

        <Surface>
          <span className="eyebrow">COMPLIANCE</span>
          <h2>Expiring Worker Documents</h2>
          {expiringDocs.length === 0 ? <small>No worker documents expiring within 30 days.</small> : (
            <ul className="refund-history">
              {expiringDocs.map((d) => (
                <li key={d.id}>
                  <span><b>{d.worker_name}</b><small>{d.filename} · Expires {new Date(d.expiry_date).toLocaleDateString()}</small></span>
                  <Status value="pending" />
                </li>
              ))}
            </ul>
          )}
        </Surface>
      </div>

      <div className="two-column">
        <Surface>
          <span className="eyebrow">NETWORK HUBS</span>
          <h2><Building2 size={17} /> Agency Branches</h2>
          <form className="sheet-form" onSubmit={(e) => void addBranch(e)}>
            <Input label="Branch name" required value={bName} onChange={(e) => setBName(e.target.value)} />
            <Input label="City" required value={bCity} onChange={(e) => setBCity(e.target.value)} />
            <Input label="Address" value={bAddr} onChange={(e) => setBAddr(e.target.value)} />
            <Button kind="secondary" type="submit">Add branch</Button>
          </form>
          {branches.map((b) => (
            <div className="cart-item-row" key={b.id} style={{ marginTop: 10 }}>
              <div><b>{b.name} ({b.city})</b><small>{b.address}</small></div>
              <Button kind="quiet" onClick={() => void api(`/agency/branches/${b.id}`, { method: 'DELETE' }).then(refresh)}><Trash2 size={14} /></Button>
            </div>
          ))}
        </Surface>

        <Surface>
          <span className="eyebrow">SERVICE OFFERS</span>
          <h2><Megaphone size={17} /> Promotional Campaigns</h2>
          <form className="sheet-form" onSubmit={(e) => void addCampaign(e)}>
            <Input label="Campaign title" required value={cTitle} onChange={(e) => setCTitle(e.target.value)} />
            <Input label="Subtitle" value={cSub} onChange={(e) => setCSub(e.target.value)} />
            <div className="profile-edit-grid">
              <Input label="Badge" value={cBadge} onChange={(e) => setCBadge(e.target.value)} />
              <Input label="Discount text" value={cDiscount} onChange={(e) => setCDiscount(e.target.value)} />
            </div>
            <Button kind="secondary" type="submit">Publish offer</Button>
          </form>
          {campaigns.map((c) => (
            <div className="cart-item-row" key={c.id} style={{ marginTop: 10 }}>
              <div><b>{c.title}</b><small>{c.badge} · {c.discount_text}</small></div>
              <Button kind="quiet" onClick={() => void api(`/agency/campaigns/${c.id}`, { method: 'DELETE' }).then(refresh)}><Trash2 size={14} /></Button>
            </div>
          ))}
        </Surface>
      </div>
    </div>
  );
}
