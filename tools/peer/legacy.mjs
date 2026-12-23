// Separate 2025-11-25 stdio fixtures. No modern probing and no tool side effects.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { Client } from '@modelcontextprotocol/client';
import { StdioClientTransport } from '@modelcontextprotocol/client/stdio';
import { Server } from '@modelcontextprotocol/server';
import { StdioServerTransport } from '@modelcontextprotocol/server/stdio';

for (const name of ['client', 'server']) {
    const pkg = JSON.parse(readFileSync(new URL('./node_modules/@modelcontextprotocol/' + name + '/package.json', import.meta.url), 'utf8'));
    assert.equal(pkg.version, '2.6.0');
}
const revision = '2025-11-25';
const info = { name: 'legacy-peer', version: '0.1.0' };
if (process.argv[2] === 'server') {
    const server = new Server(info, { capabilities: { tools: {} }, supportedProtocolVersions: [revision] });
    server.setRequestHandler('tools/list', () => ({ tools: [
        { name: 'example', inputSchema: { type: 'object', properties: {} } },
    ] }));
    server.setRequestHandler('tools/call', req => {
        assert.equal(req.params.name, 'example');
        return { content: [{ type: 'text', text: 'reviewed' }] };
    });
    await server.connect(new StdioServerTransport());
} else {
    assert.equal(process.argv[2], 'client');
    const transport = new StdioClientTransport({
        command: process.argv[3], args: ['-m', 'tools.compat', process.argv[4], '--legacy-stdio'], stderr: 'pipe',
        env: process.env.DOCKER_HOST?.startsWith('unix:///') ? { DOCKER_HOST: process.env.DOCKER_HOST } : undefined,
    });
    const client = new Client(info, {
        versionNegotiation: { mode: 'legacy' }, supportedProtocolVersions: [revision],
    });
    try {
        await client.connect(transport);
        assert.equal(client.getNegotiatedProtocolVersion(), revision);
        const tools = await client.listTools();
        assert.equal(tools.tools[0].name, 'stock.lookup');
        const result = await client.callTool({ name: 'stock.lookup', arguments: { sku: 'A17' } });
        assert.equal(result.structuredContent.units, 7);
    } finally {
        await client.close();
    }
    console.log('Official 2.6.0 client passed legacy initialization, listing and call.');
}
