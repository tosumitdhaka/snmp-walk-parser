import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  AlertTriangle,
  Download,
  FileCode2,
  Info,
  KeyRound,
  Loader2,
  RefreshCw,
  RotateCcw,
  Save,
  SlidersHorizontal,
  Undo2,
} from 'lucide-react';
import { useWorkbench } from '../context/WorkbenchContext';
import { telemetryStore } from '../context/telemetryStore';
import { api } from '../lib/api';
import {
  downloadTextFile,
  evaluatePasswordStrength,
  validateRemoteSourceUrl,
} from '../lib/workbench';
import { SecretInput, StatusLabel, SwitchToggle } from '../components/UiPrimitives';

type SettingsSection = 'runtime' | 'mibs' | 'security' | 'system';

interface SavedPrefsSnapshot {
  autoStartSimulator: boolean;
  autoStartTrapReceiver: boolean;
  sessionTimeoutSec: number;
  mibAutoFetch: boolean;
  mibPermissiveMode: boolean;
  mibUploadMaxFiles: number;
  mibUploadMaxTotalMb: number;
  mibUploadMaxFileMb: number;
  overviewRefreshSec: number;
  overviewEventLimit: number;
  remoteSourcesText: string;
}

export const SettingsWorkspace: React.FC = () => {
  const { meta, username, notify, confirm, refreshLiveState, invalidateLocalSession } =
    useWorkbench();

  const [activeSection, setActiveSection] = useState<SettingsSection>('runtime');

  // Credentials form
  const [currentPassword, setCurrentPassword] = useState('');
  const [nextPassword, setNextPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [savingAuth, setSavingAuth] = useState(false);

  // App settings form
  const [loadingApp, setLoadingApp] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [savingApp, setSavingApp] = useState(false);
  const [autoStartSimulator, setAutoStartSimulator] = useState(false);
  const [autoStartTrapReceiver, setAutoStartTrapReceiver] = useState(false);
  const [sessionTimeoutSec, setSessionTimeoutSec] = useState(86400);
  const [mibAutoFetch, setMibAutoFetch] = useState(false);
  const [mibPermissiveMode, setMibPermissiveMode] = useState(false);
  const [mibUploadMaxFiles, setMibUploadMaxFiles] = useState(500);
  const [mibUploadMaxTotalMb, setMibUploadMaxTotalMb] = useState(128);
  const [mibUploadMaxFileMb, setMibUploadMaxFileMb] = useState(16);
  const [overviewRefreshSec, setOverviewRefreshSec] = useState(5);
  const [overviewEventLimit, setOverviewEventLimit] = useState(8);
  const [remoteSourcesText, setRemoteSourcesText] = useState('');
  const [savedPrefs, setSavedPrefs] = useState<SavedPrefsSnapshot | null>(null);
  const [restartRequired, setRestartRequired] = useState(false);
  const [resettingStats, setResettingStats] = useState(false);
  const [exportingStats, setExportingStats] = useState(false);

  const applyPrefsSnapshot = useCallback((snapshot: SavedPrefsSnapshot) => {
    setAutoStartSimulator(snapshot.autoStartSimulator);
    setAutoStartTrapReceiver(snapshot.autoStartTrapReceiver);
    setSessionTimeoutSec(snapshot.sessionTimeoutSec);
    setMibAutoFetch(snapshot.mibAutoFetch);
    setMibPermissiveMode(snapshot.mibPermissiveMode);
    setMibUploadMaxFiles(snapshot.mibUploadMaxFiles);
    setMibUploadMaxTotalMb(snapshot.mibUploadMaxTotalMb);
    setMibUploadMaxFileMb(snapshot.mibUploadMaxFileMb);
    setOverviewRefreshSec(snapshot.overviewRefreshSec);
    setOverviewEventLimit(snapshot.overviewEventLimit);
    setRemoteSourcesText(snapshot.remoteSourcesText);
  }, []);

  const loadSettings = useCallback(async () => {
    setLoadingApp(true);
    setLoadError(null);
    try {
      const cfg = await api.getAppSettings();
      const nextSnapshot: SavedPrefsSnapshot = {
        autoStartSimulator: Boolean(cfg.auto_start_simulator),
        autoStartTrapReceiver: Boolean(cfg.auto_start_trap_receiver),
        sessionTimeoutSec: Number(cfg.session_timeout || 86400),
        mibAutoFetch: Boolean(cfg.mib_auto_fetch),
        mibPermissiveMode: Boolean(cfg.mib_permissive_mode),
        mibUploadMaxFiles: Number(cfg.mib_upload_max_files ?? 500),
        mibUploadMaxTotalMb: Number(cfg.mib_upload_max_total_mb ?? 128),
        mibUploadMaxFileMb: Number(cfg.mib_upload_max_file_mb ?? 16),
        overviewRefreshSec: Number(cfg.overview_refresh_interval_seconds ?? 5),
        overviewEventLimit: Number(cfg.overview_event_limit ?? 8),
        remoteSourcesText: (cfg.mib_remote_sources || []).join('\n'),
      };
      applyPrefsSnapshot(nextSnapshot);
      setSavedPrefs(nextSnapshot);
      setRestartRequired(Boolean(cfg.restart_required));
    } catch (err) {
      const msg = err instanceof Error ? err.message : 'Failed to load application settings';
      setLoadError(msg);
      notify(msg, 'error');
    } finally {
      setLoadingApp(false);
    }
  }, [applyPrefsSnapshot, notify]);

  useEffect(() => {
    void loadSettings();
  }, [loadSettings]);

  const remoteSourceErrors = useMemo(() => {
    const lines = remoteSourcesText
      .split(/\r?\n/)
      .map((s) => s.trim())
      .filter(Boolean);
    return lines.map((line) => validateRemoteSourceUrl(line)).filter((e): e is string => Boolean(e));
  }, [remoteSourcesText]);

  const uploadLimitError = useMemo(() => {
    if (!Number.isFinite(mibUploadMaxFiles) || mibUploadMaxFiles < 1 || mibUploadMaxFiles > 2000) {
      return 'Max upload files per batch must be between 1 and 2000.';
    }
    if (!Number.isFinite(mibUploadMaxTotalMb) || mibUploadMaxTotalMb < 1 || mibUploadMaxTotalMb > 512) {
      return 'Max upload batch size must be between 1 and 512 MiB.';
    }
    if (!Number.isFinite(mibUploadMaxFileMb) || mibUploadMaxFileMb < 1 || mibUploadMaxFileMb > 64) {
      return 'Max per-file upload size must be between 1 and 64 MiB.';
    }
    if (mibUploadMaxFileMb > mibUploadMaxTotalMb) {
      return 'Per-file size limit cannot exceed the total batch size limit.';
    }
    return null;
  }, [mibUploadMaxFiles, mibUploadMaxTotalMb, mibUploadMaxFileMb]);

  const isRuntimeDirty = useMemo(() => {
    if (!savedPrefs) return false;
    return (
      autoStartSimulator !== savedPrefs.autoStartSimulator ||
      autoStartTrapReceiver !== savedPrefs.autoStartTrapReceiver ||
      sessionTimeoutSec !== savedPrefs.sessionTimeoutSec ||
      overviewRefreshSec !== savedPrefs.overviewRefreshSec ||
      overviewEventLimit !== savedPrefs.overviewEventLimit
    );
  }, [
    savedPrefs,
    autoStartSimulator,
    autoStartTrapReceiver,
    sessionTimeoutSec,
    overviewRefreshSec,
    overviewEventLimit,
  ]);

  const isMibsDirty = useMemo(() => {
    if (!savedPrefs) return false;
    return (
      mibAutoFetch !== savedPrefs.mibAutoFetch ||
      mibPermissiveMode !== savedPrefs.mibPermissiveMode ||
      mibUploadMaxFiles !== savedPrefs.mibUploadMaxFiles ||
      mibUploadMaxTotalMb !== savedPrefs.mibUploadMaxTotalMb ||
      mibUploadMaxFileMb !== savedPrefs.mibUploadMaxFileMb ||
      remoteSourcesText !== savedPrefs.remoteSourcesText
    );
  }, [
    savedPrefs,
    mibAutoFetch,
    mibPermissiveMode,
    mibUploadMaxFiles,
    mibUploadMaxTotalMb,
    mibUploadMaxFileMb,
    remoteSourcesText,
  ]);

  const isPrefsDirty = isRuntimeDirty || isMibsDirty;

  const passwordStrength = useMemo(
    () => evaluatePasswordStrength(nextPassword),
    [nextPassword]
  );

  const handleDiscardPrefs = () => {
    if (!savedPrefs) return;
    applyPrefsSnapshot(savedPrefs);
  };

  const handleSaveCredentials = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!currentPassword) {
      notify('Enter your current password to confirm credential changes', 'warning');
      return;
    }
    if (!nextPassword || nextPassword.length < 6) {
      notify('New password must be at least 6 characters long', 'warning');
      return;
    }
    if (nextPassword !== confirmPassword) {
      notify('New password and confirmation do not match', 'error');
      return;
    }

    setSavingAuth(true);
    try {
      const res = await api.updateCredentials({
        current_password: currentPassword,
        username,
        password: nextPassword,
      });
      notify(res.message || 'Credentials updated. Please sign in again.', 'success');
      setCurrentPassword('');
      setNextPassword('');
      setConfirmPassword('');
      // Backend already invalidates all tokens and emits WS reauth_required; clear local session without redundant /logout
      invalidateLocalSession();
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to update credentials', 'error');
    } finally {
      setSavingAuth(false);
    }
  };

  const handleSaveAppSettings = async (e: React.FormEvent) => {
    e.preventDefault();
    if (loadError) return;
    if (sessionTimeoutSec < 60 || sessionTimeoutSec > 86400 || !Number.isFinite(sessionTimeoutSec)) {
      notify('Session timeout must be between 60 and 86400 seconds', 'warning');
      return;
    }
    if (uploadLimitError) {
      notify(uploadLimitError, 'warning');
      return;
    }
    if (overviewRefreshSec < 2 || overviewRefreshSec > 300 || !Number.isFinite(overviewRefreshSec)) {
      notify('Overview refresh interval must be between 2 and 300 seconds', 'warning');
      return;
    }
    if (overviewEventLimit < 1 || overviewEventLimit > 25 || !Number.isFinite(overviewEventLimit)) {
      notify('Overview recent event limit must be between 1 and 25', 'warning');
      return;
    }
    if (remoteSourceErrors.length > 0) {
      notify(remoteSourceErrors[0], 'error');
      return;
    }

    setSavingApp(true);
    try {
      const sources = remoteSourcesText
        .split(/\r?\n/)
        .map((s) => s.trim())
        .filter(Boolean);
      const updated = await api.updateAppSettings({
        auto_start_simulator: autoStartSimulator,
        auto_start_trap_receiver: autoStartTrapReceiver,
        session_timeout: Math.round(sessionTimeoutSec),
        mib_auto_fetch: mibAutoFetch,
        mib_permissive_mode: mibPermissiveMode,
        mib_upload_max_files: Math.round(mibUploadMaxFiles),
        mib_upload_max_total_mb: Math.round(mibUploadMaxTotalMb),
        mib_upload_max_file_mb: Math.round(mibUploadMaxFileMb),
        overview_refresh_interval_seconds: Math.round(overviewRefreshSec),
        overview_event_limit: Math.round(overviewEventLimit),
        mib_remote_sources: sources,
      });
      const nextSnapshot: SavedPrefsSnapshot = {
        autoStartSimulator: Boolean(updated.auto_start_simulator),
        autoStartTrapReceiver: Boolean(updated.auto_start_trap_receiver),
        sessionTimeoutSec: Number(updated.session_timeout || 86400),
        mibAutoFetch: Boolean(updated.mib_auto_fetch),
        mibPermissiveMode: Boolean(updated.mib_permissive_mode),
        mibUploadMaxFiles: Number(updated.mib_upload_max_files ?? 500),
        mibUploadMaxTotalMb: Number(updated.mib_upload_max_total_mb ?? 128),
        mibUploadMaxFileMb: Number(updated.mib_upload_max_file_mb ?? 16),
        overviewRefreshSec: Number(updated.overview_refresh_interval_seconds ?? 5),
        overviewEventLimit: Number(updated.overview_event_limit ?? 8),
        remoteSourcesText: (updated.mib_remote_sources || []).join('\n'),
      };
      applyPrefsSnapshot(nextSnapshot);
      setSavedPrefs(nextSnapshot);
      setRestartRequired(Boolean(updated.restart_required));
      notify(
        updated.restart_required
          ? 'Settings saved — server restart required for session/autostart changes to apply cleanly'
          : 'Application settings saved',
        updated.restart_required ? 'warning' : 'success'
      );
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to save application settings', 'error');
    } finally {
      setSavingApp(false);
    }
  };

  const handleExportStats = async () => {
    setExportingStats(true);
    try {
      const latest = telemetryStore.getSnapshot().stats || (await api.getStats());
      const stamp = new Date().toISOString().replace(/[:.]/g, '-');
      downloadTextFile(
        `trishul-stats-${stamp}.json`,
        JSON.stringify({ exported_at: new Date().toISOString(), stats: latest }, null, 2),
        'application/json'
      );
      notify('Telemetry statistics exported to JSON', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to export statistics', 'error');
    } finally {
      setExportingStats(false);
    }
  };

  const handleResetStats = async () => {
    const ok = await confirm({
      title: 'Reset all runtime telemetry counters?',
      message:
        'This zeroes SNMP requests served, walks executed, traps sent/received totals, and MIB reload counters across the suite.',
      confirmLabel: 'Reset Counters',
      variant: 'danger',
    });
    if (!ok) return;
    setResettingStats(true);
    try {
      await api.resetStats();
      await refreshLiveState();
      notify('All activity counters reset to zero', 'success');
    } catch (err) {
      notify(err instanceof Error ? err.message : 'Failed to reset counters', 'error');
    } finally {
      setResettingStats(false);
    }
  };

  const strengthColors: Record<number, string> = {
    0: 'bg-[var(--tui-border-default)]',
    1: 'bg-[var(--tui-danger)]',
    2: 'bg-[var(--tui-warning)]',
    3: 'bg-[var(--tui-info)]',
    4: 'bg-[var(--tui-success)]',
  };

  const navItems: Array<{
    id: SettingsSection;
    label: string;
    description: string;
    icon: React.ReactNode;
    dirty?: boolean;
  }> = [
    {
      id: 'runtime',
      label: 'Runtime & Overview',
      description: 'Autostart, session, dashboard',
      icon: <SlidersHorizontal className="w-4 h-4 shrink-0" />,
      dirty: isRuntimeDirty,
    },
    {
      id: 'mibs',
      label: 'MIBs & Uploads',
      description: 'Validation, sources, batch caps',
      icon: <FileCode2 className="w-4 h-4 shrink-0" />,
      dirty: isMibsDirty,
    },
    {
      id: 'security',
      label: 'Access & Security',
      description: 'Operator password rotation',
      icon: <KeyRound className="w-4 h-4 shrink-0" />,
    },
    {
      id: 'system',
      label: 'Maintenance & About',
      description: 'Telemetry counters & runtime',
      icon: <Info className="w-4 h-4 shrink-0" />,
    },
  ];

  const isPrefsSection = activeSection === 'runtime' || activeSection === 'mibs';

  return (
    <div className="max-w-5xl mx-auto px-4 lg:px-6 py-6">
      <div className="grid grid-cols-1 lg:grid-cols-[230px_minmax(0,1fr)] gap-5 items-start">
        {/* Left Rail Navigation */}
        <nav
          aria-label="Settings sections"
          className="bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] rounded-xl p-2 lg:sticky lg:top-6"
        >
          <div className="flex lg:flex-col gap-1 overflow-x-auto lg:overflow-visible">
            {navItems.map((item) => {
              const active = activeSection === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  aria-current={active ? 'page' : undefined}
                  onClick={() => setActiveSection(item.id)}
                  className={`flex items-center gap-2.5 px-3 py-2 rounded-lg text-left transition-colors cursor-pointer shrink-0 lg:w-full border ${
                    active
                      ? 'bg-[var(--tui-brand-soft)] border-[var(--tui-brand-border)] text-[var(--tui-brand-ink)]'
                      : 'border-transparent text-[var(--tui-ink-secondary)] hover:bg-[var(--tui-bg-hover)] hover:text-[var(--tui-ink-primary)]'
                  }`}
                >
                  <span className={active ? 'text-[var(--tui-brand)]' : 'text-[var(--tui-ink-muted)]'}>
                    {item.icon}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="text-xs font-semibold flex items-center gap-1.5 whitespace-nowrap">
                      <span>{item.label}</span>
                      {item.dirty && (
                        <span
                          className="w-1.5 h-1.5 rounded-full bg-[var(--tui-warning)] shrink-0"
                          title="Unsaved changes"
                        />
                      )}
                    </div>
                    <div className="hidden lg:block text-[11px] text-[var(--tui-ink-muted)] truncate">
                      {item.description}
                    </div>
                  </div>
                </button>
              );
            })}
          </div>
        </nav>

        {/* Right Content Panel */}
        <div className="min-w-0 space-y-4">
          {isPrefsSection && (
            <section className="bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] rounded-xl overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--tui-border-default)] bg-[var(--tui-bg-subtle)] flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-center gap-2 min-w-0">
                  {activeSection === 'runtime' ? (
                    <SlidersHorizontal className="w-4 h-4 text-[var(--tui-brand)] shrink-0" />
                  ) : (
                    <FileCode2 className="w-4 h-4 text-[var(--tui-brand)] shrink-0" />
                  )}
                  <div className="min-w-0">
                    <h2 className="text-xs font-semibold text-[var(--tui-ink-primary)]">
                      {activeSection === 'runtime' ? 'Runtime & Overview' : 'MIBs & Uploads'}
                    </h2>
                    <p className="text-[11px] text-[var(--tui-ink-muted)]">
                      {activeSection === 'runtime'
                        ? 'Autostart services, session expiry, and dashboard polling'
                        : 'Validation strictness, remote @mib@ sources, and upload limits'}
                    </p>
                  </div>
                </div>
                <div className="flex items-center gap-2 flex-wrap">
                  {restartRequired && <StatusLabel tone="warning" label="Restart required" />}
                  {isPrefsDirty && <StatusLabel tone="warning" label="Unsaved changes" />}
                  {isPrefsDirty && (
                    <button
                      type="button"
                      disabled={savingApp}
                      onClick={handleDiscardPrefs}
                      className="inline-flex items-center gap-1 px-2.5 py-1.5 rounded-md text-xs font-medium border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] text-[var(--tui-ink-primary)] disabled:opacity-50 cursor-pointer"
                    >
                      <Undo2 className="w-3.5 h-3.5" />
                      Discard
                    </button>
                  )}
                  <button
                    type="submit"
                    form="tui-app-settings-form"
                    disabled={
                      !isPrefsDirty ||
                      savingApp ||
                      loadingApp ||
                      Boolean(loadError) ||
                      Boolean(uploadLimitError) ||
                      remoteSourceErrors.length > 0
                    }
                    className="tui-btn-primary inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold disabled:opacity-50 cursor-pointer"
                  >
                    <Save className="w-3.5 h-3.5" />
                    {savingApp ? 'Saving...' : 'Save Preferences'}
                  </button>
                </div>
              </div>

              {loadingApp ? (
                <div className="py-12 flex items-center justify-center gap-2 text-xs text-[var(--tui-ink-muted)]">
                  <Loader2 className="w-4 h-4 animate-spin text-[var(--tui-brand)]" />
                  Loading preferences...
                </div>
              ) : loadError ? (
                <div className="p-4 space-y-3">
                  <div
                    role="alert"
                    className="p-3 rounded-lg bg-[var(--tui-danger-soft)] border border-[var(--tui-danger-border)] text-xs text-[var(--tui-danger-ink)] flex items-start gap-2"
                  >
                    <AlertTriangle className="w-4 h-4 shrink-0 mt-0.5" />
                    <div>
                      <div className="font-semibold">Unable to load application settings</div>
                      <div className="mt-0.5">{loadError}</div>
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => void loadSettings()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] text-[var(--tui-ink-primary)] cursor-pointer"
                  >
                    <RefreshCw className="w-3.5 h-3.5" />
                    Retry Loading Settings
                  </button>
                </div>
              ) : (
                <form id="tui-app-settings-form" onSubmit={handleSaveAppSettings} className="p-4 space-y-4">
                  {activeSection === 'runtime' && (
                    <>
                      <div className="flex items-start justify-between gap-4">
                        <label htmlFor="tui-autostart-simulator" className="cursor-pointer flex-1">
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            Autostart SNMP simulator
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Start the UDP responder automatically when the server boots.
                          </div>
                        </label>
                        <SwitchToggle
                          id="tui-autostart-simulator"
                          checked={autoStartSimulator}
                          onChange={setAutoStartSimulator}
                          className="mt-0.5"
                        />
                      </div>

                      <div className="flex items-start justify-between gap-4 pt-3 border-t border-[var(--tui-border-subtle)]">
                        <label htmlFor="tui-autostart-trap" className="cursor-pointer flex-1">
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            Autostart trap receiver
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Begin listening for incoming SNMPv2c Trap/Inform PDUs on boot.
                          </div>
                        </label>
                        <SwitchToggle
                          id="tui-autostart-trap"
                          checked={autoStartTrapReceiver}
                          onChange={setAutoStartTrapReceiver}
                          className="mt-0.5"
                        />
                      </div>

                      <div className="pt-3 border-t border-[var(--tui-border-subtle)]">
                        <label
                          htmlFor="tui-session-timeout"
                          className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                        >
                          Session timeout (seconds)
                        </label>
                        <div className="flex items-center gap-3 flex-wrap">
                          <input
                            id="tui-session-timeout"
                            type="number"
                            min={60}
                            max={86400}
                            value={sessionTimeoutSec}
                            onChange={(e) => setSessionTimeoutSec(Number(e.target.value))}
                            className="w-40 px-3 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                          />
                          <span className="text-[11px] font-mono text-[var(--tui-ink-muted)]">
                            [60..86400s · ~{Math.max(1, Math.round((sessionTimeoutSec || 0) / 60))} min]
                          </span>
                        </div>
                      </div>

                      <div className="pt-3 border-t border-[var(--tui-border-subtle)] space-y-2.5">
                        <div>
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            Overview dashboard
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Tune polling cadence and recent notification stream size.
                          </div>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                          <div>
                            <label
                              htmlFor="tui-overview-refresh"
                              className="block text-[11px] font-medium text-[var(--tui-ink-secondary)] mb-1"
                            >
                              Refresh interval (seconds)
                            </label>
                            <input
                              id="tui-overview-refresh"
                              type="number"
                              min={2}
                              max={300}
                              value={overviewRefreshSec}
                              onChange={(e) => setOverviewRefreshSec(Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                            />
                            <span className="text-[10px] font-mono text-[var(--tui-ink-muted)]">2..300s</span>
                          </div>
                          <div>
                            <label
                              htmlFor="tui-overview-event-limit"
                              className="block text-[11px] font-medium text-[var(--tui-ink-secondary)] mb-1"
                            >
                              Recent events limit
                            </label>
                            <input
                              id="tui-overview-event-limit"
                              type="number"
                              min={1}
                              max={25}
                              value={overviewEventLimit}
                              onChange={(e) => setOverviewEventLimit(Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                            />
                            <span className="text-[10px] font-mono text-[var(--tui-ink-muted)]">1..25 items</span>
                          </div>
                        </div>
                      </div>
                    </>
                  )}

                  {activeSection === 'mibs' && (
                    <>
                      <div className="flex items-start justify-between gap-4">
                        <label htmlFor="tui-mib-autofetch" className="cursor-pointer flex-1">
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            Enable MIB dependency auto-fetch
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Allow pre-flight validation to reference configured remote MIB repositories.
                          </div>
                        </label>
                        <SwitchToggle
                          id="tui-mib-autofetch"
                          checked={mibAutoFetch}
                          onChange={setMibAutoFetch}
                          className="mt-0.5"
                        />
                      </div>

                      <div className="flex items-start justify-between gap-4 pt-3 border-t border-[var(--tui-border-subtle)]">
                        <label htmlFor="tui-mib-permissive" className="cursor-pointer flex-1">
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            Permissive MIB validation
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Accept non-strict vendor MIB enum labels and trailing commas as warnings;
                            disable for strict SMIv2.
                          </div>
                        </label>
                        <SwitchToggle
                          id="tui-mib-permissive"
                          checked={mibPermissiveMode}
                          onChange={setMibPermissiveMode}
                          className="mt-0.5"
                        />
                      </div>

                      <div className="pt-3 border-t border-[var(--tui-border-subtle)]">
                        <label
                          htmlFor="tui-remote-sources"
                          className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                        >
                          Remote MIB source URLs (one per line, include <code className="font-mono">@mib@</code>)
                        </label>
                        <textarea
                          id="tui-remote-sources"
                          rows={3}
                          value={remoteSourcesText}
                          onChange={(e) => setRemoteSourcesText(e.target.value)}
                          placeholder="https://mibs.pysnmp.com/asn1/@mib@"
                          className="w-full px-3 py-2 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] focus-visible:border-[var(--tui-brand)]"
                        />
                        {remoteSourceErrors.length > 0 && (
                          <p role="alert" className="mt-1 text-[11px] text-[var(--tui-danger-ink)]">
                            {remoteSourceErrors[0]}
                          </p>
                        )}
                      </div>

                      <div className="pt-3 border-t border-[var(--tui-border-subtle)] space-y-2.5">
                        <div>
                          <div className="text-xs font-medium text-[var(--tui-ink-primary)]">
                            MIB upload limits
                          </div>
                          <div className="text-[11px] text-[var(--tui-ink-muted)]">
                            Control batch file count and MiB caps enforced by MIB Manager uploads.
                          </div>
                        </div>
                        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                          <div>
                            <label
                              htmlFor="tui-mib-max-files"
                              className="block text-[11px] font-medium text-[var(--tui-ink-secondary)] mb-1"
                            >
                              Max files / batch
                            </label>
                            <input
                              id="tui-mib-max-files"
                              type="number"
                              min={1}
                              max={2000}
                              value={mibUploadMaxFiles}
                              onChange={(e) => setMibUploadMaxFiles(Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                            />
                            <span className="text-[10px] font-mono text-[var(--tui-ink-muted)]">1..2000</span>
                          </div>
                          <div>
                            <label
                              htmlFor="tui-mib-max-total-mb"
                              className="block text-[11px] font-medium text-[var(--tui-ink-secondary)] mb-1"
                            >
                              Max batch (MiB)
                            </label>
                            <input
                              id="tui-mib-max-total-mb"
                              type="number"
                              min={1}
                              max={512}
                              value={mibUploadMaxTotalMb}
                              onChange={(e) => setMibUploadMaxTotalMb(Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                            />
                            <span className="text-[10px] font-mono text-[var(--tui-ink-muted)]">1..512 MiB</span>
                          </div>
                          <div>
                            <label
                              htmlFor="tui-mib-max-file-mb"
                              className="block text-[11px] font-medium text-[var(--tui-ink-secondary)] mb-1"
                            >
                              Max per-file (MiB)
                            </label>
                            <input
                              id="tui-mib-max-file-mb"
                              type="number"
                              min={1}
                              max={64}
                              value={mibUploadMaxFileMb}
                              onChange={(e) => setMibUploadMaxFileMb(Number(e.target.value))}
                              className="w-full px-2.5 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-surface)] border border-[var(--tui-border-control)] text-[var(--tui-ink-primary)] tabular-nums"
                            />
                            <span className="text-[10px] font-mono text-[var(--tui-ink-muted)]">1..64 MiB</span>
                          </div>
                        </div>
                        {uploadLimitError && (
                          <p role="alert" className="text-[11px] text-[var(--tui-danger-ink)]">
                            {uploadLimitError}
                          </p>
                        )}
                      </div>
                    </>
                  )}
                </form>
              )}
            </section>
          )}

          {activeSection === 'security' && (
            <section className="bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] rounded-xl overflow-hidden">
              <div className="px-4 py-3 border-b border-[var(--tui-border-default)] bg-[var(--tui-bg-subtle)] flex items-center gap-2">
                <KeyRound className="w-4 h-4 text-[var(--tui-brand)] shrink-0" />
                <div>
                  <h2 className="text-xs font-semibold text-[var(--tui-ink-primary)]">
                    Access Credentials
                  </h2>
                  <p className="text-[11px] text-[var(--tui-ink-muted)]">
                    Rotating passwords invalidates all active tokens and requires sign-in
                  </p>
                </div>
              </div>

              <form onSubmit={handleSaveCredentials} className="p-4 space-y-3.5">
                <div>
                  <label
                    htmlFor="tui-auth-current"
                    className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                  >
                    Current password
                  </label>
                  <SecretInput
                    id="tui-auth-current"
                    value={currentPassword}
                    onChange={setCurrentPassword}
                    autoComplete="current-password"
                    toggleLabel="current password"
                    className="!font-sans"
                  />
                </div>

                <div>
                  <label
                    htmlFor="tui-auth-user"
                    className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                  >
                    Operator username (read-only)
                  </label>
                  <input
                    id="tui-auth-user"
                    type="text"
                    readOnly
                    aria-readonly="true"
                    autoComplete="username"
                    value={username}
                    className="w-full px-3 py-1.5 text-xs font-mono rounded-md bg-[var(--tui-bg-muted)] border border-[var(--tui-border-control)] text-[var(--tui-ink-muted)] cursor-not-allowed"
                  />
                  <p className="mt-1 text-[11px] text-[var(--tui-ink-muted)]">
                    Username changes are disabled by server policy.
                  </p>
                </div>

                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <div>
                    <label
                      htmlFor="tui-auth-new"
                      className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                    >
                      New password
                    </label>
                    <SecretInput
                      id="tui-auth-new"
                      value={nextPassword}
                      onChange={setNextPassword}
                      autoComplete="new-password"
                      minLength={6}
                      toggleLabel="new password"
                      className="!font-sans"
                    />
                    {nextPassword && (
                      <div className="mt-1.5 space-y-1">
                        <div className="grid grid-cols-4 gap-1 h-1" aria-hidden="true">
                          {[1, 2, 3, 4].map((step) => (
                            <span
                              key={step}
                              className={`rounded-full ${
                                passwordStrength.score >= step
                                  ? strengthColors[passwordStrength.score]
                                  : 'bg-[var(--tui-border-default)]'
                              }`}
                            />
                          ))}
                        </div>
                        <div className="text-[11px] font-mono text-[var(--tui-ink-muted)]">
                          Strength: {passwordStrength.label}
                          {!passwordStrength.validMinLength && ' · Minimum 6 characters required'}
                        </div>
                      </div>
                    )}
                  </div>
                  <div>
                    <label
                      htmlFor="tui-auth-confirm"
                      className="block text-xs font-medium text-[var(--tui-ink-primary)] mb-1"
                    >
                      Confirm password
                    </label>
                    <SecretInput
                      id="tui-auth-confirm"
                      value={confirmPassword}
                      onChange={setConfirmPassword}
                      autoComplete="new-password"
                      toggleLabel="confirm password"
                      className="!font-sans"
                    />
                    {confirmPassword && confirmPassword !== nextPassword && (
                      <p role="alert" className="mt-1 text-[11px] text-[var(--tui-danger-ink)]">
                        Passwords do not match.
                      </p>
                    )}
                  </div>
                </div>

                <div className="pt-2 flex justify-end">
                  <button
                    type="submit"
                    disabled={savingAuth}
                    className="tui-btn-primary inline-flex items-center gap-1.5 px-3.5 py-2 rounded-md text-xs font-semibold disabled:opacity-50 cursor-pointer"
                  >
                    <KeyRound className="w-3.5 h-3.5" />
                    {savingAuth ? 'Updating...' : 'Update Credentials'}
                  </button>
                </div>
              </form>
            </section>
          )}

          {activeSection === 'system' && (
            <div className="space-y-4">
              <section className="bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] rounded-xl p-4 flex flex-col sm:flex-row sm:items-center justify-between gap-4">
                <div>
                  <h2 className="text-xs font-semibold text-[var(--tui-ink-primary)]">
                    Telemetry Statistics
                  </h2>
                  <p className="text-[11px] text-[var(--tui-ink-muted)] mt-0.5">
                    Export current counters as JSON or reset all suite totals to zero.
                  </p>
                </div>
                <div className="flex items-center gap-2 shrink-0 flex-wrap">
                  <button
                    type="button"
                    disabled={exportingStats}
                    onClick={() => void handleExportStats()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-medium border border-[var(--tui-border-control)] bg-[var(--tui-bg-surface)] hover:bg-[var(--tui-bg-hover)] text-[var(--tui-ink-primary)] disabled:opacity-50 cursor-pointer"
                  >
                    <Download className="w-3.5 h-3.5" />
                    Export Stats
                  </button>
                  <button
                    type="button"
                    disabled={resettingStats}
                    onClick={() => void handleResetStats()}
                    className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-md text-xs font-semibold border border-[var(--tui-danger-border)] bg-[var(--tui-danger-soft)] text-[var(--tui-danger-ink)] hover:brightness-95 dark:hover:brightness-110 disabled:opacity-50 cursor-pointer"
                  >
                    <RotateCcw className="w-3.5 h-3.5" />
                    Reset Counters
                  </button>
                </div>
              </section>

              <section className="bg-[var(--tui-bg-surface)] border border-[var(--tui-border-default)] rounded-xl p-4 flex items-start gap-3">
                <div className="w-8 h-8 rounded-lg bg-[var(--tui-bg-muted)] border border-[var(--tui-border-default)] flex items-center justify-center text-[var(--tui-brand)] shrink-0">
                  <Info className="w-4 h-4" />
                </div>
                <div className="min-w-0 text-xs space-y-1">
                  <div className="font-semibold text-[var(--tui-ink-primary)]">
                    {meta?.name || 'Trishul SNMP Suite'}{' '}
                    <span className="font-mono text-[11px] text-[var(--tui-ink-muted)]">
                      v{meta?.version || '2.5.2'}
                    </span>
                  </div>
                  <p className="text-[11px] text-[var(--tui-ink-muted)] leading-relaxed">
                    {meta?.description ||
                      'Precision SNMP simulator, MIB compiler, OID walker, and trap operations workbench.'}
                  </p>
                  <div className="text-[11px] font-mono text-[var(--tui-ink-muted)] pt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1">
                    {meta?.author && <span>Author: {meta.author} ·</span>}
                    <span>Workbench Runtime</span>
                  </div>
                </div>
              </section>
            </div>
          )}
        </div>
      </div>
    </div>
  );
};
