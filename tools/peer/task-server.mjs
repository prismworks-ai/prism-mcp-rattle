// Independent peer for the Python Tasks client. The SDK owns every task transition.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createServer } from 'node:https';
import { createInterface } from 'node:readline';
import { createMcpHandler, McpServer } from '@modelcontextprotocol/server';
import { declaresTasksExtension, InMemoryTaskStore, TasksExtension } from '@modelcontextprotocol/server/ext/tasks';

const revision = '2026-07-28';
const sdk = JSON.parse(readFileSync(new URL('./node_modules/@modelcontextprotocol/server/package.json', import.meta.url)));
assert.equal(sdk.version, '2.6.0');
const timer = setTimeout(() => process.exit(1), 30000);
const input = createInterface({ input: process.stdin })[Symbol.asyncIterator]();
const { cert, key, tokens } = JSON.parse((await input.next()).value);
const store = new InMemoryTaskStore();
const text = value => ({ content: [{ type: 'text', text: value }] });
const counters = { created: 0, answered: 0, aborted: 0 };
const question = message => ({
    method: 'elicitation/create',
    params: { mode: 'form', message, requestedSchema: {
        type: 'object', properties: { confirm: { type: 'boolean' } }, required: ['confirm'],
    } },
});

async function review(handle) {
    const answers = await handle.requireInput({
        draft: question('Approve draft?'), release: question('Approve release?'),
    });
    const approved = Object.values(answers).every(a => a.action === 'accept' && a.content.confirm === true);
    counters.answered++;
    await handle.complete(text(approved ? 'approved' : 'declined'));
}

// Each authenticated principal gets a factory. Both share the SDK's store.
function peer(principal) {
    return createMcpHandler(() => {
        const tasks = new TasksExtension(store, {
            principal: () => principal, defaultTtlMs: 60000, defaultPollIntervalMs: 25,
        });
        const server = new McpServer({ name: 'task-review', version: '1' }, {
            supportedProtocolVersions: [revision], capabilities: { tools: {} }, extensions: [tasks],
        });
        for (const name of ['optional', 'review', 'business', 'protocol', 'pending']) {
            server.registerTool(name, { description: 'Synthetic ' + name }, async ctx => {
                if (name === 'optional' && !declaresTasksExtension(ctx)) return text('sync');
                const task = await tasks.create(ctx);
                counters.created++;
                const handle = store.handle(task.taskId);
                switch (name) {
                    case 'optional': await handle.complete(text('ready')); break;
                    case 'review': void review(handle).catch(() => process.exit(1)); break;
                    case 'business': await handle.complete({ ...text('out of stock'), isError: true }); break;
                    case 'protocol': await handle.fail({ code: -32603, message: 'synthetic failure' }); break;
                    case 'pending':
                        handle.signal.addEventListener('abort', () => {
                            counters.aborted++;
                            void handle.complete(text('late result'));
                        }, { once: true });
                        break;
                }
                return task;
            });
        }
        return server;
    }, { legacy: 'reject' });
}

const handlers = tokens.map((_, i) => peer('subject-' + i));
let count = 0;
const app = createServer({ cert, key }, async (req, res) => {
    const host = '127.0.0.1:' + app.address().port;
    const index = tokens.findIndex(token => req.headers.authorization === 'Bearer ' + token);
    if (index < 0 || req.method !== 'POST' || req.url !== '/mcp' || req.headers.host !== host ||
        req.headers.origin !== undefined || !(Number(req.headers['content-length']) <= 8192) || ++count > 64) {
        res.writeHead(403).end();
        return;
    }
    const chunks = [];
    for await (const chunk of req) chunks.push(chunk);
    const body = Buffer.concat(chunks);
    const { method, params } = JSON.parse(body);
    assert.equal(req.headers['mcp-protocol-version'], revision);
    assert.equal(req.headers['mcp-method'], method);
    if (method.startsWith('tasks/')) assert.ok(req.headers['mcp-name'] === params.taskId);
    if (method === 'tools/call') assert.equal(req.headers['mcp-name'], params.name);
    const reply = await handlers[index].fetch(new Request('https://' + host + '/mcp', {
        method: 'POST', headers: req.headers, body,
    }));
    res.writeHead(reply.status, Object.fromEntries(reply.headers));
    res.end(Buffer.from(await reply.arrayBuffer()));
});
app.listen(0, '127.0.0.1', () => console.log('https://127.0.0.1:' + app.address().port));
assert.equal((await input.next()).value, 'stop');
await new Promise(resolve => app.close(resolve));
for (const handler of handlers) await handler.close();
console.log(JSON.stringify({ version: sdk.version, revision, ...counters }));
store.close();
clearTimeout(timer);
