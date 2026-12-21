import { type ReactNode, useEffect, useState } from 'react';
import { ArrowLeft, BriefcaseBusiness, Eye, FileSpreadsheet, FileText, Search, Users } from 'lucide-react';
import { useNavigate } from 'react-router-dom';
import { toast } from 'sonner';
import type { User } from '../../features/types';
import { tx } from '../../i18n';
import { api, download } from '../../services/api';
import { Button, Status, Surface } from '../ui/primitives';

type CustomerReportRow = {
  id: string;
  name: string;
  email: string;
  mobile: string;
  verification_status: string;
  account_status: string;
  created_at: string;
};

type WorkerReportRow = {
  id: string;
  name: string;
  email: string;
  mobile: string;
  service_category: string;
  verification_status: string;
  approval_status: string;
  availability_status: string;
  account_status: string;
  created_at: string;
};

type ReportResponse<T> = {
  total: number;
  generated_at: string;
  records: T[];
};

type ReportCardSpec = {
  key: 'users' | 'workers';
  title: string;
  description: string;
  icon: ReactNode;
  viewPath: string;
  excelPath: string;
  excelFilename: string;
  pdfPath: string;
  pdfFilename: string;
};

const REPORT_CARDS: ReportCardSpec[] = [
  {
    key: 'users',
    title: 'User Reports',
    description: 'View and download registered customer details.',
    icon: <Users size={24} />,
    viewPath: '/admin/reports/users',
    excelPath: '/agency/reports/users/export?format=xlsx',
    excelFilename: 'User_Report.xlsx',
    pdfPath: '/agency/reports/users/export?format=pdf',
    pdfFilename: 'User_Report.pdf',
  },
  {
    key: 'workers',
    title: 'Worker Reports',
    description: 'View and download registered worker details.',
    icon: <BriefcaseBusiness size={24} />,
    viewPath: '/admin/reports/workers',
    excelPath: '/agency/reports/workers/export?format=xlsx',
    excelFilename: 'Worker_Report.xlsx',
    pdfPath: '/agency/reports/workers/export?format=pdf',
    pdfFilename: 'Worker_Report.pdf',
  },
];

function formatDate(iso: string): string {
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return '—';
  return parsed.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
}

function useReportDownload() {
  const [downloadingKey, setDownloadingKey] = useState('');

  const triggerDownload = async (key: string, path: string, filename: string) => {
    if (downloadingKey) return;
    setDownloadingKey(key);
    try {
      await download(path, filename);
      toast.success(tx(`Downloaded ${filename}`));
    } catch (cause) {
      toast.error(cause instanceof Error ? cause.message : tx('Could not download report.'));
    } finally {
      setDownloadingKey('');
    }
  };

  return { downloadingKey, triggerDownload };
}

export function AdminUserManagement(_props: { user?: User | null }) {
  const navigate = useNavigate();
  const { downloadingKey, triggerDownload } = useReportDownload();

  return (
    <div className="screen-stack">
      <header className="page-title">
        <span className="eyebrow">{tx('ADMIN REPORTS')}</span>
        <h1>{tx('Account management')}</h1>
        <p>{tx('View and download registered customer and worker reports.')}</p>
      </header>

      <div className="report-cards-grid">
        {REPORT_CARDS.map((card) => (
          <Surface className={`report-card report-card-${card.key}`} key={card.key}>
            <div className="report-card-head">
              <span className={`report-card-icon is-${card.key}`} aria-hidden="true">
                {card.icon}
              </span>
              <div>
                <h2>{tx(card.title)}</h2>
                <p>{tx(card.description)}</p>
              </div>
            </div>
            <div className="report-actions">
              <Button type="button" onClick={() => navigate(card.viewPath)}>
                <Eye size={16} />
                {tx('View Report')}
              </Button>
              <Button
                type="button"
                kind="secondary"
                disabled={downloadingKey === `${card.key}-xlsx`}
                onClick={() => void triggerDownload(`${card.key}-xlsx`, card.excelPath, card.excelFilename)}
              >
                <FileSpreadsheet size={16} />
                {downloadingKey === `${card.key}-xlsx` ? tx('Downloading…') : tx('Download Excel')}
              </Button>
              <Button
                type="button"
                kind="secondary"
                disabled={downloadingKey === `${card.key}-pdf`}
                onClick={() => void triggerDownload(`${card.key}-pdf`, card.pdfPath, card.pdfFilename)}
              >
                <FileText size={16} />
                {downloadingKey === `${card.key}-pdf` ? tx('Downloading…') : tx('Download PDF')}
              </Button>
            </div>
          </Surface>
        ))}
      </div>
    </div>
  );
}

