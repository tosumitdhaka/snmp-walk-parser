import React from 'react';
import { act, cleanup, render, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { WorkbenchProvider, useWorkbench } from './WorkbenchContext';
import { telemetryStore } from './telemetryStore';
import { configureApiBases, resetApiBases, setStoredSession } from '../lib/api';

describe('WorkbenchContext confirm() & telemetry isolation', () => {
  beforeEach(() => {
    localStorage.clear();
    sessionStorage.clear();
    telemetryStore.reset();
    vi.spyOn(globalThis, 'fetch').mockResolvedValue(
      new Response(
        JSON.stringify({
          name: 'Trishul SNMP Suite',
          version: '2.5.2',
          author: 'Test',
          description: 'Test suite',
        }),
        { status: 200, headers: { 'Content-Type': 'application/json' } }
      )
    );
  });

  afterEach(() => {
    cleanup();
    resetApiBases();
    vi.restoreAllMocks();
  });

  it('resolves an existing pending confirm() with false when a second confirm() overwrites it', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    expect(ctxRef).not.toBeNull();

    let firstPromise!: Promise<boolean>;
    let secondPromise!: Promise<boolean>;

    act(() => {
      firstPromise = ctxRef!.confirm({
        title: 'First confirmation',
        message: 'First message',
      });
    });

    act(() => {
      secondPromise = ctxRef!.confirm({
        title: 'Second confirmation',
        message: 'Second message',
      });
    });

    await expect(firstPromise).resolves.toBe(false);
    expect(ctxRef!.confirmState?.title).toBe('Second confirmation');

    act(() => {
      ctxRef!.resolveConfirm(true);
    });

    await expect(secondPromise).resolves.toBe(true);
    expect(ctxRef!.confirmState).toBeNull();
  });

  it('resolves a pending confirm() with false on provider unmount', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    const { unmount } = render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    let pendingPromise!: Promise<boolean>;
    act(() => {
      pendingPromise = ctxRef!.confirm({
        title: 'Pending on unmount',
        message: 'Will unmount',
      });
    });

    unmount();

    await expect(pendingPromise).resolves.toBe(false);
  });

  it('does not re-render useWorkbench() consumers when telemetryStore updates', async () => {
    let renderCount = 0;
    const NonTelemetryConsumer: React.FC = () => {
      useWorkbench();
      renderCount += 1;
      return <div>Consumer</div>;
    };

    render(
      <WorkbenchProvider>
        <NonTelemetryConsumer />
      </WorkbenchProvider>
    );

    // Flush initial boot effect (getMeta)
    await act(async () => {
      await Promise.resolve();
    });

    const baselineRenders = renderCount;

    act(() => {
      telemetryStore.setWsStatus('online');
      telemetryStore.setSimulatorLogs([
        { id: 1, time: '12:00:00', level: 'info', message: 'GET 1.3.6.1.2.1.1.1.0' },
      ]);
      telemetryStore.setStats({
        simulator: { snmp_requests_served: 99, oids_loaded: 5 },
        traps: { traps_received_total: 1, traps_sent_total: 2 },
        walker: { walks_executed: 3, oids_returned: 40 },
        mibs: { upload_count: 1, reload_count: 1 },
      });
      telemetryStore.setRecentTraps([
        { id: 1, timestamp: '2026-12-05T00:00:00Z', varbinds: [] },
      ]);
    });

    expect(renderCount).toBe(baselineRenders);
  });

  it('ignores stale CLOSING WebSocket events after a newer socket is opened on reconnect', async () => {
    setStoredSession('test-token', 'admin');

    class MockWebSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      static instances: MockWebSocket[] = [];
      readyState = MockWebSocket.CONNECTING;
      onopen: (() => void) | null = null;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: ((ev: { code: number }) => void) | null = null;
      onerror: (() => void) | null = null;
      url: string;
      constructor(url: string) {
        this.url = url;
        MockWebSocket.instances.push(this);
      }
      send = vi.fn();
      close = vi.fn(() => {
        this.readyState = MockWebSocket.CLOSING;
      });
    }

    const origWs = globalThis.WebSocket;
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/settings/check')) {
        return new Response(JSON.stringify({ status: 'authenticated', user: 'admin' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    try {
      render(
        <WorkbenchProvider>
          <div>WS Harness</div>
        </WorkbenchProvider>
      );

      await waitFor(() => {
        expect(MockWebSocket.instances.length).toBe(1);
      });
      const staleSocket = MockWebSocket.instances[0];
      staleSocket.readyState = MockWebSocket.CLOSING;

      // Trigger online event while first socket is CLOSING -> creates newer socket
      act(() => {
        window.dispatchEvent(new Event('online'));
      });

      expect(MockWebSocket.instances.length).toBe(2);
      const liveSocket = MockWebSocket.instances[1];

      act(() => {
        liveSocket.readyState = MockWebSocket.OPEN;
        liveSocket.onopen?.();
      });
      expect(telemetryStore.getSnapshot().wsStatus).toBe('online');

      // Stale socket emits onerror and onclose after liveSocket is already online
      act(() => {
        staleSocket.onerror?.();
        staleSocket.onclose?.({ code: 1006 });
      });

      // Live socket status must remain online and no third socket should be spawned
      expect(telemetryStore.getSnapshot().wsStatus).toBe('online');
      expect(MockWebSocket.instances.length).toBe(2);
    } finally {
      vi.stubGlobal('WebSocket', origWs);
    }
  });

  it('prevents an in-flight refreshLiveState() poll from repopulating telemetry after logout', async () => {
    let ctxRef: ReturnType<typeof useWorkbench> | null = null;
    const Harness: React.FC = () => {
      ctxRef = useWorkbench();
      return null;
    };

    let resolveSimStatus!: (res: Response) => void;
    const simStatusPromise = new Promise<Response>((resolve) => {
      resolveSimStatus = resolve;
    });

    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/api/simulator/status')) {
        return simStatusPromise;
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    render(
      <WorkbenchProvider>
        <Harness />
      </WorkbenchProvider>
    );

    await act(async () => {
      await Promise.resolve();
    });

    // Start in-flight refreshLiveState()
    let refreshPromise!: Promise<void>;
    act(() => {
      refreshPromise = ctxRef!.refreshLiveState();
    });

    // Logout clears telemetry state while refreshLiveState is still in flight
    await act(async () => {
      await ctxRef!.logout();
    });

    // Now resolve the stale in-flight simulator status response
    await act(async () => {
      resolveSimStatus(
        new Response(JSON.stringify({ running: true, port: 1161, community: 'public' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        })
      );
      await refreshPromise;
    });

    expect(telemetryStore.getSnapshot().simulatorStatus).toBeNull();
  });

  it('derives the WebSocket URL from configureApiBases({ core })', async () => {
    configureApiBases({ core: '/api/apps/core' });
    setStoredSession('custom-core-token', 'admin');

    class MockWebSocket {
      static CONNECTING = 0;
      static OPEN = 1;
      static CLOSING = 2;
      static CLOSED = 3;
      static instances: MockWebSocket[] = [];
      readyState = MockWebSocket.CONNECTING;
      onopen: (() => void) | null = null;
      onmessage: ((ev: { data: string }) => void) | null = null;
      onclose: ((ev: { code: number }) => void) | null = null;
      onerror: (() => void) | null = null;
      url: string;
      constructor(url: string) {
        this.url = url;
        MockWebSocket.instances.push(this);
      }
      send = vi.fn();
      close = vi.fn();
    }

    const origWs = globalThis.WebSocket;
    vi.stubGlobal('WebSocket', MockWebSocket as unknown as typeof WebSocket);
    vi.spyOn(globalThis, 'fetch').mockImplementation(async (input) => {
      const url = String(input);
      if (url.includes('/settings/check')) {
        return new Response(JSON.stringify({ status: 'authenticated', user: 'admin' }), {
          status: 200,
          headers: { 'Content-Type': 'application/json' },
        });
      }
      return new Response(JSON.stringify({}), {
        status: 200,
        headers: { 'Content-Type': 'application/json' },
      });
    });

    try {
      render(
        <WorkbenchProvider>
          <div>Custom Core Base WS Harness</div>
        </WorkbenchProvider>
      );

      await waitFor(() => {
        expect(MockWebSocket.instances.length).toBe(1);
      });

      const expectedProto = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      expect(MockWebSocket.instances[0].url).toBe(
        `${expectedProto}//${window.location.host}/api/apps/core/ws?token=custom-core-token`
      );
    } finally {
      vi.stubGlobal('WebSocket', origWs);
    }
  });
});
