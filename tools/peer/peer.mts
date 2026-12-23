// Exercise the published client and stdio transport against fresh Rattle processes.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { Client, ProtocolError, type JSONRPCMessage } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

const revision = '2026-07-28';
const root = fileURLToPath(new URL('../../../', import.meta.url));
const sdk = JSON.parse(readFileSync(new URL('../node_modules/@modelcontextprotocol/client/package.json', import.meta.url), 'utf8'));
assert.equal(sdk.version, '2.6.0');
const startup = 240_000;
const primitiveMethods: string[] = ["resources/list","resources/templates/list","resources/read","resources/read","resources/read","prompts/list","prompts/get","prompts/get","completion/complete","completion/complete","completion/complete"];
const calls = [
    ['stock.lookup', 'A17', 7],
    ['stock.reserved', 'A17', 2],
    ['stock.reserved', 'B42', 1],
    ['stock.lookup', 'B42', 'denied'],
    ['stock.reserved', 'A18', 'denied'],
    ['stock.lookup', 17, 'invalid'],
    ['stock.reserved', 17, 'invalid'],
] as const;

// A subclass uses an in-place probe in this release. Observe the actual send
// boundary without fabricating responses, rewriting IDs or adding metadata.
class ObservedStdio extends StdioClientTransport {
    readonly sent: string[] = [];
    readonly primitives: string[] = [];
    override async send(message: JSONRPCMessage) {
        assert.ok('method' in message && 'id' in message);
        const meta = message.params?._meta as Record<string, unknown> | undefined;
        assert.equal(meta?.['io.modelcontextprotocol/protocolVersion'], revision);
        if (primitiveMethods.includes(message.method)) {
            this.primitives.push(message.method);
            await super.send(message);
            return;
        }
        assert.ok(['server/discover', 'tools/list', 'tools/call'].includes(message.method));
        const name = message.method === 'tools/call' ? String(message.params?.name) : message.method;
        if (message.method === 'tools/call') {
            const index = this.sent.filter(item => item.startsWith('stock.')).length;
            assert.deepEqual(message.params?.arguments, { sku: calls[index][1] });
        }
        await super.send(message);
        this.sent.push(name);
    }
}

