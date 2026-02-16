import * as net from 'net';
import * as fs from 'fs';
import { encode, decode } from '@msgpack/msgpack';
import { parseTypeScript } from './parser';

function parseArgs(): { socketPath: string } {
    const args = process.argv.slice(2);
    const socketIdx = args.indexOf('--socket');
    if (socketIdx === -1 || socketIdx + 1 >= args.length) {
        console.error('Usage: node server.js --socket <path>');
        process.exit(1);
    }
    return { socketPath: args[socketIdx + 1] };
}

function frameResponse(data: Uint8Array): Buffer {
    const header = Buffer.alloc(4);
    header.writeUInt32BE(data.length, 0);
    return Buffer.concat([header, data]);
}

function handleRequest(request: Record<string, unknown>): Record<string, unknown> {
    const action = request.action as string;

    switch (action) {
        case 'ping':
            return { ok: true };
        case 'shutdown':
            return { ok: true };
        case 'parse': {
            const sourceRaw = request.source;
            let source: string;
            if (sourceRaw instanceof Uint8Array || Buffer.isBuffer(sourceRaw)) {
                source = Buffer.from(sourceRaw).toString('utf-8');
            } else if (typeof sourceRaw === 'string') {
                source = sourceRaw;
            } else {
                return { ok: false, error: 'source must be bytes or string' };
            }
            const filePath = (request.file_path as string) || 'unnamed.ts';
            try {
                const entities = parseTypeScript(source, filePath);
                return { ok: true, entities };
            } catch (err) {
                return { ok: false, error: String(err) };
            }
        }
        default:
            return { ok: false, error: `Unknown action: ${action}` };
    }
}

function main() {
    const { socketPath } = parseArgs();

    // Clean up stale socket
    if (fs.existsSync(socketPath)) {
        fs.unlinkSync(socketPath);
    }

    const pidPath = socketPath.replace(/\.sock$/, '.pid');

    const cleanup = () => {
        try { fs.unlinkSync(socketPath); } catch {}
        try { fs.unlinkSync(pidPath); } catch {}
    };

    const server = net.createServer((socket) => {
        let buffer = Buffer.alloc(0);

        socket.on('error', (err) => {
            // Client disconnected or socket error - log and continue
            // The server should keep running for other connections
            console.error(`Socket error: ${err.message}`);
        });

        socket.on('data', (chunk) => {
            buffer = Buffer.concat([buffer, chunk]);

            // Process all complete messages in the buffer
            while (buffer.length >= 4) {
                const payloadLength = buffer.readUInt32BE(0);

                if (buffer.length < 4 + payloadLength) {
                    break; // Wait for more data
                }

                const payload = buffer.subarray(4, 4 + payloadLength);
                buffer = buffer.subarray(4 + payloadLength);

                try {
                    const request = decode(payload) as Record<string, unknown>;
                    const response = handleRequest(request);
                    const responseBytes = encode(response);
                    socket.write(frameResponse(Buffer.from(responseBytes)));

                    if (request.action === 'shutdown') {
                        socket.end(() => {
                            server.close();
                            cleanup();
                            process.exit(0);
                        });
                        return;
                    }
                } catch (err) {
                    const errResponse = encode({ ok: false, error: String(err) });
                    socket.write(frameResponse(Buffer.from(errResponse)));
                }
            }
        });
    });

    server.listen(socketPath, () => {
        // Write PID file
        fs.writeFileSync(pidPath, String(process.pid));
        console.log(`TypeScript parser daemon listening on ${socketPath} (pid: ${process.pid})`);
    });

    process.on('SIGTERM', () => { cleanup(); process.exit(0); });
    process.on('SIGINT', () => { cleanup(); process.exit(0); });
}

main();