type ColumnDef<T> = {
  header: string;
  render: (row: T) => ReactNode;
};

type ReportTableScreenProps<T extends { id: string; name: string; email: string; mobile: string }> = {
  eyebrow: string;
  title: string;
  subtitle: string;
  totalLabel: string;
  emptyTitle: string;
  endpoint: string;
  exportKeyPrefix: string;
  excelPath: string;
  excelFilename: string;
  pdfPath: string;
  pdfFilename: string;
  columns: ColumnDef<T>[];
  searchFilter?: (row: T, needle: string) => boolean;
};

function ReportTableScreen<T extends { id: string; name: string; email: string; mobile: string }>({
  eyebrow,
  title,
  subtitle,
  totalLabel,
  emptyTitle,
  endpoint,
  exportKeyPrefix,
  excelPath,
  excelFilename,
  pdfPath,
  pdfFilename,
  columns,
  searchFilter,
}: ReportTableScreenProps<T>) {
  const navigate = useNavigate();
  const [rows, setRows] = useState<T[]>([]);
  const [totalCount, setTotalCount] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState('');
  const [retryToken, setRetryToken] = useState(0);
  const [query, setQuery] = useState('');
  const { downloadingKey, triggerDownload } = useReportDownload();

  useEffect(() => {
    let active = true;
    setLoading(true);
    setError('');
    api<ReportResponse<T>>(endpoint)
      .then((res) => {
        if (!active) return;
        const records = res.records || [];
        setRows(records);
        setTotalCount(typeof res.total === 'number' ? res.total : records.length);
      })
      .catch((cause: unknown) => {
        if (active) setError(cause instanceof Error ? cause.message : tx('Could not load report records.'));
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [endpoint, retryToken]);

  const needle = query.trim().toLowerCase();
  const filteredRows = !needle
    ? rows
    : rows.filter((row) =>
        searchFilter
          ? searchFilter(row, needle)
          : `${row.id} ${row.name} ${row.email} ${row.mobile}`.toLowerCase().includes(needle),
      );

  return (
    <div className="screen-stack">
      <div className="report-back-row">
        <Button type="button" kind="secondary" onClick={() => navigate('/admin/users')}>
          <ArrowLeft size={16} />
          {tx('Back to Account management')}
        </Button>
      </div>

      <header className="page-title">
        <span className="eyebrow">{tx(eyebrow)}</span>
        <h1>{tx(title)}</h1>
        <p>{tx(subtitle)}</p>
      </header>

      <Surface className="report-toolbar">
        <div className="report-toolbar-top">
          <div className="report-count-badge" role="status">
            <span>{tx(totalLabel)}:</span>
            <strong>{loading ? '…' : error ? '—' : totalCount}</strong>
          </div>
          <div className="report-toolbar-actions">
            <Button
              type="button"
              kind="secondary"
              disabled={downloadingKey === `${exportKeyPrefix}-xlsx`}
              onClick={() => void triggerDownload(`${exportKeyPrefix}-xlsx`, excelPath, excelFilename)}
            >
              <FileSpreadsheet size={16} />
              {downloadingKey === `${exportKeyPrefix}-xlsx` ? tx('Downloading…') : tx('Download Excel')}
            </Button>
            <Button
              type="button"
              kind="secondary"
              disabled={downloadingKey === `${exportKeyPrefix}-pdf`}
              onClick={() => void triggerDownload(`${exportKeyPrefix}-pdf`, pdfPath, pdfFilename)}
            >
              <FileText size={16} />
              {downloadingKey === `${exportKeyPrefix}-pdf` ? tx('Downloading…') : tx('Download PDF')}
            </Button>
          </div>
        </div>

        <label className="search-wrap catalog-search">
          <Search size={17} aria-hidden="true" />
          <span className="sr-only">{tx('Search by name, email, or mobile')}</span>
          <input
            aria-label={tx('Search by name, email, or mobile')}
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder={tx('Search by name, email, or mobile')}
          />
        </label>
      </Surface>

      {loading ? (
        <Surface className="report-state-box">
          <p role="status">{tx('Loading report records…')}</p>
        </Surface>
      ) : error ? (
        <Surface className="report-state-box">
          <p role="alert" className="form-error">{error}</p>
          <Button type="button" kind="secondary" onClick={() => setRetryToken((n) => n + 1)}>
            {tx('Retry')}
          </Button>
        </Surface>
      ) : filteredRows.length ? (
        <Surface className="report-table-surface">
          <div className="report-table-wrap">
            <table className="report-table">
              <thead>
                <tr>
                  {columns.map((col) => (
                    <th key={col.header} scope="col">{tx(col.header)}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {filteredRows.map((row) => (
                  <tr key={row.id}>
                    {columns.map((col) => (
                      <td key={col.header}>{col.render(row)}</td>
                    ))}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </Surface>
      ) : (
        <Surface className="empty-state report-empty-state">
          <h3>{tx(rows.length ? 'No matching records' : emptyTitle)}</h3>
          <p>{tx(rows.length ? 'Try another name, email address, or mobile number.' : 'Records will appear here automatically after registration.')}</p>
        </Surface>
      )}
    </div>
  );
}

export function AdminUserReports() {
  return (
    <ReportTableScreen<CustomerReportRow>
      eyebrow="CUSTOMER DIRECTORY REPORT"
      title="User Reports"
      subtitle="Registered customer accounts from the database."
      totalLabel="Total registered users"
      emptyTitle="No customers registered yet"
      endpoint="/agency/reports/users"
      exportKeyPrefix="users-view"
      excelPath="/agency/reports/users/export?format=xlsx"
      excelFilename="User_Report.xlsx"
      pdfPath="/agency/reports/users/export?format=pdf"
      pdfFilename="User_Report.pdf"
      columns={[
        { header: 'User ID', render: (row) => <span className="report-id-cell">{row.id}</span> },
        { header: 'Full name', render: (row) => <strong>{row.name}</strong> },
        { header: 'Email address', render: (row) => <span className="report-wrap-cell">{row.email || '—'}</span> },
        { header: 'Mobile number', render: (row) => row.mobile },
        { header: 'Verification status', render: (row) => <Status value={row.verification_status.replaceAll(' ', '_')} /> },
        { header: 'Account status', render: (row) => <Status value={row.account_status} /> },
        { header: 'Registration date', render: (row) => formatDate(row.created_at) },
      ]}
    />
  );
}

export function AdminWorkerReports() {
  return (
    <ReportTableScreen<WorkerReportRow>
      eyebrow="WORKER DIRECTORY REPORT"
      title="Worker Reports"
      subtitle="Registered worker accounts and service capabilities from the database."
      totalLabel="Total registered workers"
      emptyTitle="No workers registered yet"
      endpoint="/agency/reports/workers"
      exportKeyPrefix="workers-view"
      excelPath="/agency/reports/workers/export?format=xlsx"
      excelFilename="Worker_Report.xlsx"
      pdfPath="/agency/reports/workers/export?format=pdf"
      pdfFilename="Worker_Report.pdf"
      searchFilter={(row, needle) =>
        `${row.id} ${row.name} ${row.email} ${row.mobile} ${row.service_category}`.toLowerCase().includes(needle)
      }
      columns={[
        { header: 'Worker ID', render: (row) => <span className="report-id-cell">{row.id}</span> },
        { header: 'Full name', render: (row) => <strong>{row.name}</strong> },
        { header: 'Email address', render: (row) => <span className="report-wrap-cell">{row.email || '—'}</span> },
        { header: 'Mobile number', render: (row) => row.mobile },
        { header: 'Service category', render: (row) => row.service_category },
        { header: 'Verification status', render: (row) => <Status value={row.verification_status.replaceAll(' ', '_')} /> },
        { header: 'Admin approval', render: (row) => <Status value={row.approval_status} /> },
        { header: 'Availability status', render: (row) => <Status value={row.availability_status} /> },
        { header: 'Registration date', render: (row) => formatDate(row.created_at) },
      ]}
    />
  );
}
