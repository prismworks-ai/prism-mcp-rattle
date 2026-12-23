// Offline synthetic decisions for the verified local fixture only. Never open a URL.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

if (process.argv.length !== 3) throw new Error('Pass the trusted extracted Linux runtime directory');
const root = resolve(process.argv[2]);
const sdk = JSON.parse(readFileSync(new URL('./node_modules/@modelcontextprotocol/client/package.json', import.meta.url), 'utf8'));
assert.equal(sdk.version, '2.6.0');
const revision = '2026-07-28';
const client = new Client({ name: 'prism-interactions', version: '0.1.0' }, {
    capabilities: { elicitation: { form: {}, url: {} } },
    versionNegotiation: { mode: { pin: revision }, probe: { timeoutMs: 120000, maxRetries: 0 } },
    supportedProtocolVersions: [revision],
});

const modes = [], sent = [], ids = new Set();
let log = '', errors = 0;
class Checked extends StdioClientTransport {
    async send(message) {
        assert.ok('id' in message && !ids.has(message.id));
        ids.add(message.id);
        sent.push(message.method);
        await super.send(message);
    }
}
const io = new Checked({
    command: 'python3', args: ['-I', join(root, 'launch.py'), '--interactions'], stderr: 'pipe',
    env: process.env.DOCKER_HOST?.startsWith('unix:///') ? { DOCKER_HOST: process.env.DOCKER_HOST } : undefined,
});
io.stderr.on('data', chunk => { log += chunk.toString(); });
client.onerror = () => { errors++; };
client.setRequestHandler('elicitation/create', async request => {
    modes.push(request.params.mode);
    if (request.params.mode === 'form') {
        assert.deepEqual(request.params.requestedSchema.properties, { confirm: { type: 'boolean' } });
        return { action: 'accept', content: { confirm: true } };
    }
    assert.equal(request.params.mode, 'url');
    assert.equal(request.params.url, 'https://example.invalid/review');
    return { action: 'accept' };
});

const timer = setTimeout(() => { console.error('Interaction fixture timed out'); process.exit(1); }, 140000);
try {
    await client.connect(io);
    const result = await client.callTool({ name: 'stock.lookup', arguments: { sku: 'A17' } }, { timeout: 5000 });
    assert.equal(result.structuredContent.units, 7);
    assert.deepEqual(modes, ['form', 'url']);
    const stream = await client.listen({ toolsListChanged: true, promptsListChanged: true }, { timeout: 5000 });
    assert.deepEqual(stream.honoredFilter, { toolsListChanged: true });
    assert.equal(await stream.closed, 'graceful');
} finally {
    await client.close();
    clearTimeout(timer);
}
assert.deepEqual(sent, ['server/discover', 'tools/call', 'tools/call', 'tools/call', 'subscriptions/listen']);
assert.equal(log.match(/^interaction-entry$/gm)?.length, 1);
assert.equal(errors, 0);
console.log('Official SDK 2.6.0 passed form, URL, single entry, filtered acknowledgement and graceful close.');
