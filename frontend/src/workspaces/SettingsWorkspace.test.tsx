import React from 'react';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { SettingsWorkspace } from './SettingsWorkspace';
import { api } from '../lib/api';

const mockNotify = vi.fn();
const mockConfirm = vi.fn();
const mockRefreshLiveState = vi.fn();
const mockInvalidateLocalSession = vi.fn();

vi.mock('../context/WorkbenchContext', () => ({
  useWorkbench: () => ({
    meta: { name: 'Trishul SNMP Suite', version: '2.5.2', author: 'Sumit Dhaka' },
    username: 'admin',
    notify: mockNotify,
    confirm: mockConfirm,
    refreshLiveState: mockRefreshLiveState,
    invalidateLocalSession: mockInvalidateLocalSession,
  }),
}));

const defaultSettingsResponse = {
  auto_start_simulator: false,
  auto_start_trap_receiver: false,
  session_timeout: 86400,
  mib_auto_fetch: false,
  mib_permissive_mode: false,
  mib_upload_max_files: 500,
  mib_upload_max_total_mb: 128,
  mib_upload_max_file_mb: 16,
  overview_refresh_interval_seconds: 5,
  overview_event_limit: 8,
  mib_remote_sources: [],
  restart_required: false,
};

describe('SettingsWorkspace left-rail navigation', () => {
  beforeEach(() => {
    mockNotify.mockReset();
    mockConfirm.mockReset();
    mockRefreshLiveState.mockReset();
    mockInvalidateLocalSession.mockReset();

    vi.spyOn(api, 'getAppSettings').mockResolvedValue(defaultSettingsResponse);
    vi.spyOn(api, 'updateAppSettings').mockImplementation(async (payload) => ({
      ...defaultSettingsResponse,
      ...payload,
      restart_required: false,
    }));
  });

  afterEach(() => {
    cleanup();
    vi.restoreAllMocks();
  });

  it('switches between all four left-rail sections and supports Discard / Save Preferences', async () => {
    render(<SettingsWorkspace />);

    // Default section is Runtime & Overview
    await waitFor(() => {
      expect(screen.getByLabelText('Session timeout (seconds)')).toBeTruthy();
    });

    // Switch to MIBs & Uploads and modify a field
    fireEvent.click(screen.getByRole('button', { name: /MIBs & Uploads/i }));
    const maxFilesInput = screen.getByLabelText('Max files / batch') as HTMLInputElement;
    fireEvent.change(maxFilesInput, { target: { value: '750' } });

    expect(screen.getByText('Unsaved changes')).toBeTruthy();

    // Discard restores original value
    fireEvent.click(screen.getByRole('button', { name: /Discard/i }));
    expect((screen.getByLabelText('Max files / batch') as HTMLInputElement).value).toBe('500');
    expect(screen.queryByText('Unsaved changes')).toBeNull();

    // Modify again and save
    fireEvent.change(maxFilesInput, { target: { value: '600' } });
    fireEvent.click(screen.getByRole('button', { name: /Save Preferences/i }));

    await waitFor(() => {
      expect(api.updateAppSettings).toHaveBeenCalledWith(
        expect.objectContaining({ mib_upload_max_files: 600 })
      );
    });

    // Switch to Access & Security
    fireEvent.click(screen.getByRole('button', { name: /Access & Security/i }));
    expect(screen.getByLabelText('Current password')).toBeTruthy();

    // Switch to Maintenance & About
    fireEvent.click(screen.getByRole('button', { name: /Maintenance & About/i }));
    expect(screen.getByRole('button', { name: /Export Stats/i })).toBeTruthy();
    expect(screen.getByRole('button', { name: /Reset Counters/i })).toBeTruthy();
  });
});
