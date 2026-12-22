// Optional check against the published TypeScript client, using the same definitions.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { Client, ProtocolError } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';

const revision = '2026-07-28';
const tools = JSON.parse(execFileSync('python3', ['dev.py', 'inspect'], { encoding: 'utf8' }));
const sent = [];
class ObservedStdio extends StdioClientTransport {
    async send(message) {
        assert.equal(message.params?._meta?.['io.modelcontextprotocol/protocolVersion'], revision);
        sent.push(message.method);
        await super.send(message);
    }
}
const client = new Client({ name: 'starter-check', version: '0.1.0' }, {
    versionNegotiation: { mode: { pin: revision }, probe: { timeoutMs: 240_000, maxRetries: 0 } },
    supportedProtocolVersions: [revision],
});
const transport = new ObservedStdio({
    command: 'python3', args: ['dev.py', 'serve'], stderr: 'pipe',
    env: Object.fromEntries(['PATH', 'HOME', 'DOCKER_HOST', 'DOCKER_CONTEXT', 'DOCKER_CONFIG']
        .filter(key => process.env[key]).map(key => [key, process.env[key]])),
});
let log = '';
transport.stderr.on('data', chunk => { log += chunk.toString('utf8'); });
const entries = [];
const errors = [];
client.onerror = error => errors.push(error);
try {
    await client.connect(transport, { timeout: 240_000 });
    assert.equal(client.getNegotiatedProtocolVersion(), revision);
    const listed = (await client.listTools()).tools;
    assert.deepEqual(listed.map(t => t.name), tools.map(t => t.name));
    for (const [index, tool] of tools.entries()) {
        const name = tool.name;
        assert.deepEqual(listed[index].inputSchema, tool.inputSchema);
        assert.deepEqual(listed[index].outputSchema, tool.outputSchema);
        const ok = await client.callTool({ name, arguments: tool.arguments });
        assert.ok(!ok.isError);
        assert.deepEqual(ok.structuredContent, tool.output);
        entries.push('entry ' + tool.key + ' ' + (3 + 3 * index));
        const invalid = await client.callTool({ name, arguments: { sku: 17 } });
        assert.equal(invalid.isError, true);
        assert.equal(invalid.structuredContent, undefined);
        await assert.rejects(client.callTool({ name, arguments: tool.denied }),
            error => error instanceof ProtocolError && error.code === -32602);
    }
} finally {
    await client.close();
}
assert.deepEqual(errors, []);
assert.deepEqual(sent, ['server/discover', 'tools/list', ...Array(3 * tools.length).fill('tools/call')]);
assert.deepEqual(log.split('\n').filter(line => line.startsWith('entry ')), entries);
console.log('Official client passed listing, success, correction and denial for ' + tools.length + (tools.length === 1 ? ' tool' : ' tools'));