async function session(mode: 'direct' | 'discovery-first') {
    const client = new Client({ name: 'prism-peer', version: '0.1.0' }, {
        versionNegotiation: { mode: { pin: revision }, probe: { timeoutMs: startup, maxRetries: 0 } },
        supportedProtocolVersions: [revision],
    });
    const transport = new ObservedStdio({
        command: 'python3', args: ['tools/serve.py', '--peer'], cwd: root, stderr: 'pipe',
        // Forward a local Docker socket override to the source builder.
        env: process.env.DOCKER_HOST?.startsWith('unix:///') ? { DOCKER_HOST: process.env.DOCKER_HOST } : undefined,
    });
    let log = '';
    transport.stderr!.on('data', (chunk: Buffer) => { log += chunk.toString('utf8'); });
    const errors: Error[] = [];
    client.onerror = error => errors.push(error);
    const expected: string[] = [];
    const entries: string[] = [];
    const outcomes: string[] = [];
    try {
        // Static host knowledge of this test profile. Do not reuse the zero-TTL
        // response of the other process or let the client fall back to legacy.
        await client.connect(transport, mode === 'direct' ? {
            prior: { kind: 'modern', discover: {
                resultType: 'complete', supportedVersions: [revision], capabilities: { tools: {}, resources: {}, prompts: {}, completions: {} },
            } },
        } : { timeout: startup });
        assert.equal(client.getNegotiatedProtocolVersion(), revision);
        assert.equal(client.getProtocolEra(), 'modern');
        if (mode === 'discovery-first') {
            expected.push('server/discover');
            assert.deepEqual(transport.sent, expected);
            assert.deepEqual(client.getDiscoverResult()?.supportedVersions, [revision]);
            assert.equal(client.getDiscoverResult()?.ttlMs, 0);
            assert.deepEqual(client.getServerCapabilities(), { tools: {}, resources: {}, prompts: {}, completions: {} });
            assert.equal(client.getServerVersion()?.name, 'stock-demo');
            const { tools } = await client.listTools();
            expected.push('tools/list', 'tools/list');
            assert.deepEqual(tools.map(t => t.name), ['stock.lookup', 'stock.reserved']);
            for (const tool of tools) {
                assert.deepEqual(tool.inputSchema, {
                    type: 'object', properties: { sku: { type: 'string', minLength: 1, maxLength: 32 } },
                    required: ['sku'], additionalProperties: false,
                });
                assert.deepEqual(tool.outputSchema, {
                    type: 'object', properties: { units: { type: 'integer', minimum: 0 } },
                    required: ['units'], additionalProperties: false,
                });
            }
        }
        assert.deepEqual(transport.sent, expected);
        for (const [name, sku, outcome] of calls) {
            expected.push(name);
            const result = client.callTool({ name, arguments: { sku } }, { timeout: expected.length === 1 ? startup : 15_000 });
            if (outcome === 'denied') {
                await assert.rejects(result, (err: unknown) => err instanceof ProtocolError && err.code === -32602);
                outcomes.push("protocol -32602");
            } else {
                const reply = await result;
                if (outcome === 'invalid') {
                    assert.equal(reply.isError, true);
                    outcomes.push("tool-error");
                    assert.equal(reply.structuredContent, undefined);
                    assert.deepEqual(reply.content, [{ type: 'text', text: 'sku must be a string of 1 to 32 characters.' }]);
                } else {
                    assert.ok(!reply.isError);
                    assert.deepEqual(reply.structuredContent, { units: outcome });
                    assert.deepEqual(reply.content, [{ type: 'text', text: JSON.stringify({ units: outcome }) }]);
                    outcomes.push('units ' + reply.structuredContent?.units);
                    entries.push(`entry ${expected.length} ${name}`);
                }
            }
            assert.deepEqual(transport.sent, expected, 'each scenario must reach the wire exactly once');
        }
        const invalid = (e: unknown) => e instanceof ProtocolError && e.code === -32602;
        const guide = 'stock://guide';
        const template = 'stock://items/{sku}';
        assert.deepEqual((await client.listResources()).resources, [{ uri: guide, name: 'Stock' }]);
        assert.deepEqual((await client.listResourceTemplates()).resourceTemplates,
            [{ uriTemplate: template, name: 'Stock' }]);
        assert.deepEqual((await client.readResource({ uri: guide })).contents, [{ uri: guide, text: 'Stock guide' }]);
        const uri = 'stock://items/A17';
        assert.deepEqual((await client.readResource({ uri })).contents, [{ uri, blob: 'Bw==' }]);
        await assert.rejects(client.readResource({ uri: 'stock://items/B42' }), invalid);
        assert.deepEqual((await client.listPrompts()).prompts,
            [{ name: 'lookup', arguments: [{ name: 'sku', required: true }] }]);
        const prompt = await client.getPrompt({ name: 'lookup', arguments: { sku: 'A17' } });
        assert.deepEqual(prompt.messages.map(m => m.role), Array(5).fill('user'));
        assert.deepEqual(prompt.messages.map(m => m.content), [
            { type: 'text', text: 'Lookup A17' },
            { type: 'resource_link', name: 'Stock', uri: guide },
            { type: 'resource', resource: { uri: guide, text: 'Stock guide' } },
            { type: 'image', mimeType: 'image/png', data: 'AQ==' },
            { type: 'audio', mimeType: 'audio/wav', data: 'Ag==' },
        ]);
        await assert.rejects(client.getPrompt({ name: 'lookup' }), invalid);
        const argument = { name: 'sku', value: 'A' };
        for (const ref of [{ type: 'ref/prompt', name: 'lookup' }, { type: 'ref/resource', uri: template }] as const) {
            assert.deepEqual((await client.complete({ ref, argument })).completion,
                { values: ['A17'], total: 1, hasMore: false });
        }
        await assert.rejects(client.complete({ ref: { type: 'ref/prompt', name: 'hidden' }, argument }), invalid);
        assert.deepEqual(transport.primitives, primitiveMethods);
        assert.deepEqual(transport.sent, expected);
    } finally {
        await client.close();
    }
    assert.deepEqual(errors, []);
    const lines = log.trimEnd().split('\n');
    assert.equal(lines.at(-1), 'peer server exited cleanly');
    const observed = lines.filter(line => line.startsWith('entry '));
    assert.deepEqual(observed, entries);
    const hashes = [...log.matchAll(/^([a-f0-9]{64})  \/tmp\/example$/gm)];
    assert.equal(hashes.length, 1);
    console.error(`${mode}: ${calls.length} calls, ${observed.length} handler entries, clean exit`);
    const handled = lines.filter(line => line.startsWith('primitive ')).map(line => line.slice(10));
    assert.deepEqual(handled, ['read', 'read', 'prompt', 'completion', 'completion']);
    return { mode, primitives: transport.primitives, handled, sent: transport.sent, observed, outcomes, executable_sha256: hashes[0][1] };
}

const sessions = [await session('direct'), await session('discovery-first')];
assert.equal(sessions[0].executable_sha256, sessions[1].executable_sha256);
console.log(JSON.stringify({ client: sdk.name, version: sdk.version, node: process.version, revision, sessions }));
