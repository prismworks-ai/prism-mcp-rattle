// Independent HTTP cancellation fixture. Serve only two loopback POSTs.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:http';
import { createMcpHandler, Server } from '@modelcontextprotocol/server';

const sdk = JSON.parse(readFileSync(new URL('./node_modules/@modelcontextprotocol/server/package.json', import.meta.url), 'utf8'));
assert.equal(sdk.version, '2.6.0');
const revision = '2026-07-28';
const methods = [];
let stopped = 0;
const handler = createMcpHandler(() => {
    const server = new Server({ name: 'slow-stock', version: '0.1.0' }, {
        capabilities: { tools: {} }, supportedProtocolVersions: [revision],
    });
    server.setRequestHandler('tools/call', async (request, { mcpReq }) => {
        assert.equal(request.params.name, 'stock.lookup');
        assert.equal(request.params.arguments.sku, 'A17');
        const progressToken = mcpReq._meta.progressToken;
        const cancelled = new Promise(resolve => mcpReq.signal.addEventListener('abort', resolve, { once: true }));
        await mcpReq.notify({ method: 'notifications/progress', params: { progressToken, progress: 1 } });
        await cancelled;
        stopped++;
        return { content: [] };
    });
    return server;
}, { legacy: 'reject' });

const timer = setTimeout(() => process.exit(1), 20000);
const app = createServer(async (req, res) => {
    const host = '127.0.0.1:' + app.address().port;
    if (req.method !== 'POST' || req.url !== '/mcp' || req.headers.host !== host || req.headers.origin ||
        !(Number(req.headers['content-length']) <= 8192) || methods.length >= 2) {
        res.writeHead(403).end();
        return;
    }
    const controller = new AbortController();
    res.on('close', () => { if (!res.writableEnded) controller.abort(); });
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    methods.push(req.headers['mcp-method']);
    const reply = await handler.fetch(new Request('http://' + host + '/mcp', {
        method: 'POST', headers: req.headers, body: Buffer.concat(chunks), signal: controller.signal,
    }));
    res.writeHead(reply.status, Object.fromEntries(reply.headers));
    try {
        for await (const data of reply.body) res.write(data);
    } catch (error) {
        if (!controller.signal.aborted) throw error;
    }
    res.end();
    if (methods.length === 2 && !controller.signal.aborted) {
        app.close(async () => {
            await handler.close();
            assert.deepEqual(methods, ['tools/call', 'server/discover']);
            assert.equal(stopped, 1);
            clearTimeout(timer);
        });
    }
});
app.listen(0, '127.0.0.1', () => console.log('http://127.0.0.1:' + app.address().port));
