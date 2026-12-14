#!/usr/bin/env node
// One read-only, loopback-only RPC using Node's built-in WebSocket.
import { pathToFileURL } from 'node:url';

export function probeChannel({
  WebSocketClass = WebSocket,
  token = process.env.OPENCLAW_GATEWAY_TOKEN,
  password = process.env.OPENCLAW_GATEWAY_PASSWORD,
  timeoutMs = 15000,
} = {}) {
  return new Promise((resolve) => {
    const started = performance.now();
    let stageStarted = started;
    let stage = 'socket_connect';
    let done = false;
    let socket;
    let connectSent = false;
    const timings = {};
    const advance = (next) => {
      timings[stage] = Math.round(performance.now() - stageStarted);
      stage = next;
      stageStarted = performance.now();
    };
    const finish = (reason, channelAccounts = {}) => {
      if (done) return;
      done = true;
      clearTimeout(timer);
      timings[stage] = Math.round(performance.now() - stageStarted);
      resolve({
        _probe: { ok: reason === 'healthy', reason, stage, timings_ms: timings },
        channelAccounts,
      });
      try { socket?.close(); } catch { /* Closing cannot change the result. */ }
    };
    const timer = setTimeout(() => finish('status_timeout'), timeoutMs);
    if (!token && !password) {
      finish('gateway_credentials_required');
      return;
    }
    try {
      // Never allow environment/configuration to redirect the bearer credential.
      socket = new WebSocketClass('ws://127.0.0.1:18789');
      socket.addEventListener('open', () => advance('handshake'));
      socket.addEventListener('error', () => finish('gateway_unavailable'));
      socket.addEventListener('close', () => finish('connection_closed'));
      socket.addEventListener('message', ({ data }) => {
        if (done) return;
        try {
          if (typeof data !== 'string' || data.length > 1024 * 1024) {
            finish('invalid_response');
            return;
          }
          const frame = JSON.parse(data);
          if (frame.type === 'event' && frame.event === 'connect.challenge' && !connectSent) {
            connectSent = true;
            socket.send(JSON.stringify({
              type: 'req', id: 'health-connect', method: 'connect',
              params: {
                minProtocol: 4, maxProtocol: 4,
                client: { id: 'cli', mode: 'cli', version: 'health-probe-1', platform: 'darwin' },
                role: 'operator', scopes: ['operator.read'], caps: [],
                auth: { ...(token ? { token } : {}), ...(password ? { password } : {}) },
              },
            }));
          } else if (frame.type === 'res' && frame.id === 'health-connect' && stage === 'handshake') {
            if (frame.ok !== true) {
              finish('gateway_auth_failed');
              return;
            }
            advance('channel_rpc');
            socket.send(JSON.stringify({ type: 'req', id: 'health-status',
              method: 'channels.status', params: { probe: true } }));
          } else if (frame.type === 'res' && frame.id === 'health-status' && stage === 'channel_rpc') {
            if (frame.ok !== true) {
              finish('rpc_failed');
              return;
            }
            const accounts = frame.payload?.channelAccounts?.imessage;
            if (!Array.isArray(accounts)) {
              finish('invalid_response');
              return;
            }
            // Discard identities, provider errors, feature lists, and all other payload data.
            const account = accounts.find((a) => a?.accountId === 'default');
            finish('healthy', { imessage: account ? [{ accountId: 'default',
              running: account.running === true, connected: account.connected === true,
              lastError: Boolean(account.lastError), probe: { ok: account.probe?.ok === true },
            }] : [] });
          }
        } catch {
          finish('invalid_response');
        }
      });
    } catch {
      finish('gateway_unavailable');
    }
  });
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  const result = await probeChannel();
  // Do not wait for a peer's close handshake; Python also enforces a process deadline.
  process.stdout.write(JSON.stringify(result) + '\n', () => process.exit(0));
}
