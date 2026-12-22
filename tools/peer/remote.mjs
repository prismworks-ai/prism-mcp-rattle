// Optional independent HTTP peer for the local synthetic interaction profile.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { Client, StreamableHTTPClientTransport } from '@modelcontextprotocol/client';

const sdk = JSON.parse(readFileSync(new URL('./node_modules/@modelcontextprotocol/client/package.json', import.meta.url), 'utf8'));
assert.equal(sdk.version, '2.6.0');
const endpoint = new URL(process.argv[2]);
assert.match(endpoint.href, /^http:\/\/127\.0\.0\.1:\d+\/mcp$/);
const revision = '2026-07-28';
const client = new Client({ name: 'prism-http', version: '0.1.0' }, {
    capabilities: { elicitation: { form: {}, url: {} } },
    versionNegotiation: { mode: { pin: revision }, probe: { timeoutMs: 10000, maxRetries: 0 } },
    supportedProtocolVersions: [revision],
});
const seen = [];
client.setRequestHandler('elicitation/create', async ({ params }) => {
    seen.push(params.mode);
    if (params.mode === 'form') {
        assert.deepEqual(params.requestedSchema.properties, { confirm: { type: 'boolean' } });
        return { action: 'accept', content: { confirm: true } };
    }
    assert.equal(params.url, 'https://example.invalid/review');
    return { action: 'accept' };
});
try {
    await client.connect(new StreamableHTTPClientTransport(endpoint, { requestInit: { redirect: 'error' } }));
    const result = await client.callTool({ name: 'stock.lookup', arguments: { sku: 'A17' } });
    assert.equal(result.structuredContent.units, 7);
    assert.deepEqual(seen, ['form', 'url']);
    const stream = await client.listen({ toolsListChanged: true, promptsListChanged: true });
    assert.deepEqual(stream.honoredFilter, { toolsListChanged: true });
    assert.equal(await stream.closed, 'graceful');
} finally {
    await client.close();
}
console.log('Official SDK 2.6.0 HTTP client passed both decisions, filtered SSE and graceful close.');
