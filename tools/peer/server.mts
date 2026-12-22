// Independent stock fixture on the published low-level SDK. The SDK owns
// discovery, envelope parsing, version handling, serialization and stdio.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { Server, ProtocolError } from '@modelcontextprotocol/server';
import { serveStdio, StdioServerTransport } from '@modelcontextprotocol/server/stdio';

const revision = '2026-07-28';
const sdk = JSON.parse(readFileSync(new URL('../node_modules/@modelcontextprotocol/server/package.json', import.meta.url), 'utf8'));
assert.equal(sdk.version, '2.6.0');
const server = new Server({ name: 'stock-peer', version: '0.1.0' }, {
    capabilities: { tools: {}, resources: {}, prompts: {}, completions: {} }, supportedProtocolVersions: [revision],
});

const sent: string[] = [];
const primitives: string[] = [];
const handled: string[] = [];
const observed: string[] = [];
const ids = new Set<number>();
const skus = ['A17', 'A17', 'B42', 'B42', 'A18'];
let calls = 0;
let failed = false;

// Observe every incoming frame before SDK dispatch, including unexpected
// notifications and retries. Never put raw requests in the evidence report.
class ObservedServer extends StdioServerTransport {
    override async start() {
        const dispatch = this.onmessage;
        assert.ok(dispatch);
        this.onmessage = message => {
            assert.ok('method' in message && 'id' in message && typeof message.id === 'number');
            assert.ok(Number.isSafeInteger(message.id) && !ids.has(message.id));
            ids.add(message.id);
            const meta = message.params?._meta as Record<string, unknown> | undefined;
            assert.equal(meta?.['io.modelcontextprotocol/protocolVersion'], revision);
            assert.deepEqual(meta?.['io.modelcontextprotocol/clientCapabilities'], {});
            if (message.method === 'tools/call') {
                assert.deepEqual(message.params?.arguments, { sku: skus[calls++] });
                sent.push(String(message.params?.name));
            } else {
                if (['server/discover', 'tools/list'].includes(message.method)) sent.push(message.method);
                else primitives.push(message.method);
            }
            dispatch(message);
        };
        await super.start();
    }
}

const inputSchema = {
    type: 'object' as const, properties: { sku: { type: 'string', minLength: 1, maxLength: 32 } },
    required: ['sku'], additionalProperties: false,
};
const outputSchema = {
    type: 'object' as const, properties: { units: { type: 'integer', minimum: 0 } },
    required: ['units'], additionalProperties: false,
};
// Reverse the Rattle server order. Clients must select by name.
server.setRequestHandler('tools/list', request => {
    const first = request.params?.cursor === undefined;
    if (!first && request.params?.cursor !== 'page/2') throw new ProtocolError(-32602, 'Invalid cursor.');
    const name = first ? 'stock.reserved' : 'stock.lookup';
    return { tools: [{ name, inputSchema, outputSchema }], ...(first ? { nextCursor: 'page/2' } : {}) };
});

function available() {
    observed.push('entry ' + sent.length + ' stock.lookup');
    return 7;
}
function reserved(sku: string) {
    observed.push('entry ' + sent.length + ' stock.reserved');
    return sku === 'B42' ? 1 : 2;
}
server.setRequestHandler('tools/call', request => {
    const { name, arguments: args } = request.params;
    const sku = args?.sku;
    let units: number;
    if (name === 'stock.lookup' && sku === 'A17') {
        units = available();
    } else if (name === 'stock.reserved' && (sku === 'A17' || sku === 'B42')) {
        units = reserved(sku);
    } else {
        throw new ProtocolError(-32602, 'Unknown tool.');
    }
    return {
        content: [{ type: 'text' as const, text: JSON.stringify({ units }) }],
        structuredContent: { units },
    };
});

const guide = 'stock://guide';
const template = 'stock://items/{sku}';
const text = { uri: guide, text: 'Stock guide' };
server.setRequestHandler('resources/list', () => ({ resources: [{ uri: guide, name: 'Stock' }] }));
server.setRequestHandler('resources/templates/list', () => ({
    resourceTemplates: [{ uriTemplate: template, name: 'Stock' }],
}));
server.setRequestHandler('resources/read', request => {
    const { uri } = request.params;
    if (uri !== guide && uri !== 'stock://items/A17') throw new ProtocolError(-32602, 'Unavailable');
    handled.push('read');
    return { contents: [uri === guide ? text : { uri, blob: 'Bw==' }] };
});
server.setRequestHandler('prompts/list', () => ({
    prompts: [{ name: 'lookup', arguments: [{ name: 'sku', required: true }] }],
}));
server.setRequestHandler('prompts/get', request => {
    if (request.params.name !== 'lookup' || request.params.arguments?.sku !== 'A17')
        throw new ProtocolError(-32602, 'Invalid prompt');
    handled.push('prompt');
    const blocks = [
        { type: 'text' as const, text: 'Lookup A17' },
        { type: 'resource_link' as const, uri: guide, name: 'Stock' },
        { type: 'resource' as const, resource: text },
        { type: 'image' as const, mimeType: 'image/png', data: 'AQ==' },
        { type: 'audio' as const, mimeType: 'audio/wav', data: 'Ag==' },
    ];
    return { messages: blocks.map(content => ({ role: 'user' as const, content })) };
});
server.setRequestHandler('completion/complete', request => {
    const { ref, argument } = request.params;
    if ((ref.type === 'ref/resource' ? ref.uri !== template : ref.name !== 'lookup')
        || argument.name !== 'sku' || argument.value !== 'A') throw new ProtocolError(-32602, 'Unavailable');
    handled.push('completion');
    return { completion: { values: ['A17'], total: 1, hasMore: false } };
});

server.onerror = () => { failed = true; process.exitCode = 1; };
server.onclose = () => {
    if (!failed) console.error(JSON.stringify({
        server: sdk.name, version: sdk.version, revision, node: process.version, sent, observed, primitives, handled,
    }));
};
// A bare Server.connect does not select the modern response encoder in 2.6.0.
serveStdio(({ era }) => {
    assert.equal(era, 'modern');
    return server;
}, { transport: new ObservedServer(), legacy: 'reject', onerror: server.onerror });
