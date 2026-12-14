import test from 'node:test';
import assert from 'node:assert/strict';
import { probeChannel } from '../bin/openclaw-channel-probe.mjs';

function fakeSocket(respond, { challenge = true } = {}) {
  return class {
    listeners = {};
    constructor(url) {
      assert.equal(url, 'ws://127.0.0.1:18789');
      queueMicrotask(() => {
        this.emit('open', {});
        if (challenge) this.message({ type: 'event', event: 'connect.challenge', payload: { nonce: 'test', ts: 1 } });
      });
    }
    addEventListener(name, callback) { this.listeners[name] = callback; }
    emit(name, event) { this.listeners[name]?.(event); }
    message(frame) { this.emit('message', { data: JSON.stringify(frame) }); }
    send(data) { respond.call(this, JSON.parse(data)); }
    close() { this.emit('close', {}); }
  };
}

test('authenticates with read scope, makes only a status RPC, and discards private data', async () => {
  const methods = [];
  const WebSocketClass = fakeSocket(function (frame) {
    methods.push(frame.method);
    if (frame.method === 'connect') {
      assert.deepEqual(frame.params.scopes, ['operator.read']);
      assert.deepEqual(frame.params.auth, { token: 'private-token' });
      queueMicrotask(() => this.message({ type: 'res', id: frame.id, ok: true, payload: { type: 'hello-ok' } }));
    } else {
      assert.equal(frame.method, 'channels.status');
      assert.deepEqual(frame.params, { probe: true });
      queueMicrotask(() => this.message({ type: 'res', id: frame.id, ok: true, payload: {
        channelAccounts: { imessage: [{ accountId: 'default', running: true, connected: true,
          probe: { ok: true, privateApi: { private: 'private-details' } },
          lastError: 'private-error', identity: 'private-identity' }] },
      } }));
    }
  });
  const result = await probeChannel({ WebSocketClass, token: 'private-token', password: '' });
  assert.equal(result._probe.ok, true);
  assert.deepEqual(methods, ['connect', 'channels.status']);
  assert.equal(result.channelAccounts.imessage[0].lastError, true);
  assert.doesNotMatch(JSON.stringify(result), /private/);
});

test('a stalled handshake is a timeout with an identified stage', async () => {
  const result = await probeChannel({ WebSocketClass: fakeSocket(() => {}, { challenge: false }),
    token: 'secret', password: '', timeoutMs: 10 });
  assert.equal(result._probe.reason, 'status_timeout');
  assert.equal(result._probe.stage, 'handshake');
});

test('a stalled channel RPC is separately identified', async () => {
  const WebSocketClass = fakeSocket(function (frame) {
    if (frame.method === 'connect') this.message({ type: 'res', id: frame.id, ok: true });
  });
  const result = await probeChannel({ WebSocketClass, token: 'secret', password: '', timeoutMs: 10 });
  assert.equal(result._probe.reason, 'status_timeout');
  assert.equal(result._probe.stage, 'channel_rpc');
});

test('authentication rejection is distinct from an unavailable channel', async () => {
  const WebSocketClass = fakeSocket(function (frame) {
    this.message({ type: 'res', id: frame.id, ok: false, error: { message: 'private-error' } });
  });
  const result = await probeChannel({ WebSocketClass, token: 'secret', password: '' });
  assert.equal(result._probe.reason, 'gateway_auth_failed');
  assert.doesNotMatch(JSON.stringify(result), /private/);
});

test('missing credentials fail closed without opening a socket', async () => {
  const result = await probeChannel({ token: '', password: '',
    WebSocketClass: class { constructor() { assert.fail('must not connect'); } } });
  assert.equal(result._probe.reason, 'gateway_credentials_required');
});

test('channel failure flags survive successful transport and unrelated frames are ignored', async () => {
  const WebSocketClass = fakeSocket(function (frame) {
    this.message({ type: 'res', id: 'unrelated', ok: true });
    if (frame.method === 'connect') this.message({ type: 'res', id: frame.id, ok: true });
    else this.message({ type: 'res', id: frame.id, ok: true,
      payload: { channelAccounts: { imessage: [{ accountId: 'default', running: false,
        connected: false, probe: { ok: false } }] } } });
  });
  const result = await probeChannel({ WebSocketClass, token: 'secret', password: '' });
  assert.equal(result._probe.ok, true);
  assert.equal(result.channelAccounts.imessage[0].running, false);
  assert.equal(result.channelAccounts.imessage[0].probe.ok, false);
});
